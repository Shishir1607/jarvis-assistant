# tools/calendar_google.py — his Google Calendar: read through its private link, added to by him.
#
# No sign-in and no permission to change anything. To add an event, Google's own page opens with it
# filled in, and he presses Save.
import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import requests

_FILE = Path(__file__).resolve().parent.parent / "data" / "calendar.json"
FRESH = 300
_LINK = re.compile(r"^https://calendar\.google\.com/calendar/ical/[\w.%@+-]+/private-[0-9a-f]+/basic\.ics$")
_LEAD = r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:please )?(?:(?:can|could|will) you )?(?:please )?"
_DAY = r"(?:today|tonight|tomorrow|(?:this |next )?week|(?:on |this |next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
_ASK = [re.compile(_LEAD + r"(?:what(?:'s|s| is| do i have)|check|show me|read(?: me)?|tell me(?: what'?s)?)(?: on| in)? (?:my |the )?(?:google )?(?:calendar|schedule|agenda)(?: (?:for|on))?(?: (?P<day>" + _DAY + r"))?\W*$", re.I),
        re.compile(_LEAD + r"(?:do i have|have i got|are there|is there|what)(?: any| an| a)? (?:meetings?|events?|classes|appointments?)(?: do i have)?(?: on my calendar)?(?: (?P<day>" + _DAY + r"))?(?: on my calendar)?\W*$", re.I),
        re.compile(_LEAD + r"(?:what(?:'s|s| is)|when(?:'s|s| is)) my (?P<next>next) (?:meeting|event|class|appointment)\W*$", re.I)]
_ADD = [re.compile(_LEAD + r"(?:add|put|create|make)(?: me)? (?:an? (?:event|meeting|entry) (?:for |called |named )?)?(?P<what>.{2,100}?) (?:to|in|on|into) (?:my |the )?(?:google )?calendar(?P<when>.{0,60})$", re.I),
        re.compile(_LEAD + r"(?:schedule|book) (?:an? )?(?P<what>.{2,100}?)(?: (?:to|in|on|into) (?:my |the )?(?:google )?calendar)?(?P<when>)\W*$", re.I)]
_SAVE = re.compile(_LEAD + r"(?:save|use|add|set|keep|remember) (?:my |the |this )?(?:google )?calendar (?:link|address|url)(?: i(?: just)? copied)?\W*$", re.I)
_FORGET = re.compile(_LEAD + r"(?:forget|remove|delete) (?:my |the )?(?:google )?calendar (?:link|address|url)\W*$", re.I)
_TIME = re.compile(r",? ?\b(?:(?:on |this |next )?(?:today|tonight|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b.*|(?:at|by|from) (?:\d|noon|half).*|on (?:the )?\d.*|in \d+ (?:min|hour|day|week).*)$", re.I)
_cache = {"at": 0.0, "events": []}
HOW = ("I don't have your calendar yet, sir. In Google Calendar's settings, open your calendar, copy the "
       "\"Secret address in iCal format\", then say \"save my calendar link\".")


def wanted(text: str):
    text = (text or "").strip()
    if len(text) > 200:
        return None
    if _SAVE.match(text):
        return ("save", "")
    if _FORGET.match(text):
        return ("forget", "")
    for rx in _ASK:
        m = rx.match(text)
        if m:
            g = m.groupdict()
            return ("next", "") if g.get("next") else ("read", (g.get("day") or "today").lower())
    for i, rx in enumerate(_ADD):
        m = rx.match(text)
        if m:
            what, when = m["what"].strip(), (m["when"] or "").strip(" .!?")
            t = _TIME.search(what)
            if t:
                what, when = what[: t.start()].strip(), (t[0] + " " + when).strip(" ,")
            if i and not when:                      # "schedule a task": not a calendar event
                return None
            return ("add", what, when) if len(what) > 1 else None
    return None


# ── reading ───────────────────────────────────────────────────────────────────
def _link() -> str:
    try:
        return str(json.loads(_FILE.read_text(encoding="utf-8"))["link"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def _when(value: str, params: str):
    """(start in the laptop's own time, all day)."""
    if len(value) == 8:
        return datetime.strptime(value, "%Y%m%d"), True
    d = datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S")
    if value.endswith("Z"):
        return d.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None), False
    m = re.search(r"TZID=([^;:]+)", params)
    if m:
        from dateutil import tz
        zone = tz.gettz(m[1].strip('"'))
        if zone:
            return d.replace(tzinfo=zone).astimezone().replace(tzinfo=None), False
    return d, False


def parse(text: str, start: datetime, end: datetime) -> list:
    """[(when, all day, title)] between two moments, repeats included, soonest first."""
    from dateutil.rrule import rrulestr
    text = re.sub(r"\r?\n[ \t]", "", text)
    out, moved = [], set()
    blocks = []
    for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", text, re.S):
        block = re.sub(r"BEGIN:VALARM.*?END:VALARM", "", block, flags=re.S)
        f = {}
        for line in block.splitlines():
            m = re.match(r"([A-Z-]+)((?:;[^:]*)?):(.*)$", line.strip())
            if m:
                f.setdefault(m[1], []).append((m[3], m[2]))
        if "DTSTART" not in f:
            continue
        uid = f.get("UID", [("", "")])[0][0]
        if "RECURRENCE-ID" in f:                    # one of a series, moved or changed
            moved.add((uid, _when(*f["RECURRENCE-ID"][0])[0]))
        if f.get("STATUS", [("", "")])[0][0] != "CANCELLED":
            blocks.append((uid, f))
    for uid, f in blocks:
        try:
            at, whole = _when(*f["DTSTART"][0])
            last = _when(*f["DTEND"][0])[0] if "DTEND" in f else at + timedelta(days=1 if whole else 0)
            title = re.sub(r"\\([,;\\])", r"\1", f.get("SUMMARY", [("Busy", "")])[0][0].replace("\\n", " ")).strip() or "Busy"
            if "RRULE" in f:
                rule = re.sub(r"UNTIL=(\d{8})(T\d{6}Z?)?", lambda m: "UNTIL=" + m[1] + "T235959", f["RRULE"][0][0])
                skip = {_when(v, p)[0] for vs, p in f.get("EXDATE", []) for v in vs.split(",")}
                for t in rrulestr(rule, dtstart=at).between(start - (last - at), end, inc=True):
                    if t not in skip and (uid, t) not in moved and t + (last - at) > start and t < end:
                        out.append((t, whole, title))
            elif at < end and (last > start or at >= start):
                out.append((at, whole, title))
        except (ValueError, KeyError, TypeError):
            continue
    return sorted(out, key=lambda e: (e[0], not e[1]))


def _events(start: datetime, end: datetime):
    """The events, or a sentence saying why not."""
    link = _link()
    if not link:
        return HOW
    if time.time() - _cache["at"] > FRESH or not _cache["events"]:
        try:
            r = requests.get(link, timeout=10)
        except requests.RequestException as e:
            print(f"[Jarvis] calendar: {type(e).__name__}")       # never the link
            return "I couldn't reach Google Calendar just now, sir."
        if r.status_code != 200 or "BEGIN:VCALENDAR" not in r.text[:200]:
            return "Google didn't accept the calendar link, sir. Copy a fresh one and say \"save my calendar link\"."
        _cache.update(at=time.time(), events=[r.text])
    return parse(_cache["events"][0], start, end)


def _clock(t: datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0")


def _span(day: str):
    """(from, to, what to call it)"""
    now = datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    d = re.sub(r"^(?:on|this) ", "", day)
    if "week" in d:
        first = today + timedelta(days=7 - today.weekday()) if "next" in d else today
        return first, first + timedelta(days=7 if "next" in d else 7 - today.weekday()), "next week" if "next" in d else "for the rest of this week"
    if d == "tomorrow":
        return today + timedelta(days=1), today + timedelta(days=2), "tomorrow"
    names = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    n = next((i for i, x in enumerate(names) if d.replace("next ", "").startswith(x)), None)
    if n is not None:
        at = today + timedelta(days=(n - today.weekday()) % 7 or 7)
        return at, at + timedelta(days=1), "on " + at.strftime("%A")
    return now, today + timedelta(days=1), "for the rest of today"


def reply(want) -> str:
    how = want[0]
    if how == "save":
        from tools import clipboard
        text, _ = clipboard._get()
        link = (text or "").strip()
        if not _LINK.match(link):
            return "What you copied isn't Google's secret calendar address, sir. It starts with calendar.google.com and ends in basic.ics."
        _FILE.parent.mkdir(exist_ok=True)
        _FILE.write_text(json.dumps({"link": link}), encoding="utf-8")
        _cache.update(at=0.0, events=[])
        got = _events(datetime.now(), datetime.now() + timedelta(days=7))
        return got if isinstance(got, str) else f"Saved, sir. I can see your calendar, with {len(got)} event{'' if len(got) == 1 else 's'} in the next seven days."
    if how == "forget":
        _FILE.unlink(missing_ok=True)
        _cache.update(at=0.0, events=[])
        return "Forgotten, sir. I can no longer see your calendar."
    if how == "add":
        return _add(want[1], want[2])
    now = datetime.now()
    if how == "next":
        got = _events(now, now + timedelta(days=60))
        if isinstance(got, str):
            return got
        got = [e for e in got if e[0] >= now]
        if not got:
            return "Nothing is on your calendar for the next two months, sir."
        t, whole, title = got[0]
        day = "today" if t.date() == now.date() else "tomorrow" if t.date() == date.today() + timedelta(days=1) else t.strftime("on %A, %d %B").replace(" 0", " ")
        return f"{title}, {day}" + ("" if whole else f" at {_clock(t)}") + ", sir."
    start, end, name = _span(want[1])
    got = _events(start, end)
    if isinstance(got, str):
        return got
    if not got:
        return f"Nothing is on your calendar {name}, sir."
    many = (end - start).days > 1
    said = [f"{title}" + (f", {t.strftime('%A')}" if many else "") + (", all day" if whole else f", {'since' if t < start else 'at'} {_clock(t)}") for t, whole, title in got[:8]]
    more = f" And {len(got) - 8} more." if len(got) > 8 else ""
    return f"{len(got)} thing{'' if len(got) == 1 else 's'} {name}, sir: " + "; ".join(said) + "." + more


# ── adding ────────────────────────────────────────────────────────────────────
def _add(what: str, when: str) -> str:
    from tools import reminders, web_search
    if not when:
        return f"When should {what} be, sir? Say it again with the day and time."
    at = reminders._parse_time(when)
    if not at:
        return "What time should that be, sir? Say it again with the day and time."
    what = re.sub(r"^(?:an? |the |my )", "", what, flags=re.I)
    what = what[:1].upper() + what[1:]
    f = "%Y%m%dT%H%M%S"
    url = (f"https://calendar.google.com/calendar/render?action=TEMPLATE&text={quote(what, safe='')}"
           f"&dates={at.strftime(f)}/{(at + timedelta(hours=1)).strftime(f)}")
    day = "today" if at.date() == date.today() else "tomorrow" if at.date() == date.today() + timedelta(days=1) else at.strftime("on %A, %d %B").replace(" 0", " ")
    ok = web_search._show(url, "Google Calendar") or not web_search.OPEN_SITES
    _cache["at"] = 0.0
    return (f"I've filled in {what} for {_clock(at)} {day} in Google Calendar, sir. Press Save there to add it." if ok
            else "I couldn't open Google Calendar, sir.")
