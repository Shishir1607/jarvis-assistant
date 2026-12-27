# tools/festivals.py "If it's a Hindu festival, wish me the first time I use Jarvis that day... tell
# me something personal.
#
# Festival dates move with the lunar calendar, so they are never hard-coded:
# they come from Google's public "Holidays in India" calendar (no key, no
# account, covers several years ahead), cached on disk so a day without
# internet still knows the date. Only Hindu festivals are kept.
#
# The wish itself is assembled from fixed lines, not written by a model. A
# model asked for "a personal touch" said he had "just finished" exams that end
# in June 2027, mentioned an "upcoming conference" that does not exist, and
# invented kids to hide sweets from. A friend who gets your life wrong
# on a festival is worse than one who keeps it simple.
import json
from config import OWNER
import os
import re
from datetime import date, timedelta

import requests

ICS_URL = ("https://calendar.google.com/calendar/ical/"
           "en.indian%23holiday%40group.v.calendar.google.com/public/basic.ics")
REFRESH_DAYS = 30
_DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
_CACHE = os.path.join(_DATA, "festivals.json")
_WISH = os.path.join(_DATA, "festival_wish.json")

# What each day is, in one well-known line. Order matters: first match wins.
MEANING = [
    (r"diwali|deepavali", "Deepavali",
     "The diyas are out to celebrate light winning over darkness, and the sweets are out "
     "to celebrate sweets."),
    (r"naraka chaturdasi", "Naraka Chaturdasi",
     "It's the day Krishna defeated Narakasura, kept with an early oil bath and lamps."),
    (r"govardhan", "Govardhan Puja",
     "It's the day Krishna lifted Govardhan hill to shelter the people of Vrindavan."),
    (r"bhai duj", "Bhai Duj", "It's the day that celebrates the bond between brothers and sisters."),
    (r"\bholi\b|dolyatra", "Holi",
     "Colours, gulal and good winning over evil; consider your white shirt already lost."),
    (r"holika", "Holika Dahana", "Tonight's bonfire burns away the bad before Holi's colours arrive."),
    (r"ganesh|vinayaka", "Ganesh Chaturthi",
     "It's Ganesha's birthday, the remover of obstacles, which frankly every engineer needs."),
    (r"dussehra", "Dussehra", "Rama beats Ravana again: good over evil, right on schedule."),
    (r"navratri", "Navratri",
     "Nine nights of the Goddess begin, and garba for anyone with better footwork than an engineer."),
    (r"durga puja", "Durga Puja",
     "It's Durga Puja, celebrating the Goddess's victory over Mahishasura."),
    (r"sankranti", "Makar Sankranti",
     "The sun moves into Capricorn, the harvest is in, and it's ellu-bella time in Karnataka."),
    (r"pongal", "Pongal", "It's the harvest festival where the pongal is meant to boil over, for plenty."),
    (r"ugadi", "Ugadi",
     "It's the new year, and bevu-bella reminds us the year ahead comes bitter and sweet."),
    (r"gudi padwa|chaitra sukhladi", "Gudi Padwa", "It's the new year by the Chaitra calendar."),
    (r"janmashtami", "Janmashtami", "It's Krishna's birthday; somewhere a pot of butter is in danger."),
    (r"raksha bandhan", "Raksha Bandhan", "It's the day of the rakhi, the thread of protection."),
    (r"shivaratri", "Maha Shivaratri",
     "It's Shiva's great night, kept with a vigil; finally a reason to stay up that isn't a deadline."),
    (r"onam", "Onam", "It's Kerala's harvest festival, welcoming King Mahabali home."),
    (r"vishu", "Vishu", "It's the Malayali new year, opened with the Vishukkani."),
    (r"rama navami", "Rama Navami", "It's Lord Rama's birthday."),
    (r"vasant panchami", "Vasant Panchami",
     "It's Saraswati's day, the goddess of learning, so be nice to your notes today."),
    (r"chhat", "Chhath Puja", "It's Chhath, with offerings to the Sun at sunset and sunrise."),
    (r"lohri", "Lohri", "It's Lohri, Punjab's winter bonfire festival."),
    (r"valmiki", "Valmiki Jayanti", "It's the birth anniversary of Maharishi Valmiki, who wrote the Ramayana."),
    (r"rath yatra", "Rath Yatra", "It's Lord Jagannath's chariot festival in Puri."),
]
HINDU = re.compile("|".join(p for p, _, _ in MEANING), re.I)

QUESTIONS = [
    "So, how are you celebrating today?",
    "What's the plan today: sweets, lights, or sweets and more sweets?",
    "Tell me, what's on today's festive menu?",
]


def _parse(ics: str) -> dict:
    days = {}
    for ev in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", ics, re.S):
        d = re.search(r"DTSTART;VALUE=DATE:(\d{8})", ev)
        s = re.search(r"SUMMARY:(.*)", ev)
        if d and s and HINDU.search(s.group(1)):
            name = s.group(1).strip().replace("\\,", ",")
            days.setdefault(d.group(1), [])
            if name not in days[d.group(1)]:
                days[d.group(1)].append(name)
    return days


# Google's calendar is occasionally a day off when a tithi spans two days. (name, Google's date) ->
# right date
CORRECTIONS = {("Govardhan Puja", "20261109"): "20261110"}


def _corrected(days: dict) -> dict:
    days = {d: list(names) for d, names in days.items()}
    for (name, wrong), right in CORRECTIONS.items():
        if name in days.get(wrong, []):
            days[wrong].remove(name)
            if not days[wrong]:
                del days[wrong]
            days.setdefault(right, []).append(name)
    return days


def _load() -> dict:
    try:
        with open(_CACHE, encoding="utf-8") as f:
            cache = json.load(f)
        cache["days"] = _corrected(cache.get("days", {}))
        return cache
    except (OSError, ValueError, AttributeError):
        return {}


def calendar(refresh: bool = False) -> dict:
    """{YYYYMMDD: [festival names]}; refreshed from Google at most monthly."""
    cache = _load()
    try:
        age = (date.today() - date.fromisoformat(cache.get("fetched", "2000-01-01"))).days
    except ValueError:
        age = 9999
    if refresh or age >= REFRESH_DAYS or not cache.get("days"):
        try:
            r = requests.get(ICS_URL, timeout=15)
            r.raise_for_status()
            days = _parse(r.text)
            if days:
                cache = {"fetched": date.today().isoformat(), "days": _corrected(days)}
                os.makedirs(_DATA, exist_ok=True)
                with open(_CACHE, "w", encoding="utf-8") as f:
                    json.dump(cache, f, indent=0)
        except (requests.RequestException, OSError):
            pass                       # offline: the cached copy still knows the dates
    return cache.get("days", {})


def _meaning(name: str):
    for i, (pattern, display, line) in enumerate(MEANING):
        if re.search(pattern, name, re.I):
            return i, display, line
    return len(MEANING), name, "It's a day for lamps, prayers and good food."


def today(on: date = None) -> list:
    """Hindu festivals on this date, the main one first; [] on an ordinary day."""
    names = calendar().get((on or date.today()).strftime("%Y%m%d"), [])
    return sorted(names, key=lambda n: _meaning(n)[0])


def today_line(on: date = None) -> str:
    """'Today is Deepavali (also Naraka Chaturdasi).' for the system prompt, from the cached calendar only
    (never a network call mid-turn); '' otherwise."""
    on = on or date.today()
    days = _load().get("days", {})
    out = []
    names = sorted(days.get(on.strftime("%Y%m%d"), []), key=lambda n: _meaning(n)[0])
    if names:
        main = _meaning(names[0])[1]
        rest = [n for n in names[1:] if _meaning(n)[1] != main]
        out.append(f"Today is {main}" + (f" (also {', '.join(rest)})" if rest else "")
                   + ", a Hindu festival. If he asks what is special today, this is the "
                   "answer; wish him.")
    # The calendar knows; the next few weeks are listed here.
    soon = []
    for k in sorted(days):
        d = date(int(k[:4]), int(k[4:6]), int(k[6:]))
        if on < d <= on + timedelta(days=45):
            for n in sorted(days[k], key=lambda n: _meaning(n)[0]):
                label = _meaning(n)[1]
                if all(label not in s for s in soon):
                    soon.append(f"{label} ({d:%a %d %b})")
    if soon:
        out.append("Hindu festivals coming up: " + ", ".join(soon[:6]) + ".")
    if out:
        out.append("These come from the Indian holiday calendar: no search needed and no "
                   "sources to name; regional panchangs can differ by a day.")
    return "\n".join(out)


def _facts() -> dict:
    try:
        from brain.profile import all_facts
        return {f["key"]: f["value"] for f in all_facts()}
    except Exception:
        return {}


def _personal(facts: dict, on: date) -> list:
    """Friendly lines built only from what he has told Jarvis, each still true today."""
    lines = []
    project = (facts.get("projects") or "").split(";")[0].strip()
    if project:
        lines.append(f"Your {project} can wait a day; tonight the only things blinking should "
                     f"be the lamps, not an error LED.")
    return lines


def compose(names: list, facts: dict, on: date) -> str:
    """The wish: name, what the day is, one personal line, one question."""
    _, festival, meaning = _meaning(names[0])
    personal = _personal(facts, on)
    who = facts.get("name", OWNER).split()[0]
    parts = [f"Happy {festival}, {who}!", meaning]
    if personal:
        parts.append(personal[on.toordinal() % len(personal)])
    parts.append(QUESTIONS[on.toordinal() % len(QUESTIONS)])
    return " ".join(parts)


def wish(on: date = None) -> str:
    """Today's festival wish, or '' on an ordinary day."""
    on = on or date.today()
    names = today(on)
    return compose(names, _facts(), on) if names else ""


def told_today(on: date = None) -> bool:
    """Whether today's wish has already been given (on any device)."""
    try:
        with open(_WISH, encoding="utf-8") as f:
            saved = json.load(f)
        return saved.get("day") == (on or date.today()).isoformat() and bool(saved.get("told"))
    except (OSError, ValueError):
        return False


def mark_told(on: date = None) -> None:
    """Record that today's wish was given, so no other device repeats it."""
    try:
        os.makedirs(_DATA, exist_ok=True)
        with open(_WISH, "w", encoding="utf-8") as f:
            json.dump({"day": (on or date.today()).isoformat(), "told": True}, f)
    except OSError:
        pass
