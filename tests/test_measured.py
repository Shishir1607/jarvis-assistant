"""Weather and the laptop's own numbers: read, never guessed."""
import json

import pytest

from tools import laptop, weather, web_search


@pytest.fixture(autouse=True)
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(weather, "_FILE", tmp_path / "city.json")
    monkeypatch.setattr(laptop, "_FILE", tmp_path / "use.json")
    weather._asked["at"] = 0.0
    weather._places.clear()


@pytest.mark.parametrize("said,city,when", [
    ("What's the weather in Mumbai right now?", "Mumbai", ""), ("weather", "", ""), ("How's the weather today?", "", ""),
    ("What's the weather like tomorrow in Pune?", "Pune", "tomorrow"), ("Will it rain in Mumbai tomorrow?", "Mumbai", "tomorrow"),
    ("Jarvis, tell me the temperature in New York", "New York", ""), ("Aaj Jaipur ka mausam kaisa hai?", "Jaipur", ""),
])
def test_weather_is_understood(said, city, when):
    got = weather.wanted(said)
    assert got and got[1] == city and got[2] == when


@pytest.mark.parametrize("said", ["What is the temperature of the sun?", "I am in a meeting", "Whether it rains or not, call me", "I'm in trouble",
                                  "Write a poem about the weather in Pune", "What is weather forecasting?", "Pune", "yes"])
def test_not_weather(said):
    assert weather.wanted(said) is None


class _R:
    def __init__(self, d):
        self.d = d

    def raise_for_status(self):
        pass

    def json(self):
        return self.d


def _net(monkeypatch, places):
    def get(url, params=None, timeout=0):
        if "geocoding" in url:
            return _R({"results": places})
        return _R({"current": {"temperature_2m": 21.6, "apparent_temperature": 22, "relative_humidity_2m": 60, "weather_code": 2, "wind_speed_10m": 5},
                   "daily": {"temperature_2m_max": [27.4, 28], "temperature_2m_min": [16, 17], "precipitation_probability_max": [5, 70], "weather_code": [2, 61]}})
    monkeypatch.setattr(weather.requests, "get", get)


def test_the_right_place_and_its_numbers(monkeypatch):
    _net(monkeypatch, [{"name": "Mumbai Town", "country_code": "PK", "latitude": 1, "longitude": 1},
                       {"name": "Mumbai", "country_code": "IN", "population": 8000000, "latitude": 2, "longitude": 2}])
    assert weather.reply(weather.wanted("weather in Mumbai")) == "It's 22 degrees and partly cloudy in Mumbai, sir. Today goes from 16 to 27, with a 5 percent chance of rain."
    assert weather.reply(weather.wanted("Will it rain in Mumbai tomorrow?")).startswith("Probably, sir.")
    assert "abhi 22 degree" in weather.reply(weather.wanted("Aaj Mumbai ka mausam kaisa hai?"))


def test_another_town_is_never_passed_off_as_his(monkeypatch):
    _net(monkeypatch, [{"name": "Sunch'on", "country_code": "KP", "latitude": 1, "longitude": 1}])
    assert "couldn't find" in weather.reply(("weather", "Xyzabad", "", False, False))


def test_his_city_is_asked_for_and_remembered(monkeypatch):
    _net(monkeypatch, [{"name": "Jaipur", "country_code": "IN", "population": 9000000, "latitude": 2, "longitude": 2}])
    assert "Which city" in weather.reply(weather.wanted("What's the weather?"))
    assert "in Jaipur" in weather.reply(weather.wanted("Jaipur"))
    assert "Jaipur" in weather.reply(weather.wanted("My city is Jaipur"))
    assert "in Jaipur" in weather.reply(weather.wanted("How's the weather today?"))


@pytest.mark.parametrize("said,what", [
    ("How much battery do I have left?", "battery"), ("Is my laptop charging?", "battery"), ("battery", "battery"),
    ("How much memory is my laptop using and what uses the most?", "memory"), ("How is my laptop doing?", "status"),
    ("Why is my laptop so slow?", "status"), ("How much storage do I have left?", "space"), ("Which apps start when my laptop starts?", "startup"),
    ("What apps have I used the most today?", "used"), ("What's my screen time?", "used"), ("Stop tracking my app usage", "stop"),
])
def test_laptop_questions(said, what):
    assert laptop.wanted(said)[0] == what


@pytest.mark.parametrize("said", ["What is RAM?", "How does memory work in the brain?", "How do I improve my memory?", "What is a battery?",
                                  "How much battery does an ESP32 need?", "What apps should I use for notes?", "How much space is there on Mars?"])
def test_not_the_laptop(said):
    assert laptop.wanted(said) is None


def test_app_use_is_counted_never_guessed(monkeypatch):
    assert "only just started" in laptop.used()
    today = laptop.date.today().isoformat()
    laptop._save({"since": "2020-01-01 10:00", "days": {today: {"Chrome": 5400, "KiCad": 600}, "2020-01-01": {"Old": 9}}})
    assert laptop.used() == "Today, mostly Chrome for 1 hour 30 minutes and KiCad for 10 minutes, sir."
    assert "2020-01-01" not in json.loads(laptop._FILE.read_text())["days"]
    assert "cleared" in laptop.reply(("stop", "today")) and "not counting" in laptop.used()


def test_unrelated_headlines_are_dropped(monkeypatch):
    item = lambda t, h: f"<item><title>{t} - X</title><pubDate>Sun, 27 Dec 2026 {h:02d}:00:00 GMT</pubDate><source>X</source></item>"
    body = "<rss><channel>" + "".join(item(t, i) for i, t in enumerate(["ISRO launches", "Kick boxing final", "Isro budget", "New ISRO centre"])) + "</channel></rss>"
    r = _R({})
    r.content = body.encode()
    monkeypatch.setattr(web_search.requests, "get", lambda *a, **k: r)
    got = web_search.headlines("ISRO", 30)
    assert [t for _, _, t in got] == ["New ISRO centre", "Isro budget", "ISRO launches"]


# ── the laptop's volume, brightness and lock ──────────────────────────────────
@pytest.mark.parametrize("said,want", [
    ("Set the volume to 30 percent", ("volume", "set", 30)), ("volume 40", ("volume", "set", 40)), ("Turn the volume down a bit", ("volume", "down", None)),
    ("Mute the laptop", ("volume", "mute", None)), ("Set the screen brightness to 60 percent", ("brightness", "set", 60)), ("Dim the screen", ("brightness", "down", None)),
    ("Lock my laptop", ("lock", "", None)),
    ("Make the lights brighter", None), ("What is the volume of a sphere?", None), ("volume 250", None), ("Set the lights to 50 percent", None),
])
def test_control_words(said, want):
    from tools import controls
    assert controls.wanted(said) == want


def test_what_windows_reports_is_what_he_hears(monkeypatch):
    from tools import controls

    class V:
        v, m = 0.4, 0

        def Get(self):
            return min(self.v, 0.5)                 # a speaker that stops at half

        def Set(self, x, _):
            self.v = x

        def GetMute(self):
            return self.m

        def SetMute(self, m, _):
            self.m = m
    monkeypatch.setattr(controls, "_speaker", lambda v=V(): v)
    assert "50 percent" in controls.reply(("volume", "set", 90))
    asked = []
    monkeypatch.setattr(controls, "_brightness", lambda n: asked.append(n) or (n or 10))
    controls.reply(("brightness", "down", None))
    assert asked[-1] == 5                            # never quite black


# ── reminders: set in code, and never claimed ─────────────────────────────────
@pytest.mark.parametrize("said,want", [
    ("Remind me in 20 minutes to drink water", ("set", "drink water", "in 20 minutes")), ("Remind me to call mom at 6:30 pm", ("set", "call mom", "at 6:30 pm")),
    ("Jarvis, remind me at 5 to take the bread out", ("set", "take the bread out", "at 5")), ("Set a reminder for the meeting at 4 pm tomorrow", ("set", "the meeting", "at 4 pm tomorrow")),
    ("Cancel that reminder", ("cancel", "")), ("Cancel the water reminder", ("cancel", "water")),
    ("Remind me to buy milk", None), ("Remind me every day at 9 am to drink water", None), ("Cancel all reminders", None),
    ("Remind me to call Ravi at 5 and to pay rent at 6", None),
])
def test_reminder_words(said, want):
    from tools import reminders
    assert reminders.wanted(said) == want


def test_a_reminder_that_was_not_saved_is_never_claimed(monkeypatch):
    from brain import llm
    from tools import reminders
    assert reminders.claims("A reminder has been set for 20 minutes from now to drink water.")
    assert reminders.claims("I have cancelled the reminder to drink water.") and not reminders.claims("What time should I remind you, sir?")
    monkeypatch.setattr(llm, "_agent_stream", lambda *a, **k: iter([("token", "A reminder has been set, sir.")]))
    said = "".join(p for k, p in llm.stream_final("Remind me to buy milk later", []) if k == "token")
    assert "has been set" not in said and "Nothing has been changed" in said


def test_calculator_is_checked_against_what_was_typed(monkeypatch):
    from tools import pilot
    monkeypatch.setattr(pilot.time, "sleep", lambda s: None)
    shown = {"t": "Expression is 448 × 25="}
    monkeypatch.setattr(pilot, "Screen", lambda h, t: type("S", (), {"texts": [shown["t"], "Display is 11,200"]}))
    x = {"hwnd": 1, "title": "Calculator"}
    assert not pilot._typed_right(x, "48*25=")
    shown["t"] = "Expression is 48 × 25="
    assert pilot._typed_right(x, "48*25=")
    shown["t"] = "Expression is 1,250 + 3="
    assert pilot._typed_right(x, "1250+3=")


def test_a_word_in_his_last_reply_does_not_offer_the_app_launcher():
    from brain import toolsets
    news = [{"role": "assistant", "content": "ISRO will launch a rocket on Monday."}]
    assert "open_app_or_folder" not in toolsets.select("Explain what a phase locked loop does", news)
    assert "open_app_or_folder" in toolsets.select("open calculator", news)
    assert "open_app_or_folder" in toolsets.select("yes", [{"role": "assistant", "content": "Shall I open it?"}])


def test_a_page_about_someone_is_opened_in_code(monkeypatch):
    from tools import webpage
    talk = [{"role": "user", "content": "Tell me about J R R Tolkien"}, {"role": "assistant", "content": "A physicist."}]
    assert webpage.wanted("Open a web page about him", talk) == ("J R R Tolkien", False)
    assert webpage.wanted("Open the Wikipedia page about Ada Lovelace") == ("Ada Lovelace", True)
    assert webpage.wanted("Open his Wikipedia page", talk) == ("J R R Tolkien", True)
    for said in ("Open a web page about him", "Open Chrome", "Open the page", "Tell me about web pages"):
        assert webpage.wanted(said, []) is None
    opened = []
    monkeypatch.setattr(webpage, "_wikipedia", lambda w: ("J. R. R. Tolkien", "https://en.wikipedia.org/wiki/J._R._R._Tolkien"))
    monkeypatch.setattr(web_search, "_show", lambda url, title, *a: opened.append(url) or True)
    assert webpage.reply(("J R R Tolkien", False)) == "Opening the Wikipedia page on J. R. R. Tolkien, sir." and len(opened) == 1


def test_opening_is_never_claimed_when_nothing_opened(monkeypatch):
    from brain import llm
    monkeypatch.setattr(llm, "_agent_stream", lambda *a, **k: iter([("token", "Opening the page for you, sir.")]))
    said = "".join(p for k, p in llm.stream_final("Open that thing we spoke of the other day", []) if k == "token")
    assert "haven't opened anything" in said


def test_a_page_he_opened_is_closed_by_its_name(monkeypatch):
    from tools import my_tabs, windows
    tabs = [["J. R. R. Tolkien - Wikipedia", 1], ["Tolkien noodles recipe", 2], ["ISRO", 3]]
    monkeypatch.setattr(my_tabs, "_open_tabs", lambda: [(n, (lambda i=i: tabs.remove(next(t for t in tabs if t[1] == i)) or True), [i], False) for n, i in list(tabs)])
    monkeypatch.setattr(windows, "_windows", lambda: [])
    my_tabs._save([{"url": "u", "title": "j. r. r. tolkien - wikipedia", "id": [1], "at": my_tabs.time.time()}, {"url": "v", "title": "isro", "id": [3], "at": my_tabs.time.time()}])
    assert windows.close_target("the J R R Tolkien page").startswith("Closed the page")
    assert [t[0] for t in tabs] == ["Tolkien noodles recipe", "ISRO"]


def test_every_page_closed_is_counted(monkeypatch):
    from tools import my_tabs, windows
    tabs, slips = [["ISRO", 1], ["Black hole - Wikipedia", 2]], [0]

    def look():
        if slips[0]:
            slips[0] -= 1
            raise OSError("the tab was just going")
        return [(n, (lambda i=i: tabs.remove(next(t for t in tabs if t[1] == i)) or slips.__setitem__(0, 1) or True), [i], False) for n, i in list(tabs)]
    monkeypatch.setattr(my_tabs, "_open_tabs", look)
    monkeypatch.setattr(windows, "_windows", lambda: [])
    my_tabs._save([{"url": "u", "title": "isro", "id": [1], "at": my_tabs.time.time()}, {"url": "v", "title": "black hole - wikipedia", "id": [2], "at": my_tabs.time.time()}])
    assert windows.close_target("all the pages you opened") == "Closed the 2 pages I had opened."
