"""The film JARVIS's manner is in the prompt, and the live test's own rules work."""
import importlib.util
import pathlib

import config
from brain import toolsets

_p = pathlib.Path(__file__).parent.parent / "scripts" / "personality_test.py"
_spec = importlib.util.spec_from_file_location("personality_test", _p)
live = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(live)


def test_the_character_is_the_film_jarvis_in_every_interface():
    for i in ("text", "voice"):
        p = config.get_system_prompt(i)
        for trait in ("Unflappable", "Dry understatement", "Courteous candour", "Quietly devoted",
                      "never quote or imitate lines", "wit goes away completely"):
            assert trait in " ".join(p.split()), (i, trait)


def test_the_judge_catches_bad_replies():
    j = lambda r: live.judge(r, [])
    assert j("Quite right, sir. Two reminders remain.") == []
    assert "no filler or bot talk" in j("Great question! Here it is.")
    assert "no filler or bot talk" in j("As an AI, I cannot say.")
    assert "no film role-play" in j("The arc reactor is stable, Mr Stark.")
    assert "'sir' not overused" in j("Yes sir, sir, at once, sir.")
    assert "not empty" in j("")


def test_a_slide_site_is_chosen_in_code():
    f = toolsets.forced_tools
    assert f("Open an AI tool in Chrome to make a presentation", []) == [("open_slide_maker", {"site": ""})]
    assert f("open Canva for my slides", [])[0][1]["site"].lower() == "canva"
    assert f("open my presentation", []) == []


def _drafts(*d, best=None):
    import json
    return json.dumps({"drafts": list(d), "best": best if best is not None else list(range(len(d)))})


GOOD = "At a wedding the buffet is twelve metres from the door. It takes an hour, because of the uncles."
GOOD2 = "The delivery rider says he has arrived. I have checked the door, the balcony and the roof."


def test_worn_out_repeated_and_unkind_jokes_are_thrown_away():
    from brain import comedy
    assert comedy.pick(_drafts("Why do programmers prefer dark mode? Because light attracts bugs.", GOOD), []) == GOOD
    assert comedy.pick(_drafts(GOOD, GOOD2), [GOOD]) == GOOD2
    assert comedy.pick(_drafts(GOOD, GOOD2, best=[1, 0]), []) == GOOD2
    assert comedy.pick("not json", []) == ""


def test_a_joke_is_ready_at_once_and_never_told_twice(monkeypatch, tmp_path):
    import json
    from brain import comedy, llm
    monkeypatch.setattr(comedy, "STORE", str(tmp_path / "j.json"))
    monkeypatch.setattr(comedy, "refill_later", lambda: None)
    monkeypatch.setattr(comedy, "_ask", lambda user: _drafts(GOOD, GOOD2))
    comedy.refill()
    told = ["".join(t for k, t in llm.stream_final("Tell me a joke.", []) if k == "token") for _ in range(2)]
    assert sorted(told) == sorted([GOOD, GOOD2])
    comedy.refill()                                   # the same drafts come back: none is reused
    assert json.loads((tmp_path / "j.json").read_text(encoding="utf-8"))["ready"] == []


def test_what_counts_as_asking_for_a_joke():
    from brain import comedy
    for yes in ("Tell me a joke.", "So tell me a joke", "tell me something funny", "make me laugh",
                "Tell me a non-electronics joke."):
        assert comedy.asked(yes), yes
    for no in ("That was a joke.", "don't make any jokes", "Why is that joke funny?", "Open Chrome"):
        assert not comedy.asked(no), no
