# tools/weather.py — the weather, measured, with no language model.
#
# Open-Meteo gives both the place and the numbers, free and without a key. (Open Ultron's idea.)
# Only a city name is sent.
import difflib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

_FILE = Path(__file__).resolve().parent.parent / "data" / "home_city.json"
_SKY = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "foggy", 48: "foggy", 51: "drizzling",
        53: "drizzling", 55: "drizzling", 61: "raining lightly", 63: "raining", 65: "raining hard", 71: "snowing lightly",
        73: "snowing", 75: "snowing hard", 80: "showery", 81: "showery", 82: "raining very hard", 95: "stormy",
        96: "stormy with hail", 99: "stormy with hail"}
_HINGLISH = {"clear": "aasmaan saaf hai", "mostly clear": "aasmaan lagbhag saaf hai", "partly cloudy": "thode badal hain",
             "overcast": "badal chhaye hain", "foggy": "kohra hai", "drizzling": "halki boondabaandi hai",
             "raining lightly": "halki baarish hai", "raining": "baarish ho rahi hai", "raining hard": "tez baarish hai",
             "showery": "baarish ke jhonke hain", "stormy": "toofan hai"}
_LEAD = r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:please )?"
_WHEN = r"(?P<{}>\b(?:today|tomorrow|now|right now|currently|tonight|this (?:morning|afternoon|evening))\b)?"
_PLACE = r"(?: (?:in|at|for|of) (?:the )?(?P<city>[A-Za-z][A-Za-z .'-]{1,40}?))?"
_ASK = re.compile(_LEAD + r"(?:(?:what(?:'s|s| is| will)?|how(?:'s|s| is| will)?|tell me|check|show me|give me)(?: about)? )?(?:be )?(?:the |today'?s |tomorrow'?s |current )*"
                  r"(?:weather|temperature|forecast)(?: forecast| report| update)?(?: be)?(?: like)?(?: " + _WHEN.format("w1")[:-1] + r"?)?" + _PLACE + r"(?: " + _WHEN.format("w2")[:-1] + r"?)?(?: please)?(?: jarvis)?(?: sir)?\W*$", re.I)
_RAIN = re.compile(_LEAD + r"(?:will|is) it (?:going to |gonna )?(?:rain|raining)" + r"(?: " + _WHEN.format("w1")[:-1] + r"?)?" + _PLACE + r"(?: " + _WHEN.format("w2")[:-1] + r"?)?\W*$", re.I)
_HINDI = re.compile(_LEAD + r"(?:(?P<w1>aaj|kal|abhi) )?(?:(?P<city>[A-Za-z]{3,20}) (?:ka|mein|me|ki) )?(?:(?P<w2>aaj|kal|abhi) )?(?:ka )?(?:mausam|temperature) (?:kaisa|kitna|kya)(?: rahega| hoga)?(?: hai)?\W*$", re.I)
_HOME = re.compile(_LEAD + r"(?:my (?:home )?city is|(?:i (?:live|stay)|i am|i'm) (?:now )?(?:living |staying )?in|i(?:'ve| have) moved to|set my city to) (?:the )?(?P<city>[A-Za-z][A-Za-z .'-]{2,30}?)(?: now)?\W*$", re.I)
_NOW_CALLED = {"mumbai": "Mumbai", "bombay": "Mumbai", "madras": "Chennai", "calcutta": "Kolkata", "mysore": "Mysuru",
               "poona": "Pune", "vizag": "Visakhapatnam", "trivandrum": "Thiruvananthapuram", "mangalore": "Mangaluru",
               "hubli": "Hubballi", "gurgaon": "Gurugram", "pondicherry": "Puducherry", "belgaum": "Belagavi", "cochin": "Kochi"}
_STATES = {"goa": "Margao", "kerala": "Kochi", "karnataka": "Bengaluru", "telangana": "Hyderabad", "tamil nadu": "Chennai",
           "maharashtra": "Mumbai", "punjab": "Ludhiana", "rajasthan": "Jaipur", "gujarat": "Ahmedabad", "kashmir": "Srinagar",
           "ladakh": "Leh", "sikkim": "Gangtok", "assam": "Guwahati", "andhra pradesh": "Vijayawada", "uttar pradesh": "Lucknow",
           "bihar": "Patna", "odisha": "Bhubaneswar", "west bengal": "Kolkata", "haryana": "Gurugram", "himachal pradesh": "Shimla",
           "uttarakhand": "Dehradun", "madhya pradesh": "Bhopal", "chhattisgarh": "Raipur", "jharkhand": "Ranchi", "meghalaya": "Shillong"}
_NOT_A_CITY = re.compile(r"\b(?:sun|moon|mars|venus|earth|space|water|cpu|gpu|processor|laptop|room|body|oven|core|fire|space)\b", re.I)
_HERE = {"here", "my city", "my area", "my place", "town", "outside"}
_asked = {"at": 0.0, "when": ""}
_places = {}


def home() -> str:
    try:
        return str(json.loads(_FILE.read_text(encoding="utf-8"))["city"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def wanted(text: str):
    """('weather', city, when, hinglish, rain) | ('home', city), or None."""
    text = (text or "").strip()
    if len(text) > 110:
        return None
    if _asked["at"] and time.time() - _asked["at"] < 60 and re.fullmatch(r"\W*(?:in |for )?([A-Za-z][A-Za-z ]{2,25})\W*", text) \
            and len(text.split()) <= 3 and not re.search(r"\b(?:no|stop|cancel|never|nothing|yes|open|close|play|thanks?)\b", text, re.I):
        when, _asked["at"] = _asked["when"], 0.0
        return ("weather", re.sub(r"^\W*(?:in |for )?|\W*$", "", text, flags=re.I), when, False, False)
    _asked["at"] = 0.0
    m = _HINDI.match(text)
    if m:
        when = "tomorrow" if "kal" in (m["w1"] or "", m["w2"] or "") else ""
        city = m["city"] or ""
        return ("weather", "" if city.lower() in ("aaj", "kal", "abhi", "yahan") else city, when, True, False)
    for rx in (_ASK, _RAIN):
        m = rx.match(text)
        if m:
            when = f"{m['w1'] or ''} {m['w2'] or ''}".lower()
            city = (m["city"] or "").strip(" .'-")
            if _NOT_A_CITY.search(city):
                return None
            tail = re.search(r"\s+(today|tomorrow|now|right now|currently|tonight)$", city, re.I)
            if tail:
                when, city = when + tail[1].lower(), city[: tail.start()]
            return ("weather", "" if city.lower() in _HERE else city, "tomorrow" if "tomorrow" in when else "", False, rx is _RAIN)
    m = _HOME.match(text)
    if m and re.search(r"city|live|stay|moved", text, re.I):
        return ("home", m["city"].strip())
    return None


def _place(city: str):
    key = city.lower()
    if key not in _places:
        name = _STATES.get(key) or _NOW_CALLED.get(key, city)
        r = requests.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": name, "count": 10}, timeout=6)
        r.raise_for_status()
        found = r.json().get("results") or []
        same = [p for p in found if difflib.SequenceMatcher(None, name.lower(), p["name"].lower()).ratio() > 0.8]
        size = lambda p: p.get("population") or 0
        india = [p for p in same if p.get("country_code") == "IN" and size(p) > 100000]
        if not india and max(map(size, same), default=0) < 200000:       # Leh, not a Leh in America
            india = [p for p in same if p.get("country_code") == "IN"]
        best = max(india or same, key=size, default=None)
        if best:
            said = city if city[:1].isupper() else city.title()
            if key in _STATES:
                said = f"{name}, {said}"
            elif best.get("country_code") != "IN" and size(best) < 500000 and best.get("country"):
                said += f", {best['country']}"          # so a mix-up can be heard
            best = {**best, "name": said}
        _places[key] = best
    return _places[key]


def look(city: str):
    """(place, now, days) or a sentence saying why not."""
    try:
        try:
            p = _place(city)
        except requests.Timeout:                    # one slow moment
            p = _place(city)
        if not p:
            return f"I couldn't find a place called {city}, sir."
        ask = lambda **k: requests.get("https://api.open-meteo.com/v1/forecast", timeout=6, **k)
        params = {
            "latitude": p["latitude"], "longitude": p["longitude"], "timezone": "auto", "forecast_days": 2,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"}
        try:
            r = ask(params=params)
        except requests.Timeout:
            r = ask(params=params)
        r.raise_for_status()
        got = r.json()
        return p, got["current"], got["daily"]
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"[Jarvis] weather: {type(e).__name__}")
        return "The weather service isn't answering just now, sir."


def _a(n: int) -> str:
    return ("an " if str(n)[0] == "8" or n in (11, 18) else "a ") + f"{n} percent"


def reply(want) -> str:
    if want[0] == "home":
        p = None
        try:
            p = _place(want[1])
        except requests.RequestException:
            pass
        name = p["name"] if p else want[1].title()
        _FILE.parent.mkdir(exist_ok=True)
        _FILE.write_text(json.dumps({"city": name}), encoding="utf-8")
        return f"Noted, sir. I'll use {name} for the weather."
    _, city, when, hinglish, rain = want
    city = city or home()
    if not city:
        _asked.update(at=time.time(), when=when)
        return "Which city, sir? Say \"my city is\" and its name, and I'll remember it."
    got = look(city)
    if isinstance(got, str):
        return got
    p, now, day = got
    name, i = p["name"], 1 if when == "tomorrow" else 0
    high, low = round(day["temperature_2m_max"][i]), round(day["temperature_2m_min"][i])
    wet = day["precipitation_probability_max"][i] or 0
    if i:
        sky = _SKY.get(day["weather_code"][i], "mixed")
        if hinglish:
            return f"Kal {name} mein {low} se {high} degree rahega, sir. Baarish ka chance {wet} percent hai."
        sky = {"raining": "rainy", "raining lightly": "lightly rainy", "raining hard": "very rainy", "raining very hard": "very rainy", "drizzling": "drizzly"}.get(sky, sky)
        first = f"{'Probably' if wet >= 50 else 'Unlikely'}, sir. " if rain else ""
        return first + f"Tomorrow in {name}: {sky}, {low} to {high} degrees, with {_a(wet)} chance of rain" + ("." if rain else ", sir.")
    one = lambda n: f"{n} degree" + ("" if abs(n) == 1 else "s")
    t, feels, sky = round(now["temperature_2m"]), round(now["apparent_temperature"]), _SKY.get(now["weather_code"], "mixed")
    if hinglish:
        return (f"{name} mein abhi {t} degree hai aur {_HINGLISH.get(sky, sky)}, sir. "
                f"Aaj {low} se {high} degree, baarish ka chance {wet} percent.")
    first = ""
    if rain:
        first = "It is now, sir. " if now["weather_code"] >= 51 else f"{'Probably' if wet >= 50 else 'Unlikely'}, sir. "
    return (first + f"It's {one(t)} and {sky} in {name}" + (f", though it feels like {feels}" if abs(feels - t) >= 3 else "")
            + ("." if rain else ", sir.") + f" Today goes from {low} to {high}, with {_a(wet)} chance of rain.")
