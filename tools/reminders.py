# tools/reminders.py
import re
import sqlite3
from datetime import datetime, timedelta
import dateparser
from apscheduler.schedulers.background import BackgroundScheduler
from config import DB_PATH

# global scheduler — starts once, runs in background
scheduler = BackgroundScheduler()
scheduler.start()


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn, conn.cursor()


def _save_reminder(text: str, due_at: datetime) -> int:
    conn, cur = _connect()
    cur.execute(
        "INSERT INTO reminders (text, due_at, done) VALUES (?, ?, 0)",
        (text, due_at.isoformat())
    )
    conn.commit()
    reminder_id = cur.lastrowid
    conn.close()
    return reminder_id


def _mark_done(reminder_id: int):
    conn, cur = _connect()
    cur.execute("UPDATE reminders SET done = 1 WHERE id = ?", (reminder_id,))
    conn.commit()
    conn.close()


# It now happens on a background thread; disarming waits for that thread, so a reminder cancelled
# straight after it was set can never leave an alarm behind.
_arming: dict = {}


def _arm_devices(reminder_id: int, text: str, due: datetime) -> str:
    """Laptop wake alarm (in the background). The phone schedules its own alarm
    from its own clock when it syncs."""
    import threading
    from tools import alarm
    phone = ("the Jarvis app on the phone sets its own alarm from the phone's clock as "
             "soon as it syncs")
    if not alarm.enabled():
        return f"laptop alarm off; {phone}"

    def arm():
        try:
            alarm.register(reminder_id, text, due)
        except Exception:
            pass

    t = threading.Thread(target=arm, daemon=True, name=f"alarm-{reminder_id}")
    _arming[reminder_id] = t
    t.start()
    return f"laptop wake alarm being set; {phone}"


def _disarm_devices(reminder_id: int) -> None:
    from tools import alarm
    t = _arming.pop(reminder_id, None)
    if t is not None:
        t.join(timeout=30)
    try:
        alarm.unregister(reminder_id)
    except Exception:
        pass


# Listeners registered by an interface (e.g. the web backend) that want to
# know the instant a reminder actually fires, so they can notify the user in
# real time — printing to a server console nobody's watching isn't enough.
_fire_listeners = []


def on_fire(callback):
    """Register callback(text: str) to run whenever any reminder fires."""
    _fire_listeners.append(callback)


def restore_pending() -> dict:
    """
    Re-arm every undismissed reminder from the database. Call once at startup.

    APScheduler's default job store is in MEMORY, and jobs were only ever added
    at the moment a reminder was set. So a reminder for tomorrow morning was
    scheduled, the process exited, and the job died with it — the row survived
    in SQLite, which is why check_reminders kept listing reminders as "overdue"
    that were never going to fire. Jarvis was quietly failing at the one task
    where failing quietly is worst.

    Reminders already past due are NOT fired retroactively: being told at 9pm
    about something due at 9am is noise, and firing a week of them at once on
    startup is worse. They are returned as `missed` so the caller can tell sir
    what he slept through, once, and let him decide.
    """
    conn, cur = _connect()
    cur.execute("SELECT id, text, due_at FROM reminders WHERE done = 0 ORDER BY due_at")
    rows = cur.fetchall()
    conn.close()

    now = datetime.now()
    armed, missed = 0, []
    for r in rows:
        try:
            due = datetime.fromisoformat(r["due_at"])
        except (TypeError, ValueError):
            continue
        if due <= now:
            from tools import alarm
            if alarm.was_rung(r["id"]):          # the laptop already rang it
                _mark_done(r["id"])
                alarm.unregister(r["id"])
                continue
            missed.append({"id": r["id"], "text": r["text"], "due_at": r["due_at"]})
            continue
        scheduler.add_job(
            _fire, trigger="date", run_date=due,
            args=[r["id"], r["text"]], id=f"reminder-{r['id']}",
            replace_existing=True, misfire_grace_time=300,
        )
        _arm_devices(r["id"], r["text"], due)
        armed += 1
    return {"armed": armed, "missed": missed}


def take_overdue() -> list:
    """Reminders whose time has passed without being delivered to any device."""
    conn, cur = _connect()
    cur.execute("SELECT id, text, due_at FROM reminders WHERE done = 0 AND due_at <= ? "
                "ORDER BY due_at", (datetime.now().isoformat(),))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    from tools import alarm
    fresh = []
    for r in rows:
        if alarm.was_rung(r["id"]):
            _mark_done(r["id"])
            alarm.unregister(r["id"])
        else:
            fresh.append(r)
    return fresh


def dismiss(reminder_id) -> str:
    """Mark a reminder handled without firing it — used for missed ones."""
    try:
        rid = int(reminder_id)
    except (TypeError, ValueError):
        return f"'{reminder_id}' is not a reminder number."
    _mark_done(rid)
    try:
        scheduler.remove_job(f"reminder-{rid}")   # or it would still go off
    except Exception:
        pass
    _disarm_devices(rid)
    return f"Reminder {rid} dismissed."


def cancel(which: str = "") -> str:
    """Agent entry point: cancel a pending reminder by number or by words in its text; with nothing to go
    on ("cancel that reminder"), the one set last."""
    conn, cur = _connect()
    cur.execute("SELECT id, text, due_at FROM reminders WHERE done = 0 ORDER BY id DESC")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    if not rows:
        # "Stop the reminder" while one was ringing got "no pending reminders"
        #, which sounded like Jarvis had not heard it go off.
        conn, cur = _connect()
        cur.execute("SELECT text, due_at FROM reminders WHERE done = 1 ORDER BY due_at DESC LIMIT 1")
        last = cur.fetchone()
        conn.close()
        if last:
            try:
                due = datetime.fromisoformat(last["due_at"])
            except (TypeError, ValueError):
                due = None
            if due and timedelta(0) <= datetime.now() - due <= timedelta(minutes=15):
                return (f"The '{last['text']}' reminder already went off at "
                        f"{due.strftime('%I:%M %p').lstrip('0')}; nothing else is pending. If "
                        f"the phone is still ringing, the alarm's own Dismiss button stops it.")
        return "There are no pending reminders to cancel."
    which = (which or "").strip().lower()
    pick = None
    if which.lstrip("#").isdigit():
        pick = next((r for r in rows if r["id"] == int(which.lstrip("#"))), None)
    elif which and which not in ("that", "last", "the last one", "it", "latest"):
        words = [w for w in re.findall(r"[a-z0-9]+", which) if w not in ("the", "to", "reminder", "my")]
        scored = [(sum(w in r["text"].lower() for w in words), r) for r in rows]
        best = max(scored, key=lambda x: x[0])
        pick = best[1] if best[0] > 0 else None
    else:
        pick = rows[0]                      # the most recently set
    if pick is None:
        pending = "; ".join(f"#{r['id']} {r['text']}" for r in rows[:5])
        return f"No pending reminder matches '{which}'. Pending: {pending}."
    dismiss(pick["id"])
    when = pick["due_at"][11:16]
    return f"Cancelled reminder #{pick['id']}: '{pick['text']}' (was due {when})."


def catch_up() -> int:
    """Deliver anything that came due while the laptop slept.

    This runs every 20 seconds, so a waking laptop hands late reminders over at once."""
    sent = 0
    cutoff = datetime.now() - timedelta(seconds=45)       # _fire's own window first
    for r in take_overdue():
        try:
            due = datetime.fromisoformat(r["due_at"])
        except (TypeError, ValueError):
            continue
        if due > cutoff or datetime.now() - due > timedelta(hours=18):
            continue
        late = f"{r['text']} (this was due at {due.strftime('%I:%M %p').lstrip('0')})"
        delivered = False
        for cb in _fire_listeners:
            try:
                delivered = bool(cb(late)) or delivered
            except Exception:
                pass
        if delivered:
            dismiss(r["id"])
            sent += 1
    return sent


def watch_for_late() -> None:
    scheduler.add_job(catch_up, trigger="interval", seconds=20, id="catch-up",
                      replace_existing=True, coalesce=True, max_instances=1,
                      misfire_grace_time=None)


def _fire(reminder_id: int, text: str):
    """Called by the scheduler when a reminder is due."""
    conn, cur = _connect()
    cur.execute("SELECT done FROM reminders WHERE id = ?", (reminder_id,))
    row = cur.fetchone()
    conn.close()
    if row is not None and row["done"]:
        return                            # cancelled after it was scheduled
    # Marked done only once a device actually received it (P7): a reminder that
    # fired with nothing connected stays pending and is handed over on next open.
    delivered = False
    for cb in _fire_listeners:
        try:
            delivered = bool(cb(text)) or delivered
        except Exception:
            pass
    if delivered:
        _mark_done(reminder_id)
        from tools import alarm
        alarm.unregister(reminder_id)       # delivered already; do not ring twice
    # console log last and defensively — Windows' default console codepage
    # can't encode some Unicode (e.g. emoji), and an uncaught crash here
    # previously took out everything below it in this function, silently
    # dropping both the done-marking and the listener notifications.
    try:
        print(f"\n\n[JARVIS] Reminder, sir: {text}\n")
    except Exception:
        pass


def _parse_time(user_input: str, now: datetime = None) -> datetime | None:
    """
    Extract a due time from a natural-language time phrase — 'in 5 mins',
    'at 9pm', 'tomorrow at 8am', 'at noon', etc. Uses dateparser rather than
    hand-rolled regex: the regex version only matched the literal word
    "minute"/"hour", so common abbreviations like "mins"/"hrs" silently
    failed to parse at all.
    """
    now = now or datetime.now()
    text = _plain_time(user_input)
    settings = {"PREFER_DATES_FROM": "future", "RELATIVE_BASE": now}
    if _RELATIVE.search(text):
        due = dateparser.parse(text, settings=settings)
        return due if due and due > now else None
    found = list(_CLOCK.finditer(text))
    m = max(found, key=lambda x: (bool(x[3]), bool(x[2]),
                                  bool(re.search(r"\b(?:at|by|around)\s*$", text[:x.start()], re.I)),
                                  x.start()), default=None)
    if not m:
        # Ask instead.
        return None
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    half = (m.group(3) or "").replace(".", "").lower()
    if hour > 23 or minute > 59 or (half and not 1 <= hour <= 12):
        return None
    day_words = (text[:m.start()] + " " + text[m.end():]).lower()
    if not half and hour <= 12:
        if re.search(r"\b(?:evening|night|tonight|afternoon)\b", day_words):
            half = "am" if hour == 12 and "night" in day_words else "pm"
        elif re.search(r"\bmorning\b", day_words):
            half = "am"
    day_words = re.sub(r"\b(?:at|on|by|around|in|the|this|morning|evening|afternoon|night|"
                       r"o'?clock|sharp|for|next|coming)\b", " ", day_words)
    day_words = re.sub(r"\btonight\b", "today", re.sub(r"[^a-z0-9/. -]", " ", day_words))
    day_words = " ".join(day_words.split()).strip(" .-")
    day = None
    if day_words:
        day = dateparser.parse(day_words, settings=settings)
        if day is None:
            return None
    if half:
        hour = hour % 12 + (12 if half == "pm" else 0)
    base = (day or now).replace(hour=hour, minute=minute, second=0, microsecond=0)
    if half or hour > 12 or hour == 0 or (day and day.date() != now.date()):
        due = base
        if due <= now and day is None:
            due += timedelta(days=1)
    else:
        # "at 5.45" with no am/pm: the next time the clock shows it.
        options = [base.replace(hour=hour % 12), base.replace(hour=hour % 12 + 12)]
        due = next((d for d in options if d > now), None)
        if due is None and day is None:
            due = options[0] + timedelta(days=1)
    return due if due and due > now else None


_RELATIVE = re.compile(r"\b(?:in|after)\s+(?:an?|half|\d+(?:\.\d+)?|one|two|three|four|five|six|seven|"
                       r"eight|nine|ten|fifteen|twenty|thirty|forty|sixty)\b.*"
                       r"\b(?:sec(?:ond)?s?|min(?:ute)?s?|h(?:ou)?rs?|days?|weeks?|months?)\b|"
                       r"\bfrom now\b", re.I)
_CLOCK = re.compile(r"(?<![\d/.:-])(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\b\.?)?"
                    r"(?![\d/:-]|\.\d|\s*(?:st|nd|rd|th|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\b)", re.I)


def _plain_time(text: str) -> str:
    """'10.30am' -> '10:30am', 'half past five' -> '5:30', 'noon' -> '12:00 pm'."""
    t = (text or "").strip()
    t = re.sub(r"(?<![\d.])(\d{1,2})\.([0-5]\d)(?![\d.])(?!\s*(?:h(?:ou)?rs?|min|days?|weeks?))",
               r"\1:\2", t)
    t = re.sub(r"\bhalf an hour\b", "30 minutes", t, flags=re.I)
    t = re.sub(r"(\d)T(?=\d\d:)", r"\1 ", t)
    t = re.sub(r"\b(\d{1,2}:\d{2}):\d{2}(?:\.\d+)?", r"\1", t)          # seconds
    words = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven "
                                        "twelve".split(), 1)}
    t = re.sub(r"\bhalf past (\w+)\b",
               lambda m: f"{words.get(m[1].lower(), m[1])}:30", t, flags=re.I)
    t = re.sub(r"\bquarter past (\w+)\b",
               lambda m: f"{words.get(m[1].lower(), m[1])}:15", t, flags=re.I)
    t = re.sub(r"\b(at) (" + "|".join(words) + r")\b",
               lambda m: f"{m[1]} {words[m[2].lower()]}", t, flags=re.I)
    t = re.sub(r"\b(?:noon|midday)\b", "12:00 pm", t, flags=re.I)
    return re.sub(r"\bmidnight\b", "12:00 am", t, flags=re.I)


def _extract_reminder_text(user_input: str) -> str:
    """Pull out what the reminder is actually about."""
    text = user_input.lower()
    # strip common phrases
    for phrase in [
        "remind me to", "remind me", "set a reminder to",
        "set a reminder for", "don't let me forget to"
    ]:
        text = text.replace(phrase, "").strip()
    # strip time part
    text = re.sub(r'(at|in)[\s\d:apm]+.*$', '', text).strip()
    return text if text else user_input


def check_reminders() -> str:
    """
    Agent entry point: real, grounded reminder status — how long until each
    pending reminder, and which ones already fired — so the model answers
    from actual data instead of guessing from conversation context.
    """
    conn, cur = _connect()
    cur.execute("SELECT text, due_at, done FROM reminders ORDER BY due_at ASC")
    every = cur.fetchall()
    conn.close()

    if not every:
        return "No reminders have been set."

    now = datetime.now()
    # Everything pending, and only the last few that are over: the whole history (36 rows of
    # "drink water") used to bury the one he was asking about.
    rows = [r for r in every if r["done"]][-3:] + [r for r in every if not r["done"]]
    lines = []
    for r in rows:
        due = datetime.fromisoformat(r["due_at"])
        delta = (due - now).total_seconds()
        if r["done"]:
            status = f"was due {due.strftime('%I:%M %p on %A %d %B').lstrip('0')}, already over"
        elif delta <= 0:
            status = "overdue, about to fire"
        elif delta < 60:
            status = f"due in {int(delta)} seconds"
        elif delta < 3600:
            status = f"due in {int(delta // 60)} minutes"
        else:
            status = f"due at {due.strftime('%I:%M %p on %A %d %B').lstrip('0')}"
        lines.append(f"- '{r['text']}' ({status})")
    pending = sum(1 for r in rows if not r["done"])
    return f"Current reminder status ({pending} pending):\n" + "\n".join(lines)


def due_today() -> list:
    """(text, 'h:mm AM') for what is still to come today, soonest first."""
    now = datetime.now()
    out = []
    for r in list_reminders():
        due = datetime.fromisoformat(r["due_at"])
        if due > now and due.date() == now.date():
            out.append((r["text"], due.strftime("%I:%M %p").lstrip("0")))
    return out


def confirmation(result: str) -> str:
    """What sir hears after a reminder is set: always the day and time that were SAVED.
    The model said "Reminder set, sir" with no time, and once "10:30" for one saved as
    10:21, so this sentence is written in code."""
    m = re.match(r"Reminder set: '(.*)' at (\d\d:\d\d [AP]M) on (\w+), (\d+ \w+)\.", result or "")
    if not m:
        return ""
    text, clock, weekday, date = m.groups()
    now = datetime.now()
    day = f"on {weekday}, {date.lstrip('0')}"
    for offset, word in ((0, "today"), (1, "tomorrow")):
        if (now + timedelta(days=offset)).strftime("%d %B") == date:
            day = word
    return f"Done, sir. I'll remind you to {_to_do(text)} at {clock.lstrip('0')} {day}."


def _to_do(text: str) -> str:
    text = re.sub(r"^(?:to|about)\s+", "", text.strip().rstrip("."), flags=re.I)
    text = re.sub(r"\bmy\b", "your", text, flags=re.I)
    return text[:1].lower() + text[1:] if text[:2] != text[:2].upper() else text


def list_reminders(include_done: bool = False) -> list[dict]:
    """Web UI entry point: all reminders, soonest first."""
    conn, cur = _connect()
    query = "SELECT id, text, due_at, done FROM reminders"
    if not include_done:
        query += " WHERE done = 0"
    query += " ORDER BY due_at ASC"
    cur.execute(query)
    rows = cur.fetchall()
    conn.close()
    out = []
    for r in rows:
        try:
            due_ts = int(datetime.fromisoformat(r["due_at"]).timestamp())
        except (TypeError, ValueError):
            continue
        out.append({"id": r["id"], "text": r["text"], "due_at": r["due_at"],
                    "due_ts": due_ts, "done": bool(r["done"])})
    return out


def set_reminder(task: str, when: str) -> str:
    """Agent entry point: task + natural-language time, parsed separately."""
    due = _parse_time(when)
    if not due:
        return (
            f"NOT SET: '{when}' has no clear time still to come. Nothing was saved. Ask sir "
            f"what time he wants, in one short question."
        )
    return set_at((task or "").strip() or "your task", due)


def set_at(task: str, due: datetime) -> str:
    """Save and arm one reminder whose time is already known."""
    reminder_id = _save_reminder(task, due)
    scheduler.add_job(
        _fire, trigger="date", run_date=due, args=[reminder_id, task],
        id=f"reminder-{reminder_id}", replace_existing=True, misfire_grace_time=300,
    )
    devices = _arm_devices(reminder_id, task, due)
    return (f"Reminder set: '{task}' at {due.strftime('%I:%M %p on %A, %d %B')}. "
            f"Device alarms: {devices}.")


def handle(user_input: str) -> str:
    due = _parse_time(user_input)

    if not due:
        return (
            "I understood you wish to set a reminder, sir, but I could not determine "
            "the time. Please specify — for example: 'remind me to study at 9pm' "
            "or 'remind me in 30 minutes'."
        )

    reminder_text = _extract_reminder_text(user_input)
    reminder_id = _save_reminder(reminder_text, due)

    # schedule the firing
    scheduler.add_job(
        _fire,
        trigger="date",
        run_date=due,
        args=[reminder_id, reminder_text],
        id=f"reminder-{reminder_id}",
        replace_existing=True,
        misfire_grace_time=300,
    )

    _arm_devices(reminder_id, reminder_text, due)
    time_str = due.strftime("%I:%M %p")
    return f"Noted, sir. I shall remind you to {reminder_text} at {time_str}."


# So a plain request never reaches the model, and claims() holds any other reply that says a
# reminder was set when nothing was saved.
_LEAD = r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:please )?(?:(?:can|could|will) you )?(?:please )?"
_WHEN = (r"(?:(?:in|after) (?:an?|half an?|\d+(?:\.\d+)?|one|two|three|four|five|ten|fifteen|twenty|thirty|forty|forty.five|sixty)(?: and a half)? ?"
         r"(?:sec(?:ond)?s?|min(?:ute)?s?|h(?:ou)?rs?|days?|weeks?)"
         r"|(?:(?:today|tomorrow|tonight|this evening|(?:on |next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day)(?: (?:morning|afternoon|evening|night))? )?(?:at|by) (?:\d{1,2}(?:[:.]\d\d)?(?: ?[ap]\.?m\.?)?|noon|midnight|half past \w+)"
         r"(?: (?:in the (?:morning|afternoon|evening)|tonight|today|tomorrow)(?: (?:morning|evening|night))?)?)")
_ASKED = [re.compile(_LEAD + r"(?:remind me|set (?:me )?a reminder) (?P<when>" + _WHEN + r"),? (?:to|about|for|that) (?P<task>.{2,160}?)\W*$", re.I),
          re.compile(_LEAD + r"(?:remind me|set (?:me )?a reminder) (?:to|about|for|that) (?P<task>.{2,160}?),? (?P<when>" + _WHEN + r")\W*$", re.I)]
_CANCEL = re.compile(_LEAD + r"(?:cancel|delete|remove) (?:the |my |that |this )?(?P<which>last |latest |.{2,40}? )?reminder\W*$", re.I)
_CANCEL_TO = re.compile(_LEAD + r"(?:cancel|delete|remove) (?:the |my )?reminder (?:to|about|for) (?P<which>.{2,60}?)\W*$", re.I)
_CLAIMS = re.compile(r"\bremind(?:er)?\b[^.!?]{0,60}\b(?:has been|have been|is|was|been|now) (?:\w+ )?(?:set|saved|scheduled|added|created|cancell?ed|removed|deleted)\b"
                     r"|\b(?:i(?:'ve| have|'ll| will| shall)|done|noted|set|cancell?ed)\b[^.!?]{0,40}\bremind(?:er|ing)?\b", re.I)


def wanted(text: str):
    """('set', task, when) | ('cancel', which), when he asks in one plain sentence; else None."""
    text = (text or "").strip()
    for rx in _ASKED:
        m = rx.match(text)
        if m and not re.search(r"\b(?:every|each|daily|weekly|and (?:also )?remind)\b", text, re.I) and len(re.findall(_WHEN, text, re.I)) == 1:
            return ("set", m["task"].strip(), m["when"])
    m = _CANCEL_TO.match(text) or _CANCEL.match(text)
    if m and not re.search(r"\b(?:all|every|both)\b", text, re.I):
        return ("cancel", (m["which"] or "").strip())
    return None


def reply(want) -> str:
    if want[0] == "set":
        got = set_reminder(want[1], want[2])
        return confirmation(got) or "What time should that be, sir?"
    got = cancel(want[1])
    m = re.match(r"Cancelled reminder #\d+: '(.*)' \(was due (\d\d):(\d\d)\)", got)
    if m:
        h = int(m[2])
        return f"Cancelled, sir: {_to_do(m[1])}, at {h % 12 or 12}:{m[3]} {'PM' if h >= 12 else 'AM'}."
    return re.sub(r"\.$", ", sir.", got) if got.startswith("There are no") else got


def claims(said: str) -> bool:
    """Whether a reply says a reminder was set or cancelled."""
    return bool(_CLAIMS.search(said or ""))
