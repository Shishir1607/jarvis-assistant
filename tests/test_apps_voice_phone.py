"""What was taken from Open Ultron: Pilot, voice ID, and keeping no secrets as facts."""
import asyncio
import subprocess
import time

import numpy as np
import pytest

from brain import profile
from tools import pilot, voice_id


# ── facts ─────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("key,value,is_secret", [
    ("gmail_password", "hunter2", True), ("atm_pin", "4821", True), ("note", "my password is hunter2", True),
    ("card", "4111 1111 1111 1111", True), ("wifi passcode", "abcd", True), ("note", "OTP: 482913", True),
    ("pin_code", "400001", False), ("home", "PIN code 400001, Mumbai", False), ("gpa", "3.40", False),
    ("password_manager", "Bitwarden", False), ("phone", "98765 43210", False), ("order", "4111 1111 1111 1112", False),
    ("spin", "likes long walks", False)])
def test_secrets_are_not_facts(key, value, is_secret):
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
def test_he_can_be_talked_over_but_does_not_hear_himself():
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
