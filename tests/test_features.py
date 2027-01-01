"""Things that once went wrong or were missing, each with a sentence that showed it."""
import json
import os
import re
import time
from types import SimpleNamespace

import pytest

from brain import demo, honest, llm, myself
from tools import briefing, browser, clocks, codefile, files, laptop, office, pilot, routines, tidy, web_search, webpage, wled, youtube


def says(text, history=()):
    return "".join(p for k, p in llm.stream_final(text, list(history), interface="text") if k == "token")


def model(monkeypatch, reply, tool=None):
    """The model answers [reply]; with [tool], it uses that one first."""
    def turn(messages, interface=None, on_tool=None, results=None, **_):
        if tool and on_tool:
            on_tool(tool, {})
        yield "token", reply
    monkeypatch.setattr(llm, "_openai_stream", turn, raising=False)
    monkeypatch.setattr(llm, "_retry_all_down", lambda make: turn([], on_tool=None))


# ── never claim what was not done ────────────────────────────────────────────
WELCOME = ("Welcome back, sir. I've closed the previously opened sites, paused any media, and reset the lights to their default look. "
           "How can I help you today?")


def test_a_reply_loses_what_was_not_done(monkeypatch):
    model(monkeypatch, WELCOME)
    out = says("Hey, I haven't been with you in a while. How are you?")
    assert "closed" not in out and "lights" not in out and "Welcome back" in out and "help you" in out


def test_what_a_tool_did_may_be_said():
    asked = "Close those and tidy up"
    assert "".join(t for _, t in honest.kept([("token", WELCOME)], asked, lambda: True)) == WELCOME
    alone = "".join(t for _, t in honest.kept([("token", "I've opened the WhatsApp window, sir.")], "send it", lambda: False))
    assert alone == honest.NOTHING


def test_plain_talk_is_not_a_claim():
    for t in ["The app is open source, sir.", "A window of opportunity, sir.", "The capacitor is charged through the resistor.", "You closed the deal, sir.",
              "Music is organised sound.", "I have read about it, sir."]:
        assert not honest.claims(t), t
    for t in ["The WhatsApp window is now open, sir.", "The lights have been changed, sir.", "I've paused the music.", "Done, sir. Opened the calculator for you, sir."]:
        assert honest.claims(t), t
    talk = "I closed the tab you named, sir."
    assert "".join(t for _, t in honest.kept([("token", talk)], "Did you close the tab?", lambda: False)) == talk


def test_lights_and_the_time_together(monkeypatch):
    monkeypatch.setattr(wled, "reply", lambda a, v="": f"[{a} {v}]")
    out = says("Change the lights. What's that time?")
    assert re.match(r"It's \d{1,2}:\d\d [AP]M, sir\. \[effect \]$", out)
    assert wled.wanted("Change the lights.") == ("effect", "")


def test_to_default_means_the_lights_just_after_them():
    talk = [{"role": "user", "content": "Turn the lights blue"}, {"role": "assistant", "content": "The lights are blue, sir."}]
    assert wled.wanted("It's to default.", talk) == ("default", "")
    assert wled.wanted("It's to default.", [{"role": "user", "content": "hi"}]) is None


# ── his brain, from the settings ─────────────────────────────────────────────
def test_his_brain_is_told_from_the_settings():
    import config
    out = says("What does your brain consist of?")
    assert str(len(config.BRAIN_CHAIN)) in out and myself.MINE in out
    full = says("Show me that list. Later on, my love.", [{"role": "assistant", "content": out}])
    assert full.count("\n") == len(config.BRAIN_CHAIN) + 1 and not re.search("llama|mistral|claude", full, re.I)
    assert myself.wanted("Show me that list.", [{"role": "assistant", "content": "Milk, eggs."}]) is None
    for t in ["What's your name?", "What is the brain made of?", "What is on your mind about Kerala?"]:
        assert myself.wanted(t) is None, t


# ── clock, calculator ────────────────────────────────────────────────────────
def test_a_stopwatch_and_a_five_second_timer(monkeypatch):
    did = []
    monkeypatch.setattr(pilot, "stopwatch", lambda how: did.append(how) or "The stopwatch is running, sir.")
    monkeypatch.setattr(clocks, "timer", lambda s: did.append(s) or f"Your {clocks._named(s)} timer is running, sir.")
    out = says("I want you to open the clock in my laptop and set a stopwatch and start a timer to count till 5 seconds.")
    assert did == ["start", 5] and out == "The stopwatch is running. Your 5 second timer is running, sir."


def test_timers_of_any_length(monkeypatch):
    for said, secs in {"Set a timer for 5 minutes": 300, "Start a 30 second timer": 30, "Set a timer for an hour and a half": 5400, "Count down from ten": 0,
                       "Set a timer for 2 minutes and 30 seconds": 150}.items():
        assert (clocks.wanted(said) or {"timer": 0})["timer"] == secs, said
    for t in ["Write a program for a timer of 5 seconds", "What is a 555 timer?", "Explain the stopwatch project", "Turn off the lights in 5 minutes"]:
        assert clocks.wanted(t) is None, t


def test_a_short_timer_really_rings():
    from tools import reminders
    heard = []
    reminders._fire_listeners.append(heard.append)
    try:
        if not reminders.scheduler.running:
            pytest.skip("the scheduler is the server's")
        clocks.timer(1)
        for _ in range(30):
            time.sleep(0.1)
            if heard:
                break
        assert heard == ["Your 1 second timer is up."]
    finally:
        reminders._fire_listeners.remove(heard.append) if heard.append in reminders._fire_listeners else None


def test_the_root_is_known_even_when_calculator_loses_a_key(monkeypatch):
    shown = iter(["0"] * 50)
    monkeypatch.setattr(pilot.time, "sleep", lambda s: None)
    monkeypatch.setattr(pilot, "_shown", lambda x: next(shown, "0"))
    tries = []
    monkeypatch.setattr(pilot, "_root_once", lambda x, what, esc: tries.append(1) or pilot._LOST + " as I typed them, sir. I make it 1,946,133.9128.")
    _, task = pilot._split("open the calculator and tell me what's the root of 11862 plus square of 1395")
    assert pilot._root(task) == ("√11862", "+", "1395²")
    assert "1,946,133.9" in pilot._take_root({}, ("√11862", "+", "1395²"), None) and len(tries) == 2


def test_try_again_means_the_job_that_failed(monkeypatch):
    assert pilot.wanted("Can you try again?") == ""
    pilot._failed.update(task="open the calculator and add 2 and 3", at=time.time())
    assert pilot.wanted("Can you try again?") == "open the calculator and add 2 and 3"
    pilot._failed.update(at=time.time() - 999)
    assert pilot.wanted("Can you try again?") == ""


# ── programs and documents ───────────────────────────────────────────────────
CODE = "```python\n# triangle_type.py\na = 1\nprint(a)\n```\nRun it with Python."


def test_a_program_is_saved_and_shown(monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda *a, **k: CODE)
    opened = []
    monkeypatch.setattr(codefile, "_editor", lambda: "Code.exe")
    monkeypatch.setattr(codefile.os, "startfile", lambda exe, arguments="": opened.append(arguments), raising=False)
    monkeypatch.setenv("JARVIS_OPEN_SITES", "1")
    ask = "Write a code to find the type of a triangle, and open VS code once you do it."
    assert codefile.wanted(ask)[0] == "write"
    out = says(ask)
    path = os.path.join(codefile.DIR, "triangle_type.py")
    assert os.path.isfile(path) and opened == [f'"{path}"'] and "triangle_type.py" in out and "opening in VS Code" in out
    says(ask)
    assert sorted(os.listdir(codefile.DIR)) == ["triangle_type.py", "triangle_type_2.py"]      # never written over
    assert codefile.wanted("Open it in VS Code", [{"role": "assistant", "content": CODE}])[0] == "open"
    assert codefile.wanted("How do I use Claude Code in VS Code?") is None


def test_a_program_that_does_not_parse_is_not_saved(monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda *a, **k: "```python\ndef (:\n```")
    assert "saved nothing" in codefile.reply(("write", "x")) and not os.path.isdir(codefile.DIR)


def test_a_document_is_named_and_can_be_opened_again():
    path = os.path.join(office.OUT_DIR, "Waves.docx")
    said = office.spoken(f"MADE: a Word document 'Waves' saved as {path}. It is open on the laptop.")
    assert "called Waves" in said and "open on the laptop" in said and office.spoken("something else") == ""
    assert office.wanted("Open the document you made") == ("open", "docx") and office.wanted("Open the slides") == ("open", "pptx")
    assert office.wanted("Open the document about my fees") is None
    assert "haven't made" in office.reply(("open", "docx"))
    os.makedirs(office.OUT_DIR, exist_ok=True)
    open(path, "w").close()
    assert office.reply(("open", "docx")) == "Opening Waves, sir."


# ── YouTube, news, pages ─────────────────────────────────────────────────────
def test_trending_is_a_video_and_not_the_news(monkeypatch):
    opened = []
    monkeypatch.setattr(youtube, "_list", lambda url, n: [{"id": "a1", "title": "Big Song (Official Video)", "view_count": 21000000}, {"id": "b2", "title": "Next One"}])
    monkeypatch.setattr(files, "open_url", lambda u: opened.append(u))
    out = says("Play the most trending video on YouTube.")
    assert opened == ["https://www.youtube.com/watch?v=a1"] and "Playing Big Song, sir" in out and "2.1 crore" in out
    out = says("play the most trending music in YouTube music")
    assert opened[-1] == "https://music.youtube.com/watch?v=a1"
    for t in ["What's the trending news?", "Play a song by Arijit", "What is trending on Twitter?"]:
        assert youtube.wanted(t) is None, t


def test_open_the_first_one_is_the_first_of_what_he_was_just_told(monkeypatch):
    web_search.CHOICES.update(pages=[("Old", "https://old.example", "Old")], at=time.time() - 480)
    web_search.offer([("New", "https://new.example", "New"), ("Two", "https://two.example", "Two")])
    opened = []
    monkeypatch.setattr(files, "open_url", lambda u, *a, **k: opened.append(u))
    monkeypatch.setattr(web_search, "open_url", lambda u, *a, **k: opened.append(u), raising=False)
    got = web_search.pick("Open the first one.", False)
    assert "new.example" in str(got) + str(opened)


def test_google_pay_is_not_google(monkeypatch):
    opened = []
    monkeypatch.setattr(files, "open_url", lambda u, *a, **k: opened.append(u))
    assert not files._only_filler("google pay", "google") and files._only_filler("gmail please", "gmail") and files._only_filler("google maps", "maps")


def test_told_and_opened():
    assert webpage.wanted("Tell me something about Photosynthesis and open the Google webpage.", []) == ("Photosynthesis", False, True)


# ── routines and the show ────────────────────────────────────────────────────
def test_a_routine_is_heard_through_the_room(monkeypatch):
    routines._FILE.write_text(json.dumps({"film time": {"steps": ["make the lights follow the video"], "stop": []}}), encoding="utf8")
    got = routines.wanted("Start film time. What is it? I don't know. I don't know.")
    assert got and got[0] == "run" and got[1] == "film time"
    for said in ("Film time on my laptop.", "Film time and laptop.", "Start film time in the laptop"):
        assert (routines.wanted(said) or ("",))[:2] == ("run", "film time"), said
    assert routines.wanted("Stop film time on my laptop")[:2] == ("stop", "film time")
    assert routines.wanted("Start film time. No, don't.") is None or routines.wanted("Start film time. No, don't.")[0] != "run"
    from tools import lightapps
    monkeypatch.setattr(lightapps, "running", lambda: "")
    assert not routines.wanted("Start or stop with your time.")
    monkeypatch.setattr(lightapps, "running", lambda: "video")
    monkeypatch.setattr(routines, "_which", lambda s: ("light", ("video", "")))
    assert routines.wanted("Start or stop with your time.")[:2] == ("stop", "film time")


def test_a_line_done_by_the_phone_is_not_offered_again(monkeypatch):
    monkeypatch.setattr(demo, "_lights_here", lambda: True)
    began = "".join(p for k, p in demo.turn("Let me show you off to my friends", lambda *a: iter(())) if k == "token")
    assert "give you a line to say" in began
    n = len(demo._on["left"])
    demo.catch_up([{"role": "assistant", "content": began}, {"role": "user", "content": "Turn the lights blue"}, {"role": "assistant", "content": "The lights are blue, sir."}])
    assert len(demo._on["left"]) == n - 1 and all(s[0] != "Turn the lights blue" for s in demo._on["left"])
    demo.finish()


# ── morning, startup, temporary files, the browser ───────────────────────────
def test_the_morning_brief(monkeypatch):
    for t in ["Give me my morning brief", "Brief me", "Morning briefing please"]:
        assert briefing.wanted(t), t
    for t in ["Keep it brief", "Write a brief about RAM", "Give me a brief history of India"]:
        assert not briefing.wanted(t), t


def test_temporary_files_wait_for_his_yes(monkeypatch, tmp_path):
    old, new = tmp_path / "old.tmp", tmp_path / "new.tmp"
    for f in (old, new):
        f.write_bytes(b"x" * 2_000_000)
    monkeypatch.setattr(tidy, "_folder", lambda: str(tmp_path))
    monkeypatch.setattr(tidy, "_old_files", lambda: iter([(str(old), 2_000_000)]))
    assert "Shall I?" in says("Clean up the temporary files") and old.exists()
    assert says("no") == "Left as it is, sir." and tidy.wanted("yes") is None and tidy.wanted("no") is None and old.exists()
    says("Clean up the temporary files")
    assert "1 old temporary files are gone" in says("Yes") and not old.exists() and new.exists()


def test_only_old_files_count(monkeypatch, tmp_path):
    (tmp_path / "new.tmp").write_bytes(b"x")
    monkeypatch.setattr(tidy, "_folder", lambda: str(tmp_path))
    assert list(tidy._old_files()) == []
    monkeypatch.setattr(tidy, "OLD", -10)
    assert [os.path.basename(p) for p, _ in tidy._old_files()] == ["new.tmp"]


def test_a_startup_app_waits_for_his_yes(monkeypatch):
    did = []
    monkeypatch.setattr(laptop, "startup_rows", lambda: [{"id": "k", "name": "Spotify", "on": True, "all": False}])
    monkeypatch.setattr(laptop, "set_startup", lambda ident, on: did.append((ident, on)) or True)
    assert "Say yes" in says("Stop Spotify from starting with Windows") and did == []
    assert "no longer start" in says("yes") and did == [("k", False)]


def test_the_browser_page_by_voice(monkeypatch):
    for said, want in {"Scroll down": ("down", False), "scroll up a little": ("up", True), "Next tab": ("next", False), "Go back": ("back", False),
                       "Refresh the page": ("refresh", False), "Go to the top": ("top", False)}.items():
        assert browser.wanted(said) == want, said
    for t in ["Go back to sleep", "What is a scroll?", "Next song", "Close the tab"]:
        assert browser.wanted(t) is None, t
    assert "don't see a web page" in says("Scroll down")


def test_an_old_time_is_never_read_out():
    """"It is 11:20 AM, sir", copied from the morning's chat."""
    from datetime import datetime
    got = "".join(t for _, t in honest.kept([("token", "It is 3:07 AM, sir.")], "Try again", lambda: False))
    assert got in {f"It is {datetime.now():%I:%M %p}, sir.".replace("is 0", "is ")} or datetime.now().second < 2
    far = "It is 3:07 AM in Tokyo, sir."
    assert "".join(t for _, t in honest.kept([("token", far)], "What time is it in Tokyo?", lambda: False)) == far
