# tools/briefing.py — "morning brief": the day, the weather, what is on, and the headlines, in one go.
#
# Everything in it is measured or read by the tools Jarvis already has, all asked at the same time, and no model
# words it. A part that does not answer is left out. The idea is Open Ultron's morning brief (Apache 2.0,
# github.com/codeWithNitish01/OpenUltron); the code is Jarvis's own.
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

WAIT = 9                    # seconds for the slowest part
LOW = 30                    # a battery worth mentioning
_LEAD = r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:good (?:morning|afternoon|evening)\W+(?:jarvis\W+)?(?:and )?)?(?:please )?(?:(?:can|could|will) you )?(?:please )?"
_ASK = re.compile(_LEAD + r"(?:(?:give me|read me|read|tell me|start|do|play|what(?:'s|s| is)|i want|let'?s have) )?(?:me )?(?:"
                  r"(?:my |the |a |today'?s )?(?:morning |daily |evening |day'?s |today'?s |news and weather )?(?:brief|briefing|round-?up)(?: (?:for )?(?:today|the day|this morning))?"
                  r"|brief me(?: (?:on|for|about) (?:today|the day|my day))?"
                  r"|(?:how|what) (?:does|is|will) my day (?:look(?:ing)?|be)(?: like)?(?: today)?)(?: please| now| jarvis| sir)*\W*$", re.I)


def wanted(text: str):
    text = (text or "").strip()
    if len(text) > 100 or re.search(r"\b(?:email|document|project|client|design)\b", text, re.I):
        return None
    return ("brief",) if _ASK.match(text) and re.search(r"brief|round|my day", text, re.I) else None


def _plain(s: str) -> str:
    return re.sub(r",? sir(?=[.,:?!])", "", s or "").strip()


def _weather() -> str:
    from tools import weather
    return _plain(weather.reply(("weather", "", "", False, False))) if weather.home() else ""


def _plans() -> str:
    from tools import calendar_google as cal
    from tools.reminders import due_today
    parts, now = [], datetime.now()
    if cal._link():
        got = cal._events(now, now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1))
        if not isinstance(got, str):
            parts.append("On your calendar: " + "; ".join(t + (", all day" if whole else f" at {cal._clock(at)}") for at, whole, t in got[:4]) + "." if got else "Your calendar is clear.")
    due = due_today()
    if due:
        parts.append("Reminders: " + "; ".join(f"{t} at {c}" for t, c in due[:4]) + ".")
    return " ".join(parts) or "Nothing is set for the rest of today."


def _news() -> str:
    from tools.web_search import headlines
    rows = headlines("India top news today", 2)
    return "" if isinstance(rows, str) else "In the news:\n" + "\n".join(f"- {t}" for _, _, t in rows[:3])


def _battery() -> str:
    import psutil
    b = psutil.sensors_battery()
    return f"The laptop is at {round(b.percent)} percent and not plugged in." if b and not b.power_plugged and b.percent < LOW else ""


def reply(_want=None) -> str:
    now = datetime.now()
    part = "morning" if now.hour < 12 else "afternoon" if now.hour < 17 else "evening"
    out = [f"Good {part}, sir. It's {now.strftime('%A')}, {now.day} {now.strftime('%B')}, {now.strftime('%I:%M %p').lstrip('0')}."]
    pool = ThreadPoolExecutor(max_workers=4)
    jobs = [pool.submit(f) for f in (_weather, _plans, _battery, _news)]
    until = datetime.now() + timedelta(seconds=WAIT)
    for job in jobs:
        try:
            got = job.result(timeout=max(0.1, (until - datetime.now()).total_seconds()))
        except Exception as e:
            print(f"[Jarvis] brief: {type(e).__name__}")
            continue
        if got:
            out.append(got)
    pool.shutdown(wait=False)
    return " ".join(out[:-1]) + "\n" + out[-1] if out[-1].startswith("In the news") else " ".join(out)
