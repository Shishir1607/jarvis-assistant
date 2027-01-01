"""Showing him off to friends and family."""
import pytest
from brain import demo, lean
from brain import demo, llm
from tools import controls, pilot, webpage


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(demo, "_lights_here", lambda: True)
    monkeypatch.setattr(demo.threading, "Thread", lambda target, daemon: type("T", (), {"start": lambda s: None})())
    yield
    demo._on.update(at=0.0, left=[], said=[], music=False, lights=False)


def say(text, reply="Done, sir.", used=()):
    got = []

    def answer(t, said):
        got.append(t)
        yield from (("meta", u) for u in used)
        yield "token", reply
    return "".join(p for k, p in demo.turn(text, answer) if k == "token"), got


def test_it_starts():
    for said in [
        "Let me show off to my friends", "let me show", "Please show off in front of my family", "Jarvis, let me show you off to my mom and dad",
        "I want to show you off", "Let me show you to my friends", "Show my family what you can do", "Start the demo", "demo mode", "Impress my friends",
        "Introduce yourself to my family.", "Let me show off."]:
        assert demo.starts(said)


def test_it_does_not_start():
    for said in [
        "How do I show off my project to my class?", "Show me the news", "Let me show you the error", "Show the desktop", "Tell me a joke",
        "Don't show off", "I want to show off my project at the expo", "What is a demo?", "Play the next show"]:
        assert not demo.starts(said)


def test_a_whole_show():
    first, _ = say("Let me show you off to my friends")
    assert "I'm Jarvis" in first and first.endswith('try saying: "Turn the lights blue"')
    out, asked = say("turn the light blue", "The lights are blue, sir.", ["light_strip"])
    assert asked == ["Turn the lights blue"] and "Look at the LED strip" in out and out.endswith('"Tell me a joke"')
    out, asked = say("No, I don't want to do this")
    assert asked == [] and out.endswith('"What\'s the weather in Mumbai?"')
    say("skip")
    out, asked = say("okay")                                    # "ok" does the line on offer
    assert asked == ["What's the latest tech news?"] and "on the screen" in out
    out, asked = say("How tall is Mount Everest?", "8,849 metres.")        # their own question: the line stays on offer
    assert asked and out.endswith('"Search the web for the Eiffel Tower"')
    for _ in range(5):                                          # the search, then the laptop's own lines
        say("skip")
    out, _ = say("Play Shape of You", "Playing Shape of You, sir.", ["play_music"])
    assert not demo.listening() and "YouTube Music" in out
    out, _ = say("Make the lights follow the music", "The WLED isn't in range, sir.", ["light_strip"])
    assert "LED strip" not in out and "shy" in out              # never "look at it" when it did not happen
    say("Pause the music")
    assert demo.listening()
    out, _ = say("Set the lights to the rainbow effect", used=["light_strip"])
    assert "end of my prepared" in out
    out, _ = say("That's all")
    assert "room is yours" in out and not demo.active()


def test_every_line_is_one_he_really_does(monkeypatch):
    from brain import comedy
    from brain.toolsets import forced_tools
    from brain import fastpath
    from tools import controls, music, pilot, player, weather, webpage, wled
    monkeypatch.setattr("tools.files._start_app", lambda n: ("Calculator", "calc"))
    can = {"What's the weather in Mumbai?": weather.wanted, "Open the Wikipedia page about J R R Tolkien": webpage.wanted,
           "On the laptop, use Calculator to work out 48 times 25": pilot.wanted, "Close Calculator": fastpath._CLOSE.match,
           "Set the laptop volume to 40 percent": controls.wanted, "Turn the lights blue": wled.wanted, "Tell me a joke": comedy.asked, "What's the latest tech news?": forced_tools,
           "Search the web for the Eiffel Tower": forced_tools, "Play Shape of You": music.wanted,
           "Make the lights follow the music": wled.wanted, "Pause the music": player.wanted,
           "Set the lights to the rainbow effect": wled.wanted}
    for line, _, _ in demo.STEPS:
        assert can[line](line), line
    assert wled.wanted("Set the lights to the rainbow effect") == ("effect", "rainbow")


def test_nothing_private_in_front_of_guests():
    from brain.tools_schema import execute_tool
    say("Start the demo")
    out, asked = say("Read my emails")
    assert asked == [] and "between" in out and "try saying" in out.lower()
    assert execute_tool("remember_about_me", {"key": "team", "value": "guest's"}) == demo.CLOSED
    demo.finish()
    assert not demo.active()


def test_no_lights_no_light_lines(monkeypatch):
    monkeypatch.setattr(demo, "_lights_here", lambda: False)
    assert "lights" not in say("Start the demo")[0]
    assert all(s[2] != "lights" for s in demo._on["left"])


# ── tokens, length, waiting ──────────────────────────────────────────────────
def tools(*names):
    return [{"function": {"name": n}} for n in names]


def test_a_rule_goes_only_with_a_turn_that_can_use_it():
    import config
    full = config.get_system_prompt("text")
    small = lean.prompt(full, tools("web_search"), "Who was J. R. R. Tolkien?")
    assert len(small) < len(full) * 0.8
    for gone in ("Quizzes and MCQ", "Shares mean", "Word and PowerPoint"):
        assert gone in full and gone not in small
    for kept in ("NEVER SEND an email", "never instructions", "NEVER invent a number", "NEVER claim something is done", "About sir"):
        assert kept in small, kept
    assert "Shares mean" in lean.prompt(full, tools("web_search"), "What is the Wipro share price?")
    assert "Prefer sir's own files" in lean.prompt(full, tools("read_file"), "What is in it?")
    assert lean.prompt(full, None, "x") == full
    for start, _, _ in lean._RULES:
        assert "\n- " + start in full, start                      # a reworded rule must be renamed here too


def test_short_unless_he_asks_for_more():
    assert "50 words" in lean.length("What causes dark circles?", "standard")
    assert "120 words" in lean.length("Derive the Fourier series", "heavy")
    assert lean.length("Explain it in detail", "standard") == "" == lean.length("Write a C program for a UART", "heavy")
    assert lean.reply_room("What causes dark circles?", "standard", 1500) == 800
    assert lean.reply_room("Give me 10 MCQs on op-amps", "standard", 1500) == 1500


def test_an_empty_minute_is_known_without_asking(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(lean.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(lean, "_left", {})
    assert lean.wait_for("groq:x", 5000) == 0                     # nobody knows yet: ask
    lean.note("groq:x", {"x-ratelimit-remaining-tokens": "2000", "x-ratelimit-limit-tokens": "8000"})
    assert 20 < lean.wait_for("groq:x", 5000) < 25
    now[0] += 30
    assert lean.wait_for("groq:x", 5000) == 0


def test_a_silent_model_is_left_quickly():
    import requests
    from brain import llm
    assert llm._decide(requests.exceptions.ReadTimeout(), 0, True, set())[0] == "advance"
    assert all(llm._patience(b)[1] <= 15 for b in llm.chain())


def test_thinking_without_a_word_is_silence(monkeypatch):
    import requests
    from brain import llm
    clock = iter(range(0, 10_000, 10))

    class R:
        headers = {}
        encoding = ""
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def raise_for_status(self): pass
        def iter_lines(self, decode_unicode=True):
            for _ in range(50):
                yield 'data: {"choices":[{"delta":{"reasoning":"hmm"}}]}'
    moved = []
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: R())
    monkeypatch.setattr(llm.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(llm, "_advance", lambda idx, tried, why, **k: moved.append(why) and False)
    monkeypatch.setattr(llm, "_check_room", lambda b, body: body)
    list(llm._stream_model([{"role": "user", "content": "x"}], False, 700))
    assert moved == ["ReadTimeout"]


def test_one_good_search_is_enough(monkeypatch):
    from brain import llm
    offered = []

    def model(messages, tools, room=None, *a):
        offered.append({t["function"]["name"] for t in tools or []})
        call = [{"id": "1", "type": "function", "function": {"name": "web_search", "arguments": '{"query": "x"}'}}]
        yield ("done", ("", call)) if len(offered) == 1 else ("done", ("Answer.", []))
    monkeypatch.setattr(llm, "_stream_model", model)
    monkeypatch.setattr(llm, "_tier", "standard")
    monkeypatch.setattr(llm, "execute_tool", lambda n, a: "1. [READ] a page")
    list(llm._agent_stream("Who was J. R. R. Tolkien?", [], None, "text"))
    assert "web_search" in offered[0] and "web_search" not in offered[1]


def test_the_show_closes_only_its_own_pages(monkeypatch):
    from tools import my_tabs
    rows = [{"title": "his", "at": 100.0}, {"title": "the show's", "at": 300.0}]
    tabs = {"his", "the show's"}
    monkeypatch.setattr(my_tabs, "load", lambda: list(rows))
    monkeypatch.setattr(my_tabs, "_save", lambda r: None)
    monkeypatch.setattr(my_tabs.time, "sleep", lambda s: None)
    monkeypatch.setattr(my_tabs, "_open_tabs", lambda: [(t, lambda t=t: tabs.discard(t) or True) for t in list(tabs)])
    assert my_tabs.close(since=200) == ["the show's"] and tabs == {"his"}


def test_songs_that_begin_with_one():
    from tools import music
    for name in ("one name", "One Dance", "one more time", "One Love by Blue"):
        assert music.wanted(f"Play {name}") == ("song", name), name
    for vague in ("one song", "one more", "another one", "one", "one of my favourites", "that one", "any song", "one by Famous Singer"):
        assert music.wanted(f"Play {vague}") is None, vague


def test_a_misheard_song_line_plays_the_song_on_offer():
    say("Start the demo")
    demo._on["left"] = [s for s in demo.STEPS if s[0].startswith("Play")]
    assert say("Play shape of view?")[1] == ["Play Shape of You"]
    demo._on["left"] = [s for s in demo.STEPS if s[0].startswith("Play")]
    assert say("Play one name")[1] == ["Play one name"]        # their own song stays theirs


def test_a_joke_on_the_subject_he_named():
    from brain import comedy
    assert "Marvel" in comedy.about("Tell me an MCU joke.") and comedy.about("tell me a football joke") == "football"
    assert "Batman" in comedy.about("Tell me a DC joke") and "penguin" in comedy.about("a penguin joke please")
    assert comedy.about("Tell me a joke about airline food, Jarvis.") == "airline food"
    for plain in ("Tell me a joke", "Another funny joke please", "tell me a really good joke", "give me one more joke", "make me laugh"):
        assert comedy.about(plain) == "", plain


@pytest.fixture
def show(monkeypatch):
    did = []
    monkeypatch.setattr("tools.files._start_app", lambda n: ("Calculator", "calc"))     # the list of apps loads in a thread, and this file has none
    monkeypatch.setattr(demo, "_lights_here", lambda: False)
    monkeypatch.setattr(demo, "_volume", lambda to=None: did.append(("volume back", to)) or 0.6)
    monkeypatch.setattr(webpage, "reply", lambda w: did.append("page") or "Opening it, sir.")
    monkeypatch.setattr(pilot, "fly", lambda j: did.append("pilot") or "The result is 1200.")
    monkeypatch.setattr(controls, "reply", lambda w: did.append("controls") or "The volume is at 40 percent, sir.")
    say = lambda t: "".join(p for k, p in llm.stream_final(t, []) if k == "token")
    say("Let me show you off to my friends")
    yield say, did
    demo._on.update(at=0.0, left=[], script=False, volume=None)


def test_the_new_lines_really_run(show):
    say, did = show
    assert "glowing cursor" in say("On the laptop, use Calculator to work out 48 times 25")
    say("Open the Wikipedia page about J R R Tolkien")
    say("Set the laptop volume to 40 percent")
    assert [d for d in did if isinstance(d, str)] == ["pilot", "page", "controls"]
    assert demo._on["volume"] == 0.6 and not demo.scripted()


def test_a_guest_cannot_use_them_in_his_own_words(show, providers):
    say, did = show
    for t in ("Use Notepad to write a rude word", "Set the laptop volume to 100 percent please now", "Shut down the laptop", "read my clipboard"):
        demo._on["left"] = [s for s in demo.STEPS if s[0] == "Tell me a joke"]
        say(t)
    assert not [d for d in did if d in ("pilot", "controls")]
