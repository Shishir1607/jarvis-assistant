# tools/brief.py
# "While you were away" — what Jarvis has to say the moment sir opens it.
#
# Jarvis is not always on, by sir's explicit choice: the microphone exists only
# while the app is open. That rules out push notifications, so being proactive
# has to mean catching up rather than interrupting. Everything here is computed
# at open-time from state that accrued while nothing was running.
#
# The rule throughout: say nothing rather than pad. A brief that invents urgency
# to look useful trains sir to ignore it, and then it is worse than no brief.
import hashlib
from config import OWNER
import json
import os
from datetime import date, datetime, timedelta

_SHOWN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "data", "brief_shown.json")


def _days(iso: str) -> int:
    try:
        return (datetime.now() - datetime.fromisoformat(iso)).days
    except (TypeError, ValueError):
        return 0


def gather() -> dict:
    """Collect everything worth saying. Each section is omitted when empty."""
    out = {"missed_reminders": [], "due_today": [], "festival": ""}

    # A Hindu festival today: the brief opens with a friend's wish.
    if "PYTEST_CURRENT_TEST" not in os.environ:
        try:
            from tools.festivals import told_today, wish
            if not told_today():
                out["festival"] = wish()
        except Exception:
            pass

    # Reminders that came due while Jarvis was closed, plus what is now armed.
    try:
        from tools.reminders import restore_pending, list_reminders
        restored = restore_pending()
        out["missed_reminders"] = restored["missed"]
        today = datetime.now().date()
        for r in list_reminders():
            try:
                due = datetime.fromisoformat(r["due_at"])
            except (TypeError, ValueError):
                continue
            if due.date() == today and due >= datetime.now():
                out["due_today"].append({"text": r["text"],
                                         "at": due.strftime("%I:%M %p")})
    except Exception:
        pass

    return out


def render(data: dict = None) -> str:
    """The brief as text. Returns '' when there is genuinely nothing to say."""
    d = data or gather()
    hour = datetime.now().hour
    greet = ("Good morning" if 5 <= hour < 12 else "Good afternoon"
             if 12 <= hour < 17 else "Good evening" if 17 <= hour < 21 else "Hello")
    lines = []

    if d["missed_reminders"]:
        n = len(d["missed_reminders"])
        lines.append(f"{n} reminder{'s' if n > 1 else ''} came due while I was closed "
                     f"and never reached you:")
        for m in d["missed_reminders"][:5]:
            when = m["due_at"][:16].replace("T", " ")
            lines.append(f"  - {m['text']}  (was due {when})")
        if n > 5:
            lines.append(f"  - ...and {n - 5} more.")
        lines.append("  Say 'clear the missed reminders' and I will dismiss them.")

    if d["due_today"]:
        lines.append("Due later today:")
        lines += [f"  - {r['text']} at {r['at']}" for r in d["due_today"]]

    if d.get("festival"):
        # The wish is the greeting. It sits below the first line so the
        # once-a-day check (first_showing) counts it as news.
        return "\n".join([f"{greet}, {OWNER}.", d["festival"]] + lines)
    if not lines:
        return f"{greet}, sir. Nothing has happened since we last spoke."

    return f"{greet}, sir.\n" + "\n".join(lines)


def spoken(data: dict = None) -> str:
    """
    A one-or-two sentence version for speech. The screen gets the detail; the
    voice gets the headline. Reading a bulleted list aloud is unbearable, which
    is why the blueprint insists the two channels never carry the same text.
    """
    d = data or gather()
    hour = datetime.now().hour
    greet = ("Good morning" if 5 <= hour < 12 else "Good afternoon"
             if 12 <= hour < 17 else "Good evening" if 17 <= hour < 21 else "Hello")
    bits = []
    if d["missed_reminders"]:
        n = len(d["missed_reminders"])
        bits.append(f"{n} reminder{'s' if n > 1 else ''} passed while I was closed")
    if d.get("festival"):
        return d["festival"] + (" Also, " + "; ".join(bits) + ". The details are on screen."
                                if bits else "")
    if not bits:
        return f"{greet}, sir. Nothing to report."
    return f"{greet}, sir. " + "; ".join(bits) + ". The details are on screen."


def clear_missed() -> str:
    """Dismiss reminders that came due while Jarvis was closed."""
    from tools.reminders import dismiss
    missed = gather()["missed_reminders"]
    for m in missed:
        dismiss(m["id"])
    return (f"Dismissed {len(missed)} missed reminder(s), sir."
            if missed else "There are no missed reminders, sir.")


def first_showing(screen: str) -> bool:
    """True the first time this brief is shown today, on any device.

    Sir opened the phone app and heard the same list he had heard an hour before
    on the laptop. A brief now plays once per day unless something in it has
    changed (a task done, a reminder missed); the greeting line doesn't count.
    """
    body = "\n".join(screen.splitlines()[1:])
    mark = {"day": date.today().isoformat(), "fp": hashlib.sha1(body.encode()).hexdigest()}
    try:
        with open(_SHOWN, encoding="utf-8") as f:
            if json.load(f) == mark:
                return False
    except (OSError, ValueError):
        pass
    try:
        os.makedirs(os.path.dirname(_SHOWN), exist_ok=True)
        with open(_SHOWN, "w", encoding="utf-8") as f:
            json.dump(mark, f)
    except OSError:
        pass
    return True
