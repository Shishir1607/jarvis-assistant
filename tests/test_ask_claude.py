"""Passing questions to Claude and jobs to Claude Code. No real Claude is called."""
import json
import subprocess

import pytest

from tools import ask_claude as c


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


@pytest.mark.parametrize("said,want", [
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
])
def test_what_he_asked_for(said, want):
    assert c.wanted(said) == want


@pytest.mark.parametrize("said", ["Open Claude", "What is Claude Code?", "Is Claude better than you?",
                                  "How do I use cloud storage?", "yes", "ATLAS", "Tell me about clouds"])
def test_what_is_left_alone(said):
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
