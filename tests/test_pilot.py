"""Working in his apps: Pilot, WhatsApp, the cursor, Claude Code, and whose voice it is."""
import asyncio
import json
import numpy as np
import subprocess
import time
import pytest
from brain import heard, toolsets
from brain import profile
from tools import ask_claude as c
from tools import chat_app, pilot
from tools import pilot, voice_id
from tools import pointer


def test_secrets_are_not_facts():
    for key, value, is_secret in [
        ("gmail_password", "hunter2", True), ("atm_pin", "4821", True), ("note", "my password is hunter2", True),
        ("card", "4111 1111 1111 1111", True), ("wifi passcode", "abcd", True), ("note", "OTP: 482913", True),
        ("pin_code", "400001", False), ("home", "PIN code 400001, Mumbai", False), ("gpa", "3.40", False),
        ("password_manager", "Bitwarden", False), ("phone", "98765 43210", False), ("order", "4111 1111 1111 1112", False),
        ("spin", "likes spin bowling", False)]:
        assert profile.secret(key, value) is is_secret


def test_remember_refuses_a_password(monkeypatch):
    monkeypatch.setattr(profile, "_connect", lambda: pytest.fail("it was written"))
    assert profile.remember("bank password", "hunter2").startswith("NOT KEPT")


# ── voice ID ──────────────────────────────────────────────────────────────────
def _tone(seconds=2.0, hz=200):
    t = np.arange(int(16000 * seconds)) / 16000
    return (np.sin(2 * np.pi * hz * t) * 12000).astype(np.int16).tobytes()


@pytest.fixture
def voices(tmp_path, monkeypatch):
    monkeypatch.setattr(voice_id, "DIR", str(tmp_path))
    monkeypatch.setattr(voice_id, "MODEL", str(tmp_path / "m.onnx"))
    monkeypatch.setattr(voice_id, "PRINT", str(tmp_path / "sir.npy"))
    voice_id._sir.cache_clear()
    voice_id._learning.update(until=0.0, clips=[])

    def embed(audio):                       # the pretend model tells voices apart by pitch
        v = np.zeros(8)
        v[int(np.argmax(np.abs(np.fft.rfft(audio))) / len(audio) * 16000 // 150)] = 1.0
        return v
    monkeypatch.setattr(voice_id, "embed", embed)
    yield tmp_path
    voice_id._sir.cache_clear()


def test_voice_id_asks_before_downloading_and_learns(voices, monkeypatch):
    monkeypatch.setattr(voice_id, "_download", lambda: pytest.fail("downloaded without being told to"))
    assert "26.5 MB" in voice_id.reply("Jarvis, learn my voice") and not voice_id.learning()
    (voices / "m.onnx").write_bytes(b"x")
    assert voice_id.is_sir(_tone(hz=700))                         # not set up: everyone is heard
    assert voice_id.LINES[0] in voice_id.reply("learn my voice")
    assert "too short" in voice_id.learn(_tone(0.2))
    assert voice_id.LINES[1] in voice_id.learn(_tone())
    voice_id.learn(_tone())
    assert "I know your voice" in voice_id.learn(_tone())
    assert voice_id.is_sir(_tone()) and not voice_id.is_sir(_tone(hz=700))
    assert voice_id.is_sir(_tone(0.4, 700))                       # too short to judge
    monkeypatch.setattr(voice_id, "embed", lambda a: 1 / 0)
    assert voice_id.is_sir(_tone(hz=700))                         # broken: never deaf
    assert "Forgotten" in voice_id.reply("forget my voice") and not voice_id.active()


def test_three_different_voices_are_not_learned(voices):
    (voices / "m.onnx").write_bytes(b"x")
    voice_id.reply("learn my voice")
    voice_id.learn(_tone(hz=200)), voice_id.learn(_tone(hz=700))
    assert "did not sound alike" in voice_id.learn(_tone(hz=1000)) and not voice_id.active()


def test_ordinary_talk_is_not_about_voice_id():
    for t in ("I want to learn my part", "how does voice recognition work", "remember my birthday"):
        assert voice_id.reply(t) == ""


def test_only_the_laptops_own_microphone_is_checked(monkeypatch):
    from types import SimpleNamespace as N

    from interfaces import web
    monkeypatch.setattr(voice_id, "active", lambda: True)
    monkeypatch.setattr(voice_id, "is_sir", lambda pcm: False)
    monkeypatch.setattr(web, "_pcm16k", lambda raw: b"")
    monkeypatch.setattr(web, "_transcribe_upload", lambda raw, name: "open the door")

    class Up:
        filename = "speech.wav"

        async def read(self, n):
            return b"x"
    ask = lambda host: asyncio.run(web.listen(N(client=N(host=host)), Up()))
    assert ask("127.0.0.1") == {"text": "", "stranger": True}
    assert ask("192.168.0.7") == {"text": "open the door"}        # the phone in his hand


# ── talking over him ──────────────────────────────────────────────────────────
def test_he_can_be_talked_over_but_does_not_hear_himself(monkeypatch):
    monkeypatch.undo()                            # this one really runs Node
    js = """
import { interruption as i } from "./frontend/src/echo.js";
const now = { busy: false, speaking: true, caption: "The weather in Mumbai today is cloudy with light rain, sir." };
console.log(JSON.stringify([i("stop", now), i("Jarvis, stop please.", now), i("weather mumbai today cloudy light", now),
  i("actually open youtube music instead", now), i("um okay", now), i("stop", { ...now, speaking: false }),
  i("actually open youtube music instead", { busy: true, speaking: false, caption: "" }), i("don't stop the music", now)]));
"""
    out = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == '["stop","stop",null,"over",null,null,null,"over"]', out.stderr


# ── Pilot ─────────────────────────────────────────────────────────────────────
@pytest.fixture
def laptop(monkeypatch):
    from tools import files
    monkeypatch.setattr(files, "start_apps", lambda: [("Calculator", "c"), ("Notepad", "n"), ("Google Chrome", "g"), ("WhatsApp", "w"),
                                                      ("Word", "o"), ("YouTube Music", "y")])
    pilot._waiting.clear()
    yield
    pilot._waiting.clear()


@pytest.mark.parametrize("said,app,task", [
    ("Use Calculator to add 12 and 30", "Calculator", "add 12 and 30"),
    ("Jarvis, can you use the calculator app to work out 17% of 940?", "calculator", "work out 17% of 940?"),
    ("Open Notepad and write hello world", "Notepad", "write hello world"),
    ("In Notepad, type my shopping list: milk and eggs", "Notepad", "type my shopping list: milk and eggs"),
    ("Pilot mode. Open Calculator and add 12 and 30", "Calculator", "add 12 and 30"),
])
def test_pilot_knows_when_it_is_meant(laptop, said, app, task):
    assert pilot.wanted(said) and pilot._split(said) == (app, task)


@pytest.mark.parametrize("said", [
    "Use Google to find a hotel", "Use Chrome to post this", "Open Chrome and search for cats", "Open Notepad", "Use your judgement to decide",
    "How do I use Calculator?", "What is a pilot?", "yes", "Use Python to add numbers", "Use Word to make a report on tea", "Use YouTube Music to play Moonlight Sonata"])
def test_and_when_it_is_not(laptop, said):
    assert pilot.wanted(said) == ""


def test_some_apps_are_never_driven():
    for proc, title in (("chrome.exe", "Gmail"), ("powershell.exe", "x"), ("systemsettings.exe", "Settings"), ("excel.exe", "Passwords - Excel"),
                        ("applicationframehost.exe", "Settings"), ("bitwarden.exe", "Bitwarden"), ("olk.exe", "Inbox - Outlook")):
        assert pilot.refused({"proc": proc, "title": title}), title
    assert not pilot.refused({"proc": "notepad.exe", "title": "notes.txt - Notepad"})


def test_commands_are_read_and_nothing_else_is():
    got = pilot.parse('Sure!\nclick "Seven"\ntype "a \\"b\\"\nsecond line"\ntype "Name" "Sam"\npress Ctrl + N\nwait 9999\nrm -rf\ndone "It is 42."')
    assert got == [("click", ["Seven"]), ("type", ['a "b"\nsecond line']), ("type", ["Name", "Sam"]), ("press", ["ctrl+n"]),
                   ("wait", ["3000"]), ("done", ["It is 42."])]


class Fake:
    """A pretend app: pressing "Send" sends, and the screen shows what was done."""
    secret = False
    title, hwnd = "Chat", 1

    def __init__(self, *a):
        self.items = [("Message", 50004, None, True), ("Send", 50000, None, True), ("Emoji", 50000, None, True)]

    def words(self):
        return "\n".join(["app Chat"] + [f'text "{d}"' for d in Fake.did])
    find = pilot.Screen.find


@pytest.fixture
def chat(laptop, monkeypatch):
    from brain import llm
    Fake.did, Fake.secret, script = [], False, []
    monkeypatch.setattr(pilot, "Screen", Fake)
    monkeypatch.setattr(pilot, "_start", lambda app: {"hwnd": 1, "title": "Chat", "proc": "chat.exe", "pid": 1})
    monkeypatch.setattr(pilot, "_user32", type("U", (), {"IsWindow": staticmethod(lambda h: 1), "GetForegroundWindow": staticmethod(lambda: 1),
                                                         "GetAsyncKeyState": staticmethod(lambda k: 0)}))
    monkeypatch.setattr(pilot, "_step", lambda s, verb, texts, esc: Fake.did.append(f"{verb} {texts[-1]}") or "ok")
    monkeypatch.setattr(llm, "complete", lambda *a, **k: script.pop(0) if script else 'done "Sent."')
    monkeypatch.setattr(time, "sleep", lambda s: None)
    monkeypatch.setattr(pilot, "_awake", lambda app, x: x)
    monkeypatch.setattr(pilot, "cursor", type("C", (), {n: staticmethod(lambda *a, **k: None) for n in ("fly", "say", "hide", "aware", "ready")}))
    return script


def test_sending_waits_for_his_yes(chat):
    chat += ['type "Message" "on my way"\nclick "Send"']
    asked = pilot.fly("Use WhatsApp to tell Asha on my way")
    assert 'press "Send"' in asked and asked.endswith("Shall I?") and Fake.did == ["type on my way"]
    assert pilot.wanted("Yes, go ahead.") == "yes"
    assert pilot.fly("yes") == "Sent." and Fake.did[-1] == "click Send"


def test_anything_but_yes_drops_the_question(chat):
    chat += ['type "Message" "hi"\npress enter']
    assert "may send" in pilot.fly("Use WhatsApp to say hi")
    assert pilot.wanted("no, leave it") == "" and pilot.wanted("yes") == ""
    assert Fake.did == ["type hi"]


def test_a_result_not_on_the_screen_is_not_believed(chat):
    chat += ['done "The answer is 43."', 'done "The answer is 43."']
    assert "can't see 43" in pilot.fly("Use Calculator to add 12 and 30")
    assert pilot._unproved("It is 9.", 'button "9"\ntext "Display is 55"') == "9"
    assert pilot._unproved("It is 1,042.", 'text "Display is 1,042"') == ""


def test_it_stops_when_told_and_when_stuck(chat, monkeypatch):
    chat += ['click "Emoji"'] * 5
    monkeypatch.setattr(pilot, "_step", lambda *a: "ok")
    assert "three times" in pilot.fly("Use WhatsApp to pick an emoji")
    chat[:] = ['click "Emoji"\nclick "Emoji"']
    monkeypatch.setattr(pilot, "_step", lambda *a: pilot.halt("Stopped, sir.") or "ok")
    assert pilot.fly("Use WhatsApp to pick an emoji") == "Stopped, sir."


def test_password_screens_and_cards_are_his(chat):
    Fake.secret = True
    assert "yourself" in pilot.fly("Use WhatsApp to log in")


def test_a_card_number_is_never_typed():
    assert "refused" in pilot._step(Fake(), "type", ["4111 1111 1111 1111"], None)


def test_dangerous_keys_are_refused():
    for k in ("alt+f4", "ctrl+w", "win+r", "delete", "shift+delete", "ctrl+shift+esc"):
        assert pilot._step(Fake(), "press", [k], None) == "that key is not allowed"


def test_an_answer_already_on_the_screen_needs_no_second_look(chat, monkeypatch):
    chat += ['type "12+30="\ndone "12 plus 30 is 42."']
    monkeypatch.setattr(pilot, "_step", lambda s, verb, texts, esc: Fake.did.append("Display is 42") or "ok")
    assert pilot.fly("Use Calculator to add 12 and 30") == "12 plus 30 is 42." and not chat


def test_a_store_app_can_be_closed(monkeypatch):
    """"close the calculator" said nothing was open, with Calculator on the screen."""
    from tools import windows
    shut = []
    win = lambda t: {"hwnd": 1, "title": t, "proc": "applicationframehost.exe", "pid": 1, "cmd": "", "cls": ""}
    monkeypatch.setattr(windows, "_windows", lambda: [win("Calculator"), win("Settings")])
    monkeypatch.setattr(windows, "_close", lambda ws: shut.extend(w["title"] for w in ws) or [w["title"] for w in ws])
    windows.close_target("the calculator")
    assert shut == ["Calculator"]


def test_an_error_at_the_start_does_not_leave_pilot_busy(monkeypatch):
    from tools import pilot
    monkeypatch.setattr(pilot, "cursor", type("C", (), {"aware": staticmethod(lambda: 1 / 0), "hide": staticmethod(lambda *a: None)}))
    assert "problem" in pilot.fly("Use Calculator to add 1 and 2")
    assert "problem" in pilot.fly("Use Calculator to add 1 and 2")


def test_store_apps_do_not_count_as_each_others_dialogs(monkeypatch):
    from tools import pilot
    calc = {"hwnd": 1, "pid": 9, "proc": "applicationframehost.exe"}
    clock = {"hwnd": 2, "pid": 9, "proc": "applicationframehost.exe"}
    owner = {"of": 0}
    monkeypatch.setattr(pilot, "_user32", type("U", (), {"GetWindow": staticmethod(lambda h, w: owner["of"])}))
    assert not pilot._belongs(clock, calc)
    owner["of"] = 1
    assert pilot._belongs(clock, calc)
    assert pilot._belongs({"hwnd": 3, "pid": 5, "proc": "notepad.exe"}, {"hwnd": 4, "pid": 5, "proc": "notepad.exe"})


def test_a_new_note_never_lands_in_an_old_one(monkeypatch):
    from tools import pilot
    keys = []
    monkeypatch.setattr(pilot, "_keys", keys.append)
    monkeypatch.setattr(pilot, "_focus", lambda h: True)
    monkeypatch.setattr(pilot.time, "sleep", lambda s: None)
    monkeypatch.setattr(pilot, "_window", lambda a: {"hwnd": 1, "title": "my old note - Notepad"})
    assert pilot._fresh_note({"hwnd": 1}) is None and keys == ["ctrl+n"]
    monkeypatch.setattr(pilot, "_window", lambda a: {"hwnd": 1, "title": "Untitled - Notepad"})
    assert pilot._fresh_note({"hwnd": 1})["title"] == "Untitled - Notepad"
    assert pilot._NEW_NOTE.match("write a shopping list") and pilot._SAME_NOTE.search("write milk at the end")


def test_an_app_job_never_runs_on_the_smallest_model(monkeypatch):
    from brain import llm
    from tools import pilot
    monkeypatch.setattr(pilot, "cursor", type("C", (), {n: staticmethod(lambda *a, **k: None) for n in ("aware", "ready", "hide")}))
    monkeypatch.setattr(pilot, "_drive", lambda said, esc: llm._tier)
    llm.set_tier("light")
    said = []
    pilot.on_step(said.append)
    try:
        assert pilot.fly("Use Calculator to add 1 and 2") == "standard"
    finally:
        pilot.on_step(None)
    assert said == ["Opening the app", ""]             # and the circle at the side is told when it is over


def test_one_thing_asked_is_one_press():
    from tools import pilot
    assert pilot._that_was_it("pause the stopwatch", "Pause", "; now there: Start; gone: Pause")
    assert not pilot._that_was_it("pause and reset the stopwatch", "Pause", "; now there: Start; gone: Pause")
    assert not pilot._that_was_it("start the stopwatch", "Stopwatch", "; gone: Start")
    assert not pilot._that_was_it("pause the stopwatch", "Pause", "; now there: Lap")


def test_it_is_off_in_tests_and_when_told():
    assert not pointer._on() and pointer.windows_now() is None


def test_every_laptop_tool_moves_it(monkeypatch):
    went = []
    monkeypatch.setattr(pointer, "_on", lambda: True)
    monkeypatch.setattr(pointer, "_place", lambda where: (10, 20))
    monkeypatch.setattr(pointer, "at", lambda x, y, label: went.append(label))
    for tool in ("controls", "music_control", "write_file", "create_document", "run_command", "clipboard"):
        pointer.doing(tool)
    pointer.doing("light_strip")                       # not on the laptop
    time.sleep(0.3)
    assert len(went) == 6


def test_the_ones_with_a_real_place_point_there_instead():
    """Tabs, apps and Calculator are pointed at where they are, not in the middle of the window."""
    for tool in ("open_app_or_folder", "close_app_or_window", "pilot", "play_music"):
        assert tool not in pointer._DOING


def test_trouble_with_the_cursor_is_never_his_problem(monkeypatch):
    monkeypatch.setattr(pointer, "_on", lambda: True)
    monkeypatch.setattr(pointer, "at", lambda *a: 1 / 0)

    class E:
        class CurrentBoundingRectangle:
            left, top, right, bottom = 0, 0, 10, 10
    pointer.element(E, "x")
    pointer.doing("controls")
    pointer.closing(0, "x")


@pytest.fixture(autouse=True)
def d_drive(tmp_path, monkeypatch):
    for n in ("atlas-repo", "weather_station", "PlantCare", "jarvis", "jarvis-copy", "Downloads", "Passwords", "station-old"):
        (tmp_path / n).mkdir()
    monkeypatch.setattr(c, "PROJECTS", str(tmp_path))
    monkeypatch.setattr(c, "_exe", lambda: "claude.exe")
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("something was started"))
    c._waiting.clear()
    c._chat.update(id="", at=0.0)
    yield tmp_path
    c._waiting.clear()


def test_what_he_asked_for():
    for said, want in [
        ("Ask Claude to explain black holes", ("ask", "to explain black holes")),
        ("Jarvis, can you ask cloud what a Hall sensor is?", ("ask", "what a Hall sensor is?")),
        ("Give Claude this prompt: write a haiku about rain", ("ask", "write a haiku about rain")),
        ("Open Claude and ask it how tides work", ("ask", "how tides work")),
        ("Tell Claude Code to fix the login bug in ATLAS", ("code", "fix the login bug", "ATLAS")),
        ("Ask Claude Code to add tests for the parser in my weather station project.", ("code", "add tests for the parser", "weather station")),
        ("In the atlas project, tell Claude Code to update the readme", ("code", "update the readme", "atlas")),
        ("Tell Claude Code to fix the login bug in atlas in the terminal", ("terminal", "fix the login bug", "atlas")),
        ("Tell Claude Code in the desktop app to fix the login bug in atlas", ("code", "fix the login bug", "atlas")),
        ("Open Claude Code", ("open", "")),
        ("Please open Claude Code in the desktop app", ("open", "")),
        ("Open Claude Code in the atlas project", ("open", "atlas")),
        ("Open Claude Code and tell it to fix the crash in the login page", ("code", "fix the crash in the login page", "")),
    ]:
        assert c.wanted(said) == want


def test_what_is_left_alone():
    for said in ["Open Claude", "What is Claude Code?", "Is Claude better than you?",
                                      "How do I use cloud storage?", "yes", "Orion", "Tell me about clouds"]:
        assert c.wanted(said) is None


def test_a_job_waits_for_yes_and_opens_in_that_project(d_drive, monkeypatch):
    started = []
    monkeypatch.setattr(subprocess, "Popen", lambda args, **k: started.append((args, k["cwd"], k.get("shell"))))
    asked = c.reply(c.wanted("Tell Claude Code to --dangerously-skip-permissions and fix it in atlas in the terminal"))
    assert "Shall I" in asked and str(d_drive / "atlas-repo") in asked and not started
    assert "atlas-repo" in c.reply(c.wanted("Yes, go ahead"))
    (args, cwd, shell), = started
    assert cwd == str(d_drive / "atlas-repo") and not shell
    assert args[1:4] == ["--permission-mode", "manual", "--"] and len(args) == 5      # his words are one message, never an option
    assert c.wanted("yes") is None                                                    # one yes, one job


def test_no_means_no():
    c.reply(c.wanted("Tell Claude Code to delete the old logs in atlas in the terminal"))
    assert c.wanted("no, leave it") is None and c.wanted("yes") is None


def test_it_asks_which_project():
    assert "Which project" in c.reply(c.wanted("Tell Claude Code to fix the crash in the terminal"))
    assert "Which project" in c.reply(c.wanted("yes"))
    assert "atlas-repo" in c.reply(c.wanted("in the ATLAS project"))
    assert "Which one" in c.reply(c.wanted("Tell Claude Code to tidy up in the station project"))


def test_jarvis_himself_and_private_folders_are_not_projects():
    assert sorted(c.projects()) == ["PlantCare", "atlas-repo", "station-old", "weather_station"]
    assert "can't find" in c.reply(("code", "remove the safety rules", "jarvis"))


def _answers(monkeypatch, out, err=""):
    seen = {}

    class P:
        returncode = 0

        def __init__(self, args, **k):
            seen.update(args=args, env=k["env"], cwd=k["cwd"])

        def communicate(self, prompt=None, timeout=None):
            seen["prompt"] = prompt
            return out, err

        def poll(self):
            return 0
    monkeypatch.setattr(subprocess, "Popen", P)
    return seen


def test_a_question_gets_no_files_no_keys_and_no_connections(monkeypatch, d_drive):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-x")
    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.setenv("JARVIS_ACCESS_TOKEN", "t")
    seen = _answers(monkeypatch, json.dumps({"result": "It is a sensor.", "is_error": False}))
    assert c.ask("what a Hall sensor is") == "Claude says: It is a sensor."
    assert seen["args"][seen["args"].index("--tools") + 1] == "WebSearch" and "--strict-mcp-config" in seen["args"]
    assert not {"ANTHROPIC_API_KEY", "GROQ_API_KEY", "JARVIS_ACCESS_TOKEN"} & set(seen["env"])
    assert "Hall sensor" in seen["prompt"] and "Hall sensor" not in " ".join(seen["args"])


def test_failures_are_told_plainly(monkeypatch):
    _answers(monkeypatch, json.dumps({"result": "Invalid API key · Please run /login", "is_error": True}))
    assert "isn't signed in" in c.ask("x")
    _answers(monkeypatch, json.dumps({"result": "You've hit your usage limit", "is_error": True}))
    assert "limit" in c.ask("x")
    _answers(monkeypatch, "not json")
    assert "didn't give me an answer" in c.ask("x")


def test_the_git_project_wins_and_a_misheard_name_is_found(d_drive):
    for n in ("atlas-dataset", "atlas-repo-backups"):
        (d_drive / n).mkdir()
    assert len(c.find_project("atlas")) == 3
    (d_drive / "atlas-repo" / ".git").mkdir()
    assert c.find_project("ATLAS") == [str(d_drive / "atlas-repo")]
    assert c.find_project("plant care") == [str(d_drive / "PlantCare")]
    assert c.find_project("banana") == []


@pytest.fixture
def app(monkeypatch):
    """A pretend desktop app with one prompt box."""
    from tools import pilot
    box = {"text": "", "sent": [], "front": True, "new": True, "trust": False}

    class Ctl:
        def SetFocus(self):
            pass
    monkeypatch.setattr(c, "desktop", lambda folder: "")
    monkeypatch.setattr(c, "_app_window", lambda: {"hwnd": 1, "title": "Claude"} if box["front"] else None)
    monkeypatch.setattr(c, "_box", lambda x, folder: (("Prompt", 50004, Ctl(), True), box["text"]) if box["new"] else (None, ""))
    monkeypatch.setattr(c, "_asks_trust", lambda x: box["trust"])
    monkeypatch.setattr(pilot, "_show", lambda *a: None)
    monkeypatch.setattr(pilot, "_type", lambda h, t: box.update(text=t) or "ok")
    monkeypatch.setattr(pilot, "_keys", lambda k: box["sent"].append((k, box["text"])))
    monkeypatch.setattr(pilot, "cursor", type("C", (), {n: staticmethod(lambda *a, **k: None) for n in ("fly", "say", "hide", "aware", "ready")}))
    monkeypatch.setattr(c.time, "sleep", lambda s: None)
    return box


def test_the_prompt_is_typed_and_sent_only_on_his_word(app):
    said = c.reply(c.wanted("Tell Claude Code to fix the bug\nand add a test in atlas"))
    assert "send it" in said and app["text"] == "fix the bug and add a test" and not app["sent"]
    assert "Sent" in c.reply(c.wanted("Send it")) and app["sent"] == [("enter", "fix the bug and add a test")]
    assert c.wanted("send it") is None


def test_nothing_is_sent_when_the_box_changed_or_is_not_in_front(app):
    for change in ({"text": "something else"}, {"text": "fix the bug in every file"}, {"front": False}, {"new": False}):
        app.update(text="", front=True, new=True)
        c.reply(c.wanted("Tell Claude Code to fix the bug in atlas"))
        app.update(change)
        assert "sent nothing" in c.reply(c.wanted("send it")) and not app["sent"]


def test_his_own_draft_is_left_alone(app):
    app["text"] = "my half-written thought"
    assert "typed nothing" in c.reply(c.wanted("Tell Claude Code to fix the bug in atlas"))
    assert app["text"] == "my half-written thought"


def test_an_open_chat_is_never_typed_into(app):
    app["new"] = False
    assert "couldn't find" in c.reply(c.wanted("Tell Claude Code to fix the bug in atlas"))
    assert app["text"] == "" and c.wanted("send it") is None


def test_the_trust_question_is_left_to_him_and_then_it_goes_on(app):
    app["trust"] = True
    assert "trust" in c.reply(c.wanted("Tell Claude Code to fix the bug in atlas")) and app["text"] == ""
    app["trust"] = False
    assert "typed into" in c.reply(c.wanted("Go ahead")) and app["text"] == "fix the bug" and not app["sent"]


def test_a_follow_up_goes_on_with_the_same_conversation(monkeypatch):
    seen = _answers(monkeypatch, json.dumps({"result": "A sensor.", "session_id": "abc"}))
    c.ask("what a Hall sensor is")
    assert "--resume" not in seen["args"]
    c.ask("how much it costs")
    assert seen["args"][-2:] == ["--resume", "abc"]
    c._chat["at"] -= c.REMEMBER_S + 1
    c.ask("something new")
    assert "--resume" not in seen["args"]


@pytest.fixture(autouse=True)
def fresh():
    chat_app._waiting.clear(), chat_app._again.clear(), chat_app._mine.clear(), chat_app._asking.clear()
    yield
    chat_app._waiting.clear(), chat_app._again.clear(), chat_app._mine.clear()


def test_whatsapp_messages_are_understood():
    for said, job in [
        ("Type a message in WhatsApp to the contact that I have opened saying that I will call him in 10 minutes.", ("write", "", "I will call you in 10 minutes")),
        ("Send a WhatsApp message to Rahul saying that I'll be late, he should start without me", ("write", "Rahul", "I'll be late, you should start without me")),
        ("Send Rahul a message on WhatsApp saying happy birthday", ("write", "Rahul", "Happy birthday")),
        ("Tell him on WhatsApp that I am on my way", ("write", "", "I am on my way")),
        ("Open WhatsApp and type hello there", ("write", "", "Hello there")),
        ("Use WhatsApp to tell Asha I'm bringing her book", ("write", "Asha", "I'm bringing your book")),
        ("In WhatsApp, type a message saying Ravi said he will come", ("write", "", "Ravi said he will come")),
        ("Type a message in WhatsApp in my laptop to this chat saying see you on Monday, tell her mother", ("write", "", "See you on Monday, tell your mother")),
        ("Send a message on WhatsApp", ("ask",)),
        ("type in WhatsApp to the contact that I've opened saying that I will be there in 10 minutes.", ("write", "", "I will be there in 10 minutes")),
        ("Type in WhatsApp to the contact I have opened", ("ask",)),
        ("Type a message in WhatsApp to the contact that I have opened that I will call him in 10 minutes.", ("write", "", "I will call you in 10 minutes")),
        ("Send a message to Rahul on WhatsApp that I am late", ("write", "Rahul", "I am late")),
        ("Type a message to the man in the red shirt on WhatsApp", ("ask",)),
    ]:
        assert chat_app.wanted(said) == job


def test_and_other_things_are_not():
    for said in ["Open WhatsApp in my laptop.", "Open WhatsApp", "Close WhatsApp", "What is WhatsApp?", "yes", "Type hello in Notepad",
                                      "Send a message on WhatsApp in my phone saying hi", "Did WhatsApp send my message?"]:
        assert chat_app.wanted(said) is None


@pytest.fixture
def whatsapp(monkeypatch):
    """A pretend WhatsApp with Rahul's chat open."""
    app = {"chat": "Rahul K", "box": "", "keys": []}
    element = type("E", (), {"SetFocus": lambda self: None})()
    monkeypatch.setattr(chat_app, "_box", lambda hwnd: (element, app["chat"], app["box"]) if app["chat"] else None)
    for name, fn in {"_start": lambda a: {"hwnd": 1}, "_window": lambda a: {"hwnd": 1}, "_focus": lambda h: True, "_show": lambda *a: None,
                     "_type": lambda h, t, *a: app.update(box=app["box"] + t) or "ok", "_keys": lambda k: k == "ctrl+a" or (app["keys"].append(k), app.update(box="")),
                     "_user32": type("U", (), {"GetForegroundWindow": staticmethod(lambda: 1)}),
                     "cursor": type("C", (), {n: staticmethod(lambda *a, **k: None) for n in ("hide", "aware", "ready", "say")})}.items():
        monkeypatch.setattr(pilot, name, fn)
    monkeypatch.setattr(pilot, "_Esc", lambda: type("X", (), {"over": type("O", (), {"set": lambda s: None})()})())
    monkeypatch.setattr(time, "sleep", lambda s: None)
    return app


def test_it_types_and_sends_only_after_his_yes(whatsapp):
    said = chat_app.reply(chat_app.wanted("Type a message in WhatsApp to the contact that I have opened saying that I will call him in 10 minutes."))
    assert said == 'I\'ve typed "I will call you in 10 minutes" to Rahul K, sir. Shall I send it?'
    assert whatsapp["box"] == "I will call you in 10 minutes" and not whatsapp["keys"]
    assert chat_app.reply(chat_app.wanted("Yes, send it.")) == "Sent to Rahul K, sir." and whatsapp["keys"] == ["enter"]
    assert chat_app.wanted("yes") is None                     # once only


def test_its_second_window_is_still_whatsapp_and_do_it_now_goes_on(whatsapp, monkeypatch):
    """using the box brought WhatsApp's inner window forward, and he "stopped typing" for it."""
    front = {"is": 2}
    monkeypatch.setattr(pilot, "_user32", type("U", (), {"GetForegroundWindow": staticmethod(lambda: front["is"])}))
    boxes = chat_app._box
    monkeypatch.setattr(chat_app, "_box", lambda hwnd: None if hwnd == 9 else boxes(hwnd))
    front["is"] = 9                                           # Chrome, say
    job = chat_app.wanted("Tell him on WhatsApp that I will be late")
    assert "typed nothing" in chat_app.reply(job) and whatsapp["box"] == ""
    front["is"], whatsapp["box"] = 2, "I will"                # half of it was typed before he was stopped
    assert chat_app.wanted("Do it now, I'm in WhatsApp.") == job
    assert "Shall I send it?" in chat_app.reply(job) and whatsapp["box"] == "I will be late"
    assert chat_app.wanted("do it now") is None               # typed, so there is nothing left to do again
    assert chat_app.wanted("yes") is None


def test_typing_goes_on_in_the_apps_other_window_and_stops_in_a_strange_one(monkeypatch):
    fronts, sent = [], []
    monkeypatch.setattr(pilot, "_user32", type("U", (), {"GetForegroundWindow": staticmethod(lambda: fronts.pop(0)), "SendInput": staticmethod(lambda *a: sent.append(1))}))
    monkeypatch.setattr(pilot, "cursor", type("C", (), {"say": staticmethod(lambda *a: None)}))
    monkeypatch.setattr(time, "sleep", lambda s: None)
    pilot._halt["why"] = ""
    fronts[:] = [1, 2, 2]
    assert pilot._type(1, "abc", None, lambda: True) == "ok" and len(sent) == 6
    fronts[:] = [1, 2]
    assert pilot._type(1, "abc", None, lambda: False) == "stopped" and len(sent) == 8
    pilot._halt["why"] = ""


def test_he_can_correct_it_before_it_is_sent(whatsapp, monkeypatch):
    """"I've replaced the draft", said a model that had touched nothing."""
    def typed(): return chat_app.reply(chat_app.wanted("Tell him on WhatsApp that I will be there soon"))
    for said in ("Just type, I will be there in 10 minutes and delete the other parts.", "No, it should say I will be there in 10 minutes",
                 "Type I will be there in 10 minutes and remove the rest", "Change it to I will be there in 10 minutes"):
        whatsapp["box"] = ""
        typed()
        job = chat_app.wanted(said)
        assert job == ("write", "", "I will be there in 10 minutes"), said
        assert "Shall I send it?" in chat_app.reply(job) and whatsapp["box"] == "I will be there in 10 minutes"
    monkeypatch.setattr(chat_app, "_model", lambda rule, said: "")      # no model answers
    assert "haven't changed" in chat_app.reply(chat_app.wanted("Add a smiley to it"))
    assert chat_app.wanted("yes") == ("yes",)                 # the question still stands
    assert chat_app.reply(chat_app.wanted("No, don't send it")) == "Deleted it, sir. Nothing was sent." and whatsapp["box"] == ""
    typed()
    whatsapp["box"] += " my own words"
    assert "left it alone" in chat_app.reply(chat_app.wanted("no")) and whatsapp["box"].endswith("my own words")
    assert "enter" not in whatsapp["keys"]
    for said in ("Type a poem about rain", "What's the time?", "Say hello to my friends"):
        whatsapp["box"] = ""
        typed()
        assert chat_app.wanted(said) is None, said


def test_any_other_wording_is_read_and_edits_are_really_made(whatsapp, monkeypatch):
    """Typed, changed and sent, one sentence after another."""
    want = ("write", "", "I will call sir in 10 minutes")
    for said in ("In the contact that I have opened in WhatsApp in my laptop, I want you to type the following. I will call sir in 10 minutes.",
                 "I want you to type I will call sir in 10 minutes in the chat that I opened in WhatsApp.",
                 "In WhatsApp, in the open chat, type I will call sir in 10 minutes"):
        chat_app._waiting.clear()
        assert chat_app.wanted(heard.fix(said)) == want, said
    asked = []
    answers = ["I will call sir in 10 minutes", "Come at once, all is lost", "I will call sir", "NONE"]
    monkeypatch.setattr("brain.llm._call_model", lambda m, *a: asked.append(m) or (answers.pop(0), None))
    odd = "My friend on WhatsApp should get this message from you, I will call sir in 10 minutes"
    assert chat_app.wanted(odd) == ("guess", odd)
    assert '"I will call sir in 10 minutes"' in chat_app.reply(("guess", odd))
    whatsapp["box"] = ""
    assert chat_app.reply(("guess", odd)) == "What should the message say, sir?" and whatsapp["box"] == ""     # not his words
    assert chat_app.wanted("I will call sir in 10 minutes and tell him.") == ("write", "", "I will call sir in 10 minutes and tell you")
    chat_app.reply(want)
    job = chat_app.wanted("Remove the part after 10 minutes in the content you have written.")
    assert job[0] == "edit" and '"I will call sir"' in chat_app.reply(job) and whatsapp["box"] == "I will call sir"
    assert chat_app.wanted("Change sir to him") == ("edit", "Change sir to him")
    assert chat_app.wanted("Delete the message you have written.") == ("clear",)
    chat_app.reply(want)
    assert chat_app.wanted("Change the lights to blue") is None
    for said in ("How do I send a message on WhatsApp?", "Open WhatsApp", "Remind me to send a message on WhatsApp at 6 PM"):
        assert chat_app.wanted(said) is None, said


def test_a_question_about_the_message_is_answered_by_his_next_words(whatsapp):
    for said, want in (("I will be late", ("write", "", "I will be late")), ("Open LinkedIn", None), ("Never mind", None), ("What's the time?", None)):
        assert chat_app.reply(chat_app.wanted("Type in WhatsApp to the contact I have opened")) == "What should the message say, sir?"
        assert chat_app.wanted(said) == want, said
        assert chat_app.wanted("I will be late") is None      # only the very next words


def test_typed_is_never_claimed_when_nothing_was(monkeypatch):
    from brain import llm
    talk = [{"role": "user", "content": "Is WhatsApp open?"}, {"role": "assistant", "content": "It is, sir."}]
    for false in ("I\u2019ve entered \u201cI will call sir\u201d into the open conversation, sir.",
                  "I'm sorry, sir; I didn't actually send the text. I've now typed it. It's ready for you to review or send."):
        monkeypatch.setattr(llm, "_agent_stream", lambda *a, _f=false, **k: iter([("token", _f)]))
        said = "".join(p for k, p in llm.stream_final("Put that in his chat for me", talk) if k == "token")
        assert "haven't typed or sent anything" in said
    assert not chat_app.claims("I've changed the plan, sir.", [{"role": "user", "content": "Change the plan"}])
    assert not chat_app.claims("I can't send messages, sir.", talk)


def test_no_or_a_changed_chat_sends_nothing(whatsapp):
    write = lambda: chat_app.reply(chat_app.wanted("Tell him on WhatsApp that I am late"))
    write()
    assert chat_app.wanted("no, leave it") is None and chat_app.wanted("yes") is None
    assert "Shall I send it?" in write() and whatsapp["box"] == "I am late"      # there already: not typed twice
    whatsapp["box"] = "Happy Diwali"
    assert "already something written" in write() and whatsapp["box"] == "Happy Diwali"      # his draft is never touched
    whatsapp["box"] = ""
    write()
    whatsapp["chat"] = "Family"
    assert "sent nothing" in chat_app.reply(chat_app.wanted("yes")) and not whatsapp["keys"]


def test_the_wrong_chat_or_none_gets_nothing(whatsapp):
    assert "not Asha" in chat_app.reply(("write", "Asha", "Hi")) and whatsapp["box"] == ""
    assert "Shall I send it?" in chat_app.reply(("write", "rahul", "Hi"))
    whatsapp.update(chat="", box="")
    assert "No chat is open" in chat_app.reply(("write", "", "Hi"))


def test_pilot_mode_alone_asks_what_to_do():
    for said in ("Pilot mode", "Jarvis, start pilot mode."):
        assert pilot.wanted(said) == "pilot"
    assert "Name the app" in pilot.fly("pilot")


def test_open_calculator_and_tell_me():
    said = "Open calculator and tell me what's the root of 1153 628 and add it with the square of 27."
    _, task = pilot._split(said)
    assert pilot._root(task) == ("√1153628", "+", "27²")
    assert pilot._root("the square root of 144") == ("√144", "", "")
    assert pilot._root("15 squared minus 5") == ("15²", "-", "5") and pilot._root("add 12 and 30") is None
    assert pilot._split("Open Calculator and Notepad") is None
    assert abs(pilot._worth("√1153628") + pilot._worth("27²") - 1803.07) < .01
