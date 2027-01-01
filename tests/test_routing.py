"""What each sentence leads to, before any model answers."""
import json
import sqlite3
import time
import pytest
from brain import fastpath
from brain import heard, llm, toolsets
from brain import llm, toolsets
from brain.llm import OPENAI_TOOLS
from brain.tiers import classify
from brain.tools_schema import TOOL_SCHEMAS
from brain.toolsets import CORE, TOOLSETS, schemas_for, select
from brain.toolsets import forced_tools, _news_topic
from brain.toolsets import forced_tools, turn_hint, QUIZ_HINT
from datetime import datetime, timedelta
from tools import files, windows
from tools import reminders


# ── from test_toolsets.py ──────────────────────────────────────────────────────────

# tests/test_toolsets.py
# Per-request tool selection. Sending all 44 schemas cost ~4,600 tokens a
# request against an 8,000 tokens-per-minute free tier, so every tool-using turn
# 429'd. Selection must cut that without ever hiding a tool a request needs.


def test_every_tool_is_reachable():
    """A tool in no toolset would be silently unusable forever."""
    defined = {t["name"] for t in TOOL_SCHEMAS}
    routed = set(CORE) | {t for ts in TOOLSETS.values() for t in ts["tools"]}
    assert defined - routed == set(), "unreachable tools"
    assert routed - defined == set(), "toolsets name tools that do not exist"


def _h(text):
    return [{"role": "assistant", "content": text}]


def test_requests_get_the_tool_they_need():
    for request_text, history, needed in [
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
    ]:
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


def test_time_and_date_need_no_model():
    for ask in ("what time is it", "Jarvis, what's the time?", "hey jarvis what time is it now",
                "What's that time Jarvis?", "What is the time?", "whats the time", "tell me the time",
                "Time?", "what's the current time", "do you know the time", "what time is it right now"):
        reply, tool = fastpath.handle(ask)
        assert reply.startswith("It is ") and tool is None, ask
    for ask in ("what's the date today", "what is today's date", "what day is it", "date today?",
                "what's the day today"):
        assert fastpath.handle(ask)[0].startswith("Today is "), ask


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


# ── from test_open_close.py ──────────────────────────────────────────────────────────

# "Open Gmail" opened the Windows Mail app ("mail" matched inside
# "gmail"); "Open Gmail in Chrome" opened only Chrome; "Close Jarvis folder"
# was answered "closed" with no way to close anything.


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


# ── from test_news_sections.py ──────────────────────────────────────────────────────────

# "national and international news" came back as one blended list.


def test_both_feeds_get_their_own_labelled_section():
    calls = toolsets.forced_tools("Tell me the national and the international news")
    labels = [llm._NEWS_SECTIONS.get(args["query"]) for _, args in calls]
    assert labels == ["National", "International"]
    assert "'National:'" in llm.NEWS_SECTION_HINT.format("National")


# ── from test_chatty_news.py ──────────────────────────────────────────────────────────

# Chatty news questions: the leftover words became the search query and found nothing.


CHATTY = [
    ("So what's the news today? I read there is something new about Acme and I heard a lot of news. What's happening?", "Acme"),
    ("What's the news today Jarvis? I heard a lot of news about Acme CEO and", "Acme CEO"),
    ("What's the news today Jarvis? I read that a lot is going on with Acme CEO and a lot of things happening in both India and USA.", "Acme CEO"),
]


def test_chatty_question_searches_the_subject():
    for text, topic in CHATTY:
        assert _news_topic(text) == topic
        assert forced_tools(text) == [("news_search", {"query": f"{topic} news", "days": 2})]


# ── from test_greet_quiz.py ──────────────────────────────────────────────────────────


def test_quiz_gets_the_answer_key_hint():
    assert turn_hint("give me 3 exam level MCQs on op-amps") == QUIZ_HINT
    assert turn_hint("quiz me on BJTs") == QUIZ_HINT


def test_attempt_first_or_unrelated_gets_no_hint():
    assert "remember" not in turn_hint("give me 3 MCQs on op-amps, let me attempt first", roll=0.9)
    assert turn_hint("give me 3 MCQs on op-amps, let me attempt first", roll=0.9) != QUIZ_HINT
    assert "No joke added" in turn_hint("what time is it", roll=0.9)


def test_live_mode_is_gone():
    """"I'm never going to use the live mode again, so completely remove it"."""
    from interfaces import web
    assert "/ws/live" not in {getattr(r, "path", "") for r in web.app.routes}


def test_tool_comparisons_are_searched_and_grounded():
    from brain import toolsets
    # Without a purpose he is asked what it is for first.
    for q in ["Which is better for debugging C? Claude Code or Gemini?",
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


def test_open_two_things_opens_each_and_never_searches_the_news(monkeypatch):
    # "Open YouTube Music and Google News" searched the news.
    from brain import fastpath, toolsets
    opened = []
    monkeypatch.setattr("tools.files.open_target", lambda t: opened.append(t) or f"Opening {t}.")
    assert toolsets.forced_tools("Open YouTube Music and Google News.", []) == []
    reply, tool = fastpath.handle("Open YouTube Music and Google News.")
    assert opened == ["YouTube Music", "Google News"] and tool == "open_app_or_folder"
    assert "YouTube Music and Google News" in reply


# ── what is looked up before a model answers, all in one place ────────────────
TOP = "India top news today"


def test_what_is_looked_up_first():
    for tool, asks in {
        "analyse_screen": ["take a screenshot of what I'm viewing"],
        "web_search": ["what is the value of the rupee today", "convert 50 euro to rupees", "dollar to rupee", "who won the IPL final",
                       "what's the gold rate in Pune", "What is the price of one Reliance stock?", "Reliance share price",
                       "what is TCS trading at", "Infosys stock value today", "Who is the Chief Minister of Utrakan?",
                       "who's the current prime minister of UK", "who is the CEO of Infosys", "Who is the finance minister of India"],
        "check_reminders": ["what's my plan today?", "what is on today", "today's plan"],
        "list_open_windows": ["How many tabs are open now?", "what all is open on my laptop", "which apps are running"],
        "check_inbox": ["any new emails?", "check my mail", "did the placement cell reply"],
        "activity_log": ["what did you do today?", "what have you done for me yesterday"],
    }.items():
        for ask in asks:
            assert forced_tools(ask)[0][0] == tool, ask
    assert forced_tools("what's my plan today?") == [("check_reminders", {})]
    assert forced_tools("which apps are running") == [("list_open_windows", {})]
    assert forced_tools("what have you done for me yesterday")[0][1] == {"day": "yesterday"}


def test_searches_use_his_words():
    from brain import heard
    for said, query in (("Search the web: which is better for a beginner, KiCad or Altium?", "which is better for a beginner, KiCad or Altium"),
                        ("Jarvis, google the best soldering iron under 3000", "the best soldering iron under 3000"),
                        ("I want you to tell me about the Statue of Unity", "the Statue of Unity")):      # from memory one day, looked up the next
        assert forced_tools(heard.fix(said)) == [("web_search", {"query": query})]
    # "something interesting about today" got an invented probe anniversary
    for q in ("Hey Jarvis, tell me something interesting about today.", "what happened on this day?", "today in history"):
        assert forced_tools(q)[0][0] == "web_search" and "this day in history" in forced_tools(q)[0][1]["query"], q


def test_which_news(monkeypatch):
    for said in ("What's the news?", "what's the latest news", "What's trending today?", "Jarvis, stop. What's the news today?",
                 "Wait, hold on, what's the news?", "Okay stop. Tell me the news today", "What's today's news?", "what is tonight's news",
                 "Give me this morning's news"):
        assert forced_tools(said) == [("news_search", {"query": TOP, "days": 2})], said
    assert forced_tools("tech news")[0][1]["query"] == "technology news today"
    from brain import toolsets
    monkeypatch.setattr(toolsets, "OWNER_CITY", "Pune")
    assert forced_tools("Tell me the local news.")[0][1]["query"] == "Pune local news today"
    assert "thank" not in forced_tools("What is trending in social media? This is... Thank you.")[0][1]["query"].lower()


def test_what_is_not_looked_up():
    for said in ("good morning jarvis", "Hey Jarvis", "hi", "Good evening, sir!", "hello jarvis", "tell me a joke, jarvis",
                 "hi jarvis, open chrome", "hello world program in C", "good morning message for my mom", "plan a trip to Goa",
                 "open chrome on my laptop", "is it worth learning rust", "remind me to pay the 50 dollars to Ravi", "clean the screen of my code",
                 "what is the capital of Peru", "who is better, BJT or MOSFET", "open chrome", "open google", "google",
                 "Look up my notes on filters",                                   # his own files, perhaps
                 "Tell me about yourself", "tell me about my projects", "tell me about it"):
        assert forced_tools(said) == [], said
    assert not any(n == "web_search" for n, _ in forced_tools("tell me about the weather"))
    for said in ("write an email to my professor", "show my email drafts", "read my email draft", "how do I check mail settings in outlook"):
        assert not any(c[0] == "check_inbox" for c in forced_tools(said)), said


def test_what_is_left_to_the_model(monkeypatch):
    monkeypatch.setattr("tools.files.open_target", lambda t: 1 / 0)   # must not be called
    monkeypatch.setattr(windows, "close_target", lambda t: 1 / 0)
    for ask in ("what time is my exam tomorrow", "what time is it in London", "what's the time complexity of quicksort", "time management tips",
                "what date is the entrance exam", "what time should I wake up", "open config.py and fix the bug", "open the file notes.txt",
                "start a timer", "open a new email draft to the professor", "start the quiz", "time complexity of quicksort", "open config.py",
                "close the reminder", "close task 3", "close the deal", "close this email draft", "Open any news channel."):
        assert fastpath.handle(ask) is None, ask


def test_misheard_words_are_put_right():
    from brain.heard import fix
    for said, meant in (("Which is better? Lord Code or Gemini?", "Which is better? Claude Code or Gemini?"),
                        ("Hey Jeeves, open Lord code", "Hey Jarvis, open Claude Code"), ("hey जार्विस what time", "hey Jarvis what time"),
                        ("difference between USB32 and STM32?", "difference between ESP32 and STM32?"), ("buy a USB 32 GB drive", "buy a USB 32 GB drive"),
                        ("I want you to tell me about the Statue of Unity", "tell me about the Statue of Unity")):
        assert fix(said) == meant
    assert "Claude Code" in fix("a prompt that I can paste to cloud port")


def test_thanks_gets_a_short_courtesy_and_no_model():
    """It was answered with invented facts about the laptop."""
    for said in ["Thank you.", "Thanks to Javis.", "okay thanks Jarvis", "Thank you so much, Jarvis!"]:
        from brain import fastpath, heard
        a, b = (fastpath.handle(heard.fix(said)) for _ in range(2))
        assert a and a[1] is None and len(a[0]) < 30 and a != b


def test_thanks_with_a_request_still_goes_on():
    for said in ["Thanks, now open Chrome and play a song", "thank you note for my professor"]:
        from brain import fastpath
        assert fastpath._THANKS.match(said) is None


def test_the_starter_button_reads_the_real_front_page():
    """"Read me the news" is a button in the app; it searched for the words "Read news"."""
    from brain.toolsets import forced_tools
    for said in ("Read me the news", "Play the news", "Read out the news please"):
        assert forced_tools(said) == [("news_search", {"query": "India top news today", "days": 2})], said
    assert "acme" in forced_tools("read me the Acme news")[0][1]["query"].lower()


def test_news_is_tried_twice(monkeypatch):
    import requests
    from tools import web_search as ws
    calls = []

    def get(*a, **k):
        calls.append(1)
        raise requests.ConnectionError()
    monkeypatch.setattr(ws.requests, "get", get)
    monkeypatch.setattr(ws.time, "sleep", lambda s: None)
    assert ws.headlines("technology news today").startswith("News search failed (ConnectionError)")
    assert len(calls) == 2


def test_hints_for_the_turns_that_went_wrong():
    from brain import toolsets as t
    assert t.turn_hint("Make that shorter").startswith(t.SHORTER_HINT)
    assert t.turn_hint("So what are my preferences for working together?").startswith(t.MY_PREFS_HINT)
    assert t.turn_hint("I slept well, thanks.").startswith(t.SMALL_TALK_HINT)
    assert t.turn_hint("Update my resume with this").startswith(t.RESUME_HINT)
    assert t.forced_tools("You have seen my current resume, right?")[0][0] == "search_brain"
    for _ in range(60):
        assert t.WIT_HINT not in t.turn_hint("Give me an example")


def test_a_long_search_result_is_cut_rather_than_changing_model():
    from brain import llm
    brain = llm.Brain("groq", "openai/gpt-oss-120b")          # needs no key: works on a fresh copy too
    msgs = [{"role": "system", "content": "s" * 14500}, {"role": "user", "content": "compare them"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "1", "type": "function",
             "function": {"name": "web_search", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "1", "content": "r" * 16000}]
    body = llm._payload(msgs, [], False, brain)
    assert 1800 <= len(body["messages"][-1]["content"]) < 16000
    assert len(msgs[-1]["content"]) == 16000                  # the original is not touched


def test_close_the_websites_closes_every_page_he_opened(monkeypatch):
    from tools import web_search as ws, windows
    titles = ["a news - Google Search", "b rate - Google Search", "sir's own page"]
    monkeypatch.setattr(windows, "_windows", lambda: [{"hwnd": 1, "proc": "chrome.exe", "title": titles[0]}])
    monkeypatch.setattr(windows, "_is_jarvis", lambda w: False)
    monkeypatch.setattr(windows, "_close_tab", lambda w: bool(titles.pop(0)))
    monkeypatch.setattr(time, "sleep", lambda s: None)
    monkeypatch.setattr(ws, "OPENED_BEFORE", [{"url": "b", "title": "b rate - Google Search", "window": "", "at": time.time()}])
    old = dict(ws.LAST_OPENED)
    try:
        ws.LAST_OPENED.update(url="a", title="a news - Google Search", window="", at=time.time())
        assert windows.close_target("the websites that you open") == "Closed the 2 pages I had opened."
        assert titles == ["sir's own page"]
        assert windows.close_target("the websites").startswith("NOT FOUND: none of the pages I opened")
    finally:
        ws.LAST_OPENED.clear()
        ws.LAST_OPENED.update(old)


def test_headlines_are_spoken_as_separate_points():
    """"There is no break in between 2 points while it's telling it"."""
    import json
    import os
    import subprocess
    src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend", "src", "speech.js")
    code = ("const {createCutter}=await import(process.argv[1]);const c=createCutter();const o=[];"
            "for(const b of ['- Fog shuts Delhi\\n- Mine PIL in',' court\\n','- Hasina plans to return, her aide says'])o.push(...c.push(b));"
            "o.push(...c.push('',true));o.push(...(()=>{const d=createCutter();return d.push('Steps:\\n1. Open it\\n2. Press save\\n',true)})());"
            "console.log(JSON.stringify(o))")
    from pathlib import Path
    r = subprocess.run(["node", "--input-type=module", "-e", code, Path(src).as_uri()], capture_output=True, text=True, timeout=20)
    got = json.loads(r.stdout)
    assert [g["text"] for g in got] == ["Fog shuts Delhi.", "Mine PIL in court.", "Hasina plans to return, her aide says.",
                                        "Steps:", "1. Open it.", "2. Press save."]
    assert [g["pause"] for g in got] == [False, True, True, False, True, True]


def test_the_server_ends_each_line_too():
    from interfaces.web import end_lines
    assert end_lines("- Fog shuts Delhi\n- Mine PIL\nDone.") == "- Fog shuts Delhi.\n- Mine PIL.\nDone."


# ---- "The information Jarvis is giving and the summary do not match at all"
_PAGE = ("ESP32 vs STM32 - Google Search\nAll\nImages\nAI Overview\nPlay audio\n[Highlight start]\nPick ESP32 when you "
         "need built-in Wi-Fi, and STM32 for real-time control\n[Highlight end]\n. Neither is strictly better.\n+4\n"
         "Show more\nPeople also ask\nIs ESP32 obsolete?")


def test_google_summary_is_read_from_the_page():
    from tools.google_answer import extract
    got = extract(_PAGE)
    assert got.startswith("Pick ESP32 when") and got.endswith("Neither is strictly better.")
    assert "Highlight" not in got and "People also" not in got
    assert extract("ordinary results\nReddit\n") == "" and extract("AI Overview\nSearching...\n") == ""


def test_the_answer_is_given_the_summary_he_is_looking_at(monkeypatch):
    from tools import google_answer, web_search as ws
    monkeypatch.setattr(ws, "_show", lambda u, t: True)
    monkeypatch.setattr(google_answer, "read", lambda q, wait=0: "Pick ESP32 for Wi-Fi and STM32 for control.")
    monkeypatch.setattr(ws, "_web_results", lambda q: [{"href": "https://a.example/x", "title": "A", "body": "b"}])
    monkeypatch.setattr(ws, "_read", lambda u, t: ("A page", "", "text " * 40, []))
    ws.note_turn("x")
    out = ws.search("esp32 or stm32")
    assert out.index("GOOGLE'S AI SUMMARY") < out.index("Pick ESP32 for Wi-Fi") < out.index("Web results for")
    ws.note_turn("next")
    assert ws._summary == ""                                    # never carried into another question


def test_an_answer_written_twice_is_said_once():
    from brain.llm import _said_once
    a = "Richard Trevithick's Puffing Devil carried seven passengers on its first steam-powered test ride in 1801."
    b = "Richard Trevithick's Puffing Devil carried seven passengers on its inaugural steam-powered ride in 1801."
    assert _said_once(a + b) == a
    other = a + "The weather in Pune stays dry until Saturday, with a low of fifteen degrees."
    assert _said_once(other) == other


def test_close_all_the_websites_that_you_opened(monkeypatch):
    from brain import fastpath
    from tools import windows
    monkeypatch.setattr(windows, "_close_my_pages", lambda: "Closed the 2 pages I had opened.")
    monkeypatch.setattr(windows, "_windows", lambda: [])
    assert fastpath.handle("Close all the websites that you opened.")[0] == "Closed the 2 pages I had opened, sir."
    assert windows.close_target("all tabs").startswith("NOT CLOSED")      # his own tabs stay safe


def test_the_summary_rule_comes_last_and_only_when_there_is_one(monkeypatch):
    from tools import web_search as ws
    monkeypatch.setattr(ws, "_summary", "")
    assert ws.summary_rule() == ""
    monkeypatch.setattr(ws, "_summary", "Apollo 8 orbited the Moon in 1968.")
    assert "Apollo 8" in ws.summary_rule() and "same main point first" in ws.summary_rule()


def test_he_closes_exactly_his_own_tabs_even_after_a_restart(monkeypatch):
    """He said none was open while six were: the list was lost and the tabs were not in front."""
    from tools import my_tabs, web_search as ws, windows
    tabs = ["Inbox - Gmail", "esp32 vs stm32 - Google Search", "YouTube", "today in history - Google Search",
            "today in history - Google Search", "News24 - Latest - Inactive tab - 143 MB freed up", "today in history - Google Search"]
    monkeypatch.setattr(my_tabs, "_open_tabs", lambda: [(t, lambda t=t: tabs.remove(t) or True) for t in list(tabs)])
    monkeypatch.setattr(my_tabs.time, "sleep", lambda s: None)
    monkeypatch.setattr(windows, "_windows", lambda: [])
    monkeypatch.setitem(ws.LAST_OPENED, "title", "")            # a fresh start: nothing in memory
    for t in ("esp32 vs stm32 - Google Search", "today in history - Google Search", "today in history - Google Search",
              "News24 - Latest", "a page sir closed already"):
        my_tabs.remember("https://x/" + t, t)
    assert windows.close_target("all the tabs that you opened") == "Closed the 4 pages I had opened."
    # The third "today in history" is one sir opened himself: he opened two, so two are closed.
    assert tabs == ["Inbox - Gmail", "YouTube", "today in history - Google Search"]
    assert my_tabs.load() == []


def test_laplace_means_the_transform_to_him():
    from brain import toolsets as t
    assert "Laplace transform" in t.turn_hint("How do you derive the Laplace rule?")


def test_the_laptop_never_stands_still_while_it_can_be_seen():
    """"After a few seconds, the app becomes static in the laptop"."""
    import json
    import os
    import subprocess
    from pathlib import Path
    src = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) / "frontend" / "src" / "power.js"
    code = ("const p=await import(process.argv[1]);console.log(JSON.stringify([String(p.restAfter({battery:false})),"
            "p.restAfter({battery:true}),p.frameRate({busy:false,hidden:false,resting:false}),p.frameRate({busy:false,hidden:true})]))")
    r = subprocess.run(["node", "--input-type=module", "-e", code, src.as_uri()], capture_output=True, text=True, timeout=20)
    assert json.loads(r.stdout) == ["Infinity", 600000, 30, 0], r.stderr


def test_an_installed_app_comes_before_the_website(monkeypatch):
    """"Open LinkedIn app" opened the website, though the app is on the laptop."""
    from brain import fastpath
    from tools import files
    did = []
    monkeypatch.setattr(files, "_start_app", lambda t: ("LinkedIn", "id!App") if t == "linkedin" else None)
    monkeypatch.setattr(files, "_launch", lambda a: did.append(("app", a)))
    monkeypatch.setattr(files, "_open", lambda a: did.append(("site", a)))
    for said in ("Open LinkedIn", "Open LinkedIn app.", "Open the LinkedIn website"):
        fastpath.handle(said)
    assert [d[0] for d in did] == ["app", "app", "site"]
    did.clear()
    files.open_target("gmail")                              # no app of that name: the site, as before
    assert did[0][0] == "site"


def test_music_controls_are_understood():
    for said, action in [
        ("Pass the music.", "pause"), ("Pause the music", "pause"), ("pause", "pause"), ("Jarvis, please pause it", "pause"),
        ("You did not pause the music.", "pause"), ("The music is still playing", "pause"), ("stop the song", "pause"),
        ("Resume the music", "resume"), ("play the music", "resume"), ("skip this song", "next"), ("play the next song", "next"),
        ("What song is this?", "status"), ("What's playing?", "status"),
        ("Pause the video", "pause"), ("resume the video", "resume"), ("skip this video", "next"), ("next video please", "next"),
        ("play the next video", "next"), ("skip ahead 30 seconds", "seek"), ("rewind the video by ten seconds", "seek"),
        ("go to the next page", None), ("skip the next question", None), ("go back a page", None), ("wait 10 seconds", None),
        ("Play Yesterday", None), ("stop", None), ("pass me the notes", None), ("Close the website", None),
        ("open my resume", None), ("how do I pause a thread in Python", None), ("skip the introduction", None),
    ]:
        from tools import player
        assert player.wanted(said) == action


def test_he_never_claims_a_pause_that_did_not_happen(monkeypatch):
    """"Pausing the music now, sir." / "You did not pause the music." """
    from brain import llm
    from tools import player
    on = {"app": "Chrome", "state": "Playing", "title": "Yesterday", "artist": "The Beatles"}
    off = dict(on, state="Paused")
    say = lambda: "".join(p for k, p in llm.stream_final("Pass the music.", []) if k == "token")
    monkeypatch.setattr(player, "_ask", lambda a: ([on], [off]))
    assert say() == "Paused Yesterday by The Beatles, sir."
    monkeypatch.setattr(player, "_ask", lambda a: ([on], [on]))
    assert say() == "I tried, sir, but Yesterday by The Beatles is still playing."
    monkeypatch.setattr(player, "_ask", lambda a: ([], []))
    assert say() == "Nothing is playing on the laptop, sir."
    monkeypatch.setattr(player, "_ask", lambda a: None)
    assert "haven't changed anything" in say()


def test_close_the_website_finds_a_page_he_opened_without_a_search(monkeypatch, tmp_path):
    """He opened YouTube Music, its title became the song's, and "close the website" closed nothing."""
    from tools import my_tabs, windows
    monkeypatch.setattr(my_tabs, "STORE", str(tmp_path / "pages.json"))
    tabs = [["YouTube Music", [42, 1]], ["Inbox - Gmail", [42, 2]]]
    monkeypatch.setattr(my_tabs, "_open_tabs", lambda: [
        (t[0], lambda t=t: tabs.remove(t) or True, t[1], t is tabs[-1]) for t in list(tabs)])
    before = [t[1] for t in tabs]
    tabs.append(["YouTube Music", [42, 3]])                                   # the one he opened
    my_tabs._find_new("https://music.youtube.com", before, tries=2, wait=0)
    tabs[-1][0] = "Yesterday | YouTube Music – Audio playing"
    assert windows.close_target("the website").startswith("Closed")
    assert [t[1] for t in tabs] == [[42, 1], [42, 2]]
    assert "NOT FOUND" in windows.close_target("the website")
    assert len(tabs) == 2


@pytest.mark.parametrize("said, seconds", [
    ("skip ahead 30 seconds", 30), ("skip 10 seconds", 10), ("go back 10 seconds", -10), ("go back a minute", -60),
    ("rewind 20 seconds", -20), ("fast forward the video by two minutes", 120), ("skip 30 seconds back", -30),
    ("remind me in 10 seconds", 0), ("go 10 seconds", 0), ("skip this video", 0),
])
def test_jumping_inside_a_video(said, seconds, monkeypatch):
    """"It should also be able to pause and skip videos too, not just music." """
    from tools import player
    assert player.seek_wanted(said) == seconds
    vid = {"app": "Chrome", "state": "Playing", "title": "Fourier series", "artist": "3Blue1Brown", "pos": 60}
    monkeypatch.setattr(player, "_ask", lambda a, s=0: ([vid], [vid]))
    if seconds == -60:
        assert player.reply("seek", seconds) == "Moved back 1 minute, sir."
    monkeypatch.setattr(player, "_ask", lambda a, s=0: ([vid], []))
    if seconds:
        assert "would not jump" in player.reply("seek", seconds)


def test_a_tab_that_stays_open_is_not_called_closed(monkeypatch, tmp_path):
    """Trying it live, he said the music page was closed while it was still playing."""
    from tools import my_tabs, windows
    monkeypatch.setattr(my_tabs, "STORE", str(tmp_path / "pages.json"))
    monkeypatch.setattr(my_tabs, "_open_tabs", lambda: [("Song | YouTube Music", lambda: True, [42, 9], True)])
    monkeypatch.setattr(my_tabs, "_gone", lambda tab_id, wait=0: False)
    my_tabs._save([{"url": "https://music.youtube.com/x", "title": "song", "id": [42, 9], "at": time.time()}])
    assert windows.close_target("the website").startswith("NOT CLOSED")
    assert len(my_tabs.load()) == 1                                       # still his, for the next try


def test_long_video_titles_are_said_short():
    from tools import player
    say = lambda t: player._name({"title": t, "artist": ""})
    assert say("But what is a Fourier series?  From heat flow to drawing with circles | DE4") == "But what is a Fourier series?"
    assert say("Po Well and Truly Broke Tigress’s Heart 🐼✨.#movie #foryou #edit #funny") == "Po Well and Truly Broke Tigress’s Heart"
    assert say("Yesterday") == "Yesterday"


def test_close_all_the_websites_closes_his_and_leaves_mine(monkeypatch):
    # he said he could not tell which tabs were his, while keeping a list of them.
    from tools import windows
    monkeypatch.setattr(windows, "_windows", lambda: [])
    monkeypatch.setattr(windows, "_close_recorded", lambda most=40: ["Closed the page 'a'.", "Closed the page 'b'."])
    assert windows.close_target("all the websites") == "Closed the 2 pages I had opened and left your own tabs alone."


def test_the_rupee_rate_comes_from_a_rate_service(monkeypatch):
    from tools import web_search as ws
    asked = []

    class R:
        def json(self):
            return {"rates": {"INR": 92.946475}, "time_last_update_utc": "Sat, 26 Dec 2026 00:02:31 +0000"}
    monkeypatch.setattr(ws.requests, "get", lambda url, **k: asked.append(url) or R())
    assert "1 USD = 92.95 INR" in ws._rate("What's the current rupee vs dollar rate?")
    assert asked == ["https://open.er-api.com/v6/latest/USD"]
    assert ws._rate("current repo rate") == "" and ws._rate("price in rupees") == ""
    assert ws._pair("singapore dollar to rupee") == ["SGD", "INR"]


NOW = datetime(2026, 12, 24, 8, 54, 10)


def test_reminder_times():
    for said, want in [
        ("tomorrow at 10.30am", "2026-12-25 10:30"),        # was saved as 08:54, the time "now"
        ("tomorrow at 10:30am", "2026-12-25 10:30"),
        ("at 6.15 pm", "2026-12-24 18:15"),
        ("6.15", "2026-12-24 18:15"),                       # next time the clock shows it
        ("tomorrow at 7", "2026-12-25 07:00"),
        ("tonight at 9", "2026-12-24 21:00"),
        ("6 in the evening", "2026-12-24 18:00"),
        ("half past five", "2026-12-24 17:30"),
        ("in 2.5 hours", "2026-12-24 11:24"),
        ("in half an hour", "2026-12-24 09:24"),
        ("in 5 mins", "2026-12-24 08:59"),
        ("at 8 am", "2026-12-25 08:00"),
        ("next monday at 10 am", "2026-12-28 10:00"),
        ("December 25 at 9", "2026-12-25 09:00"),
        ("2026-12-24T18:15:00", "2026-12-24 18:15"),
        ("midnight", "2026-12-25 00:00"),
    ]:
        got = reminders._parse_time(said, NOW)
        assert got and got.strftime("%Y-%m-%d %H:%M") == want, (said, got)


def test_no_clear_time_is_asked_about_never_guessed():
    for said in ["tomorrow", "tomorrow morning", "soon", "", "at 8 am today"]:
        assert reminders._parse_time(said, NOW) is None


def test_confirmation_always_states_the_saved_time():
    d = datetime.now() + timedelta(days=1)
    out = reminders.confirmation(f"Reminder set: 'go to my dentist' at 10:30 AM on {d:%A, %d %B}. "
                                 "Device alarms: x.")
    assert out == "Done, sir. I'll remind you to go to your dentist at 10:30 AM tomorrow."
    assert reminders.confirmation("NOT SET: 'soon' has no clear time") == ""


def test_the_models_own_wording_of_a_reminder_is_replaced(monkeypatch):
    d = datetime.now() + timedelta(days=1)

    def fake(user, hist, seen, interface, on_tool_result=None):
        on_tool_result("set_reminder", {}, f"Reminder set: 'go to the dentist' at 10:21 AM on "
                                           f"{d:%A, %d %B}. Device alarms: x.")
        yield ("meta", "set_reminder")
        yield ("token", "Reminder set for 10:30 AM.")
    monkeypatch.setattr(llm, "_agent_stream", fake)
    out = "".join(t for k, t in llm.stream_final("I have the dentist tomorrow at 10.30am, so remind me", [])
                  if k == "token")
    assert "10:21 AM tomorrow" in out and "10:30" not in out


def test_a_reminder_that_came_due_during_sleep_is_delivered_on_waking(monkeypatch):
    due = datetime.now() - timedelta(hours=2)
    monkeypatch.setattr(reminders, "take_overdue",
                        lambda: [{"id": 9, "text": "evening prayers", "due_at": due.isoformat()}])
    heard_, gone = [], []
    monkeypatch.setattr(reminders, "_fire_listeners", [lambda t: heard_.append(t) or True])
    monkeypatch.setattr(reminders, "dismiss", gone.append)
    assert reminders.catch_up() == 1 and gone == [9]
    assert "evening prayers" in heard_[0] and "was due at" in heard_[0]
    monkeypatch.setattr(reminders, "_fire_listeners", [lambda t: False])   # nobody connected
    gone.clear()
    assert reminders.catch_up() == 0 and gone == []                        # kept for later


def test_misheard_coding_tools():
    f = heard.fix("How should I use both anti-gravity and cloud code together?")
    assert "Google Antigravity and Claude Code" in f
    assert toolsets.forced_tools(f, [])[0][0] == "web_search"
    assert heard.fix("How does anti-gravity work in films?") == "How does anti-gravity work in films?"


def test_a_greeting_gets_a_human_reply_not_the_last_answer():
    for said in ("Good morning, Jarvis.", "Hey Jarvis", "good evening"):
        hint = toolsets.turn_hint(said, 1, [])
        assert "ONLY a greeting" in hint and "ONE natural question" in hint
    assert "ONLY a greeting" not in toolsets.turn_hint("Good morning, what's the news?", 1, [])


def test_he_never_claims_to_be_gpt4():
    assert "NEVER say you are GPT-4" in toolsets.turn_hint("What can you tell about yourself Jarvis?", 1, [])
    assert classify("What can you tell about yourself?") != "light"


def test_a_missed_reminder_is_looked_up_and_owned():
    said = "Why didn't you remind me at 6.15?"
    assert toolsets.forced_tools(said, []) == [("check_reminders", {})]
    assert "never say it 'will fire'" in toolsets.turn_hint(said, 1, [])


def test_qwen_is_for_light_turns_only_and_dead_models_are_gone():
    import config
    assert config.TIER_FIRST["light"][1] == "groq:qwen/qwen3.8-27b"
    assert "groq:qwen/qwen3.8-27b" not in config.TIER_FIRST["heavy"]
    assert not any("nemotron-3-ultra" in m for m in config.BRAIN_CHAIN)
    for tier in config.TIER_FIRST.values():
        assert set(tier) <= set(config.BRAIN_CHAIN)


def test_gemini_has_room_to_finish_its_sentence():
    body = llm._payload([{"role": "user", "content": "hi"}], False, False,
                        llm.Brain("gemini", "gemini-4-hydrogen"), 1500)
    assert body["max_tokens"] == 4000 and body["reasoning_effort"] == "low"


def test_a_part_choice_is_answered_with_what_is_it_for():
    ask = toolsets.asks_choice_without_purpose
    for q in ("ESP32 or STM32?", "Which is better, ESP32 or STM32?", "I2C vs SPI", "LoRa or Zigbee?"):
        assert ask(q), q
        assert toolsets.forced_tools(q, []) == []
        assert toolsets.turn_hint(q, 0.9, []) == toolsets.ASK_PURPOSE_HINT
    for q in ("ESP32 or STM32 for my bird feeder?", "What is the difference between I2C and SPI?",
              "Tea or coffee?", "Claude or ChatGPT for writing code?"):
        assert not ask(q), q
    told = [{"role": "user", "content": "I'm building a weather station project"}]
    assert not ask("ESP32 or STM32?", told)


def test_advice_asks_for_the_specifics_but_facts_and_news_do_not():
    hint = lambda q, h=(): toolsets.turn_hint(q, 0.9, list(h))
    for q in ("Which laptop should I buy?", "Suggest a gift", "Should I take the course?",
              "Help me plan a trip", "What should I learn next?"):
        assert toolsets.SPECIFICS_HINT in hint(q), q
    for q in ("What's the news today?", "What is an op-amp?", "Open Chrome", "What time is it?",
              "price of gold", "Remind me at 5 pm to stretch", "Who won the match?"):
        assert "one short, sharp question" not in hint(q).replace("\n", " "), q
    asked = [{"role": "user", "content": "Which laptop should I buy?"},
             {"role": "assistant", "content": "What is your budget, sir?"}]
    assert "Decide now" in hint("45000, so which should I buy", asked)       # never asks twice
    assert not toolsets.asks_choice_without_purpose("ESP32 or STM32?", asked)
    said = "Around 45000 rupees, for travel"                                 # prices are looked up
    assert toolsets.forced_tools(said, asked)[0][0] == "web_search"
    assert "Which laptop should I buy? Around 45000" in toolsets.forced_tools(said, asked)[0][1]["query"]
    assert classify(said, asked, "text") == "standard"
    greeted = [{"role": "user", "content": "Good morning"},
               {"role": "assistant", "content": "Good morning, sir. How did you sleep?"}]
    assert toolsets.pending_choice(greeted) == "" and classify("quite well", greeted, "text") == "light"


def test_an_app_in_my_laptop_is_just_that_app(monkeypatch):
    # "Open the LinkedIn app in my laptop" went to a model, which did not open it
    opened = []
    monkeypatch.setattr("tools.files.open_target", lambda t: opened.append(t) or f"Opening {t}")
    for said in ("Open the LinkedIn app in my laptop.", "Open WhatsApp and my laptop.", "Open the Clock app", "Open Notepad on the laptop"):
        assert fastpath.handle(said)[1] == "open_app_or_folder"
    assert opened == ["LinkedIn", "WhatsApp", "Clock", "Notepad"]


def test_the_light_colour_is_not_a_satellite():
    from brain import heard
    from tools import wled
    assert wled.wanted(heard.fix("satellite color to blue")) == ("colour", "blue")
    assert heard.fix("What colour is a satellite?") == "What colour is a satellite?"
    assert any(wled.near([{"role": "user", "content": "Change our light colors to something nice"}]))      # so a claim is checked
