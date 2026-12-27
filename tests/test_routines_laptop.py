from pathlib import Path

import pytest

from tools import routines as r

YT = "Whenever I say film time, I want you to open YouTube in my laptop if it is connected. Set the volume to 35 and make the LED follow the screen."


@pytest.fixture
def did(monkeypatch):
    done = []
    monkeypatch.setattr(r, "_do", lambda s: done.append(s) or f"Did {s}, sir.")
    return done


@pytest.mark.parametrize("said,name,steps", [
    ("When I say party time volume 25 open YouTube music and turn on the WLED and follow the audio.", "party time",
     ["volume 25", "open YouTube music", "turn on the WLED", "follow the audio"]),
    ("Whenever I say cinema time set the volume to 35, open YouTube and change the LED to follow my screen.", "cinema time",
     ["set the volume to 35", "open YouTube", "change the LED to follow my screen"]),
    (YT, "film time", ["open YouTube", "Set the volume to 35", "make the LED follow the screen"]),
    ("When I say party time, volume 25 and open YouTube music.", "party time", ["volume 25", "open YouTube music"]),
])
def test_his_own_routines_are_saved_and_run(did, said, name, steps):
    want = r.wanted(said)
    assert want[0] == "make" and want[2] == steps
    assert "Saved" in r.reply(want) and did == []              # making one does nothing yet
    got = r.wanted(name.capitalize() + ".")
    assert got == ("run", name, steps)
    r.reply(got)
    assert did == steps


def test_do_this_when_i_say_takes_what_he_just_described():
    before = [{"role": "user", "content": "When I say party time volume 25 open YouTube music and turn on the WLED and follow the audio."},
              {"role": "assistant", "content": "Sure thing."}]
    assert r.wanted("I want you to do this when I say party time.", before) == (
        "make", "party time", ["volume 25", "open YouTube music", "turn on the WLED", "follow the audio"])
    assert "Tell me the steps" in r.reply(r.wanted("I want you to do this when I say party time.", []))


def test_a_routine_inside_a_longer_request(did):
    r.reply(("make", "party time", ["volume 25", "open YouTube music"]))
    assert r.wanted("Close YouTube music and then party time.")[2] == ["Close YouTube music", "volume 25", "open YouTube music"]
    assert r.wanted("Open YouTube music in the laptop and set party time.")[2] == ["Open YouTube music", "volume 25"]
    assert r.wanted("stop party time")[0] == "stop"
    assert r.wanted("start party time")[0] == "run"
    for other in ("what party time is it", "Is party time a good name?", "play music", "Set the volume to 25"):
        assert r.wanted(other) is None, other


def test_what_it_cannot_do_is_said_and_not_saved():
    want = r.wanted("When I say pizza time, open YouTube and order a pizza")
    assert want[0] == "bad" and "order a pizza" in r.reply(want) and r.load() == {}
    assert r.wanted("When I say hello people ignore me") is None
    assert r.wanted("When I say something, nobody listens") is None
    assert r.wanted("When I say bye, open YouTube and shut down the laptop")[0] == "bad"
    assert r.wanted("When I say volume 25, open YouTube")[0] == "taken"


def test_the_answer_is_what_each_step_reported(monkeypatch):
    monkeypatch.setattr(r, "_do", lambda s: "I couldn't do that, sir: no strip." if "LED" in s else "Done, sir.")
    assert "no strip" in r.reply(("run", "x", ["open YouTube", "make the LED follow the screen"]))


def test_list_and_forget():
    assert "no routines" in r.reply(r.wanted("What are my routines?"))
    r.reply(("make", "Movie time", ["volume 25"]))
    assert "movie time" in r.reply(r.wanted("list the laptop routines"))
    assert "gone" in r.reply(r.wanted("Forget the movie time routine")) and r.load() == {}


def test_a_page_never_closed_is_never_called_closed():
    src = (Path(r.__file__).parent.parent / "brain" / "llm.py").read_text(encoding="utf-8")
    assert "closing_checked() if re.search" in src and "None if _guest else routines.wanted" in src


def test_a_models_false_claim_is_held(providers, monkeypatch):
    from brain import llm
    best, _ = providers
    best.reset("I've closed YouTube Music and started it fresh: volume at 40.")
    said = llm.run_agent("Close the thing I was reading and tidy the volume for the evening", [])
    assert "haven't managed" in said and "started it fresh" not in said
