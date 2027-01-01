# tools/clocks.py — timers of any length, and the stopwatch in Windows' Clock.
#
# "Open the clock in my laptop and set a stopwatch and start a timer to count till 5 seconds" was refused with
# "only minute intervals are available", and nothing was opened. A timer is Jarvis's own (he says when it is up, on
# whichever device is open); the stopwatch is started in the Clock app, by the names of its buttons.
import re
import time
from datetime import datetime, timedelta

LONG = 600                  # from ten minutes on, a timer is kept like a reminder, so a restart does not lose it
_NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
        "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty five": 45, "fifty": 50, "sixty": 60, "ninety": 90, "half an": 0.5}
_N = r"(?:\d{1,4}(?:\.\d)?|" + "|".join(sorted((n.replace(" ", "[ -]") for n in _NUM), key=len, reverse=True)) + ")"
_SPAN = re.compile(r"\b(?P<n>" + _N + r")[ -]?(?P<u>seconds?|secs?|minutes?|mins?|hours?|hrs?)\b(?: and (?:a |(?P<n2>" + _N + r")[ -]?)(?P<u2>half|seconds?|secs?|minutes?|mins?)\b)?", re.I)
_TIMER = re.compile(r"\b(?:timer|count ?down|count (?:down |up )?(?:to|till|until|for))\b", re.I)
_WATCH = re.compile(r"\bstop ?watch\b", re.I)
_NOT = re.compile(r"\b(?:what|why|how|who|when i say|whenever|remind|code|program|project|circuit|explain|lights?|leds?|strip|music|song|video|on my phone|every|routine|timer interrupt|555|esp32|stm32|arduino)\b", re.I)
_LEAD = r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:please )?(?:(?:can|could|will) you )?(?:please )?"
_DO = re.compile(_LEAD + r"(?:(?:open|launch|go to|use|in) (?:up )?(?:the |my )?clock\b.*?\b)?(?:(?:set|start|put|make|give|begin|run|pause|stop|reset|resume|count|timer|a|an|the|\d+|" + _N + r")\b)", re.I)


def _seconds(text: str) -> int:
    m = _SPAN.search(text)
    if not m:
        return 0
    size = lambda u: 3600 if u.startswith("h") and u != "half" else 60 if u.startswith("m") else 1
    num = lambda n: _NUM.get(n.lower().replace("-", " ")) or float(re.sub(r"[^\d.]", "", n) or 0)
    u = m["u"].lower()
    s = num(m["n"]) * size(u)
    if m["u2"]:
        s += size(u) / 2 if m["u2"].lower() == "half" else num(m["n2"] or "1") * size(m["u2"].lower())
    return round(s)


def wanted(text: str):
    """{'watch': 'start' | 'pause' | 'reset' | '', 'timer': seconds}, or None."""
    text = (text or "").strip()
    if len(text) > 160 or _NOT.search(text) or not _DO.match(text):
        return None
    watch, timer, n = _WATCH.search(text), _TIMER.search(text), _seconds(text)
    if re.search(r"\b(?:in|with|using|use) (?:the |my )?clock,? (?:app )?", text, re.I) and not timer:
        return None                                      # named the app himself: Pilot's, as before
    if not watch and not (timer and n):
        return None
    how = ""
    if watch:
        before = text[:watch.start()].lower()
        how = "pause" if re.search(r"\b(?:pause|stop)\b(?!.*\b(?:start|set)\b)", before) else "reset" if re.search(r"\breset\b", before) else "start"
    return {"watch": how, "timer": n if timer and 1 <= n <= 86400 else 0}


def span(s: int) -> str:
    return " ".join(f"{n} {w}{'' if n == 1 else 's'}" for n, w in ((s // 3600, "hour"), (s // 60 % 60, "minute"), (s % 60, "second")) if n)


def _named(s: int) -> str:
    """"5 second", as in "your 5 second timer"."""
    said = span(s)
    return said.rstrip("s") if said.count(" ") == 1 else said


def _ring(what: str) -> None:
    from tools import reminders
    for tell in reminders._fire_listeners:
        try:
            tell(what)
        except Exception:
            pass


def timer(s: int) -> str:
    from tools import reminders
    due, done = datetime.now() + timedelta(seconds=s), f"Your {_named(s)} timer is up."
    if s >= LONG:
        reminders.set_at(done, due)
    else:
        # The reply is spoken first, so a five second timer starts as he hears it.
        reminders.scheduler.add_job(_ring, trigger="date", run_date=due, args=[done], id=f"timer-{time.time_ns()}", misfire_grace_time=300)
    return f"Your {_named(s)} timer is running, sir."


def reply(want) -> str:
    said = []
    if want["watch"]:
        from tools import pilot
        said.append(pilot.stopwatch(want["watch"]))
    if want["timer"]:
        said.append(timer(want["timer"]))
    return said[0] if len(said) == 1 else re.sub(r",? sir(?=\.)", "", said[0]) + " " + said[1]
