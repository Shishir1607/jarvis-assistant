# Consolidated tool selection, forced tools, fastpath, open/close & news routing tests.


# ── from test_toolsets.py ──────────────────────────────────────────────────────────

# tests/test_toolsets.py
# Per-request tool selection. Sending all 44 schemas cost ~4,600 tokens a
# request against an 8,000 tokens-per-minute free tier, so every tool-using turn
# 429'd. Selection must cut that without ever hiding a tool a request needs.
import json

import pytest

from brain.llm import OPENAI_TOOLS
from brain.tools_schema import TOOL_SCHEMAS
from brain.toolsets import CORE, TOOLSETS, schemas_for, select


def test_every_tool_is_reachable():
    """A tool in no toolset would be silently unusable forever."""
    defined = {t["name"] for t in TOOL_SCHEMAS}
    routed = set(CORE) | {t for ts in TOOLSETS.values() for t in ts["tools"]}
    assert defined - routed == set(), "unreachable tools"
    assert routed - defined == set(), "toolsets name tools that do not exist"


def _h(text):
    return [{"role": "assistant", "content": text}]


@pytest.mark.parametrize("request_text,history,needed", [
    ("What supply voltage did I use in my project?", [], "search_brain"),
    ("Fix the typo on line 40 of tools/vault.py", [], "edit_file"),
    ("Delete workspace/old_notes.md", [], "delete_file"),
    ("undo that", _h("Moved notes.md to the trash, sir."), "undo_file_change"),
    ("Run the tests", [], "run_command"),
    ("Commit these changes", [], "run_command"),
    ("Email Dr. Smith about the library fine", [], "draft_email"),
    ("Any new emails from college?", [], "check_inbox"),
    ("Summarise what's in D:\\YouTube", [], "summarize_folder"),
    ("What did you do today?", [], "activity_log"),
    ("Remind me to drink water at 9pm", [], "set_reminder"),
    ("Open chrome", [], "open_app_or_folder"),
    ("send it", _h("Drafted and saved as '2026-10-15-application', sir."), "draft_email"),
    ("What's the latest semiconductor news?", [], "web_search"),
    ("Forget my old address", [], "forget_about_me"),
])
def test_requests_get_the_tool_they_need(request_text, history, needed):
    assert needed in select(request_text, history)


def test_small_talk_brings_only_the_core_tools():
    assert select("tell me a joke", []) == list(CORE)


def test_selection_is_much_smaller_than_sending_everything():
    full = len(json.dumps(OPENAI_TOOLS))
    sample = ["Good evening", "How is the project going?", "Fix the typo in tools/vault.py",
              "Run the tests", "Email my professor"]
    avg = sum(len(json.dumps(schemas_for(select(q, []), OPENAI_TOOLS))) for q in sample) / len(sample)
    assert avg < full * 0.4, f"selection averages {avg/full:.0%} of the full schema list"


# ── from test_fastpath.py ──────────────────────────────────────────────────────────

from brain import fastpath


def test_time_and_date_need_no_model():
    for ask in ("what time is it", "Jarvis, what's the time?", "hey jarvis what time is it now",
                "What's that time Jarvis?", "What is the time?", "whats the time", "tell me the time",
                "Time?", "what's the current time", "do you know the time", "what time is it right now"):
        reply, tool = fastpath.handle(ask)
        assert reply.startswith("It is ") and tool is None, ask
    for ask in ("what's the date today", "what is today's date", "what day is it", "date today?",
                "what's the day today"):
        assert fastpath.handle(ask)[0].startswith("Today is "), ask


def test_other_time_questions_still_go_to_the_model():
    for ask in ("what time is my exam tomorrow", "what time is it in London",
                "what's the time complexity of quicksort", "time management tips",
                "what date is the next exam", "what time should I wake up"):
        assert fastpath.handle(ask) is None, ask


def test_open_is_launched_locally(monkeypatch):
    opened = []
    monkeypatch.setattr("tools.files.open_target", lambda t: opened.append(t) or f"Launching {t}.")
    reply, tool = fastpath.handle("open chrome")
    assert opened == ["chrome"] and tool == "open_app_or_folder"
    assert reply == "Launching chrome, sir."
    fastpath.handle("Jarvis, please launch the arduino ide app")
    assert opened[-1] == "arduino ide"


def test_missing_app_is_reported_honestly(monkeypatch):
    monkeypatch.setattr("tools.files.open_target",
                        lambda t: "NOT FOUND: There's no app called 'audinoid' on the laptop, "
                                  "so nothing was opened.")
    reply = fastpath.handle("open audinoid")[0]
    assert reply == "There's no app called 'audinoid' on the laptop, so nothing was opened, sir."
    monkeypatch.setattr("tools.files.open_target",
                        lambda t: "NOT FOUND: no app or folder called 'acmeflow' exists on the "
                                  "laptop. ... a web search for it was opened in Chrome.")
    assert fastpath.handle("open acmeflow")[0].startswith("Acmeflow isn't an app on the laptop")


def test_bare_open_asks_instead_of_guessing(monkeypatch):
    """The recogniser cut "open Chrome" to "open" and the model opened Downloads."""
    monkeypatch.setattr("tools.files.open_target", lambda t: 1 / 0)   # must not be called
    for ask in ("open", "Open.", "jarvis open", "open the", "launch", "open up please"):
        reply, tool = fastpath.handle(ask)
        assert reply.startswith("Open what, sir?") and tool is None, ask


def test_real_work_goes_to_the_model(monkeypatch):
    monkeypatch.setattr("tools.files.open_target", lambda t: 1 / 0)   # must not be called
    for ask in ("open config.py and fix the bug", "open the file notes.txt", "start a timer",
                "open a new email draft to the professor", "what time is my exam tomorrow",
                "start the quiz", "time complexity of quicksort", "open config.py"):
        assert fastpath.handle(ask) is None, ask


# ── from test_open_close.py ──────────────────────────────────────────────────────────

from brain import fastpath
from tools import files, windows


def test_names_match_whole_words_longest_first():
    assert files._named(files.KNOWN_APPS, "gmail") == ("gmail", "https://mail.google.com")
    assert files._named(files.KNOWN_APPS, "google news")[0] == "google news"
    assert files._named(files.KNOWN_APPS, "whatsapp web")[0] == "whatsapp web"
    assert files._named(files.KNOWN_APPS, "mail")[0] == "mail"
    assert files._named(files.KNOWN_APPS, "google")[1] == "https://www.google.com"


def test_site_in_chrome_opens_the_site(monkeypatch):
    opened = []
    monkeypatch.setattr(files, "_open", lambda thing: opened.append(thing))
    assert files.open_target("gmail in chrome") == "Opening gmail."
    assert opened == ["https://mail.google.com"]


def test_close_is_done_by_the_tool_and_reported_honestly(monkeypatch):
    asked = []
    monkeypatch.setattr(windows, "close_target",
                        lambda t: asked.append(t) or "NOT FOUND: no open folder called 'jarvis'. "
                                                     "Nothing was closed.")
    reply, tool = fastpath.handle("Close Jarvis folder")
    assert asked == ["Jarvis folder"] and tool == "close_app_or_window"
    assert reply == "No open folder called 'jarvis'. Nothing was closed, sir."
    fastpath.handle("close the zz test alpha folder")
    assert asked[-1] == "zz test alpha folder"


def test_close_never_touches_jarvis_itself(monkeypatch):
    monkeypatch.setattr(windows, "_windows", lambda: [])
    assert windows.close_target("jarvis").startswith("NOT CLOSED")


def test_closing_work_items_is_not_a_window(monkeypatch):
    monkeypatch.setattr(windows, "close_target", lambda t: 1 / 0)   # must not be called
    for ask in ("close the reminder", "close task 3", "close the deal", "close this email draft"):
        assert fastpath.handle(ask) is None, ask


# ── from test_news_sections.py ──────────────────────────────────────────────────────────

# "national and international news" came back as one blended list.
from brain import llm, toolsets


def test_both_feeds_get_their_own_labelled_section():
    calls = toolsets.forced_tools("Tell me the national and the international news")
    labels = [llm._NEWS_SECTIONS.get(args["query"]) for _, args in calls]
    assert labels == ["National", "International"]
    assert "'National:'" in llm.NEWS_SECTION_HINT.format("National")


# ── from test_chatty_news.py ──────────────────────────────────────────────────────────

# Chatty news questions: the leftover words became the search query and found nothing.
import sqlite3

import pytest

from brain.toolsets import forced_tools, _news_topic

CHATTY = [
    ("So what's the news today? I read there is something new about Acme and I heard a lot of news. What's happening?", "Acme"),
    ("What's the news today Jarvis? I heard a lot of news about Acme CEO and", "Acme CEO"),
    ("What's the news today Jarvis? I read that a lot is going on with Acme CEO and a lot of things happening in both India and USA.", "Acme CEO"),
]


@pytest.mark.parametrize("text,topic", CHATTY)
def test_chatty_question_searches_the_subject(text, topic):
    assert _news_topic(text) == topic
    assert forced_tools(text) == [("news_search", {"query": f"{topic} news", "days": 2})]


def test_plain_news_asks_unchanged():
    assert forced_tools("What's the news?") == [
        ("news_search", {"query": "India top news today", "days": 2})]
    assert forced_tools("tech news")[0][1]["query"] == "technology news today"


# ── from test_greet_quiz.py ──────────────────────────────────────────────────────────

import pytest

from brain.toolsets import forced_tools, turn_hint, QUIZ_HINT


@pytest.mark.parametrize("text", ["what's my plan today?", "what is on today", "today's plan"])
def test_plan_question_reads_the_reminders(text):
    assert forced_tools(text) == [("check_reminders", {})]


@pytest.mark.parametrize("text", ["good morning jarvis", "Hey Jarvis", "hi", "Good evening, sir!"])
def test_a_greeting_runs_no_tool(text):
    assert forced_tools(text) == []


@pytest.mark.parametrize("text", ["hi jarvis, open chrome", "hello world program in C",
                                  "good morning message for my mom", "plan a trip to Goa"])
def test_other_requests_do_not(text):
    assert forced_tools(text) == []


def test_quiz_gets_the_answer_key_hint():
    assert turn_hint("give me 3 exam level MCQs on op-amps") == QUIZ_HINT
    assert turn_hint("quiz me on BJTs") == QUIZ_HINT


def test_attempt_first_or_unrelated_gets_no_hint():
    assert "remember" not in turn_hint("give me 3 MCQs on op-amps, let me attempt first", roll=0.9)
    assert turn_hint("give me 3 MCQs on op-amps, let me attempt first", roll=0.9) != QUIZ_HINT
    assert "No joke added" in turn_hint("what time is it", roll=0.9)


def test_spoken_interruptions_are_not_news_topics():
    # "Jarvis, stop. What's the news today?" searched for "stop" (UK stories).
    from brain import toolsets
    for q in ["Jarvis, stop. What's the news today?", "Wait, hold on, what's the news?",
              "Okay stop. Tell me the news today"]:
        assert toolsets.forced_tools(q) == [("news_search", {"query": "India top news today", "days": 2})] \
            or toolsets.forced_tools(q)[0][1]["query"] == "India top news today", q


def test_today_facts_are_looked_up_not_recalled():
    from brain import toolsets
    for q in ["Hey Jarvis, tell me something fun about today.", "what happened on this day?",
              "today in history"]:
        tools = toolsets.forced_tools(q)
        assert tools and tools[0][0] == "web_search" and "this day in history" in tools[0][1]["query"], q
    assert toolsets.forced_tools("what is the capital of Peru") == []


def test_claude_code_is_not_heard_as_lord_code():
    from brain import heard
    assert heard.fix("Which is better? Clod Code or Gemini?") == "Which is better? Claude Code or Gemini?"
    assert heard.fix("Hey Jeeves, open Clod code") == "Hey Jarvis, open Claude Code"
    assert heard.fix("hey जार्विस what time") == "hey Jarvis what time"


def test_live_mode_is_gone():
    """"I'm never going to use the live mode again, so completely remove it"."""
    from interfaces import web
    assert "/ws/live" not in {getattr(r, "path", "") for r in web.app.routes}


def test_the_prompt_forbids_inventing_facts_and_next_step_labels():
    import config
    from brain import personality
    assert "Never invent events" in config.get_system_prompt("voice")
    assert "never write 'Next step:'" in personality.CUES["coach"]
    assert "never invent its features" in personality.OPINION_CUE


def test_product_opinions_never_claim_unseen_benchmarks():
    from brain import personality
    assert "never claim benchmarks" in personality.OPINION_CUE


def test_tool_comparisons_are_searched_and_grounded():
    from brain import toolsets
    for q in ["Which is better for debugging? Claude Code or Gemini?",
              "which is better for my project cloud code gemini anti gravity or codex",
              "Flutter vs React Native for my app"]:
        tools = toolsets.forced_tools(q)
        assert tools and tools[0][0] == "web_search" and "comparison review" in tools[0][1]["query"], q
        assert "search results only" in toolsets.turn_hint(q, roll=0.9)
    assert toolsets.forced_tools("which is better, tea or coffee") == []
    assert toolsets.forced_tools("what is the price of bitcoin vs gold")[0][0] == "web_search"


def test_silence_is_not_a_question():
    from brain.nospeech import no_speech, SORRY
    for silent in ["", ".", " . ", "...", "?", "um", "Uh, hmm.", "mm-hmm", "Thank you for watching!", "you"]:
        assert no_speech(silent), repr(silent)
    for spoken in ["Thanks", "What time is it?", "ok", "no", "2", "yes please", "thank you very much"]:
        assert not no_speech(spoken), repr(spoken)
    assert SORRY == "Sorry, I didn't catch that, sir."


def test_local_news_means_his_city_and_thanks_is_not_a_topic():
    from brain import toolsets
    toolsets.OWNER_CITY = "Pune"
    calls = toolsets.forced_tools("Tell me the local news.")
    assert calls and calls[0][1]["query"] == "Pune local news today"
    calls = toolsets.forced_tools("What is trending online? This is... Thank you.")
    assert "thank" not in calls[0][1]["query"].lower()


def test_asked_about_its_own_models_it_gets_the_real_chain():
    from brain import toolsets
    hint = toolsets.turn_hint("Which models does your brain consist of?", None, [])
    assert "gpt-oss-120b" in hint and "not in it" in hint


def test_turns_are_sorted_into_light_standard_and_heavy():
    from brain.tiers import classify
    for said in ["Hey Jarvis", "thanks", "how are you", "what's up", "tell me a joke", "stop"]:
        assert classify(said) == "light", said
    for said in ["Derive the transfer function of a second order low pass filter",
                 "Write a Verilog testbench for a shift register",
                 "Compare an inverting and non-inverting op-amp"]:
        assert classify(said) == "heavy", said
    assert classify("What do you think about Pune traffic these days then") == "standard"


def test_the_tier_decides_which_model_is_tried_first_and_the_rest_still_follow(monkeypatch):
    from brain import llm
    monkeypatch.setattr(llm, "_chain", [llm.Brain(*e.split(":", 1)) for e in [
        "groq:openai/gpt-oss-120b", "groq:openai/gpt-oss-20b", "gemini:gemini-4-hydrogen",
        "gemini:gemini-flash-lite-latest", "nvidia:qwen/qwen4-35b-a3b"]])
    monkeypatch.setattr(llm, "_dead", set())
    monkeypatch.setattr(llm, "_cooldown", {})
    llm.set_tier("light")
    llm._climb()
    assert str(llm._current()) == "groq:openai/gpt-oss-20b"
    assert [str(llm.chain()[i]) for i in llm._order()][:3] == [
        "groq:openai/gpt-oss-20b", "gemini:gemini-flash-lite-latest", "nvidia:qwen/qwen4-35b-a3b"]
    assert len(llm._order()) == 5                       # nothing is dropped: still the safety net
    llm._cooldown[1] = 10 ** 12                         # 20b is out of quota
    llm._climb()
    assert str(llm._current()) == "gemini:gemini-flash-lite-latest"
    llm.set_tier("heavy")
    llm._cooldown.clear()
    llm._climb()
    assert str(llm._current()) == "groq:openai/gpt-oss-120b"
    llm.set_tier("standard")
    llm._climb()
    assert llm._idx == 0


def test_whats_todays_news_means_india_top_news_not_a_search_for_the_word_todays():
    # "What's today's news?" searched "today's news" and read out US stories.
    from brain import toolsets
    for said in ["What's today's news?", "what is tonight's news", "Give me this morning's news"]:
        calls = toolsets.forced_tools(said, [])
        assert calls and calls[0][1]["query"] == "India top news today", (said, calls)


def test_open_two_things_opens_each_and_never_searches_the_news(monkeypatch):
    # "Open YouTube Music and Google News" searched the news.
    from brain import fastpath, toolsets
    opened = []
    monkeypatch.setattr("tools.files.open_target", lambda t: opened.append(t) or f"Opening {t}.")
    assert toolsets.forced_tools("Open YouTube Music and Google News.", []) == []
    reply, tool = fastpath.handle("Open YouTube Music and Google News.")
    assert opened == ["YouTube Music", "Google News"] and tool == "open_app_or_folder"
    assert "YouTube Music and Google News" in reply
