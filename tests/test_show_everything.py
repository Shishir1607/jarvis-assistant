"""The show's own lines may use the laptop; a guest's may not."""
import pytest

from brain import demo, llm
from tools import controls, pilot, webpage


@pytest.fixture
def show(monkeypatch):
    did = []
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
