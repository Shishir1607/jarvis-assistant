# Consolidated brain, provider chain, streaming, figure-checking & formatting tests.


# ── from test_chain.py ──────────────────────────────────────────────────────────

# tests/test_chain.py
# The fall-forward chain. Every test here is a failure observed against a real
# provider, reproduced against a mock so it cannot return unnoticed.
import brain.llm as llm
from brain.llm import Brain


def test_short_429_waits_and_keeps_the_better_model(providers, ask, no_sleep):
    """Groq sent retry-after: 3 with 995/1000 daily requests left. Retiring the
    model over a three-second wait cost it for the rest of the session."""
    best, fallback = providers
    best.script = [("status", 429, 2)]
    text, err = ask()
    assert text == "reply from best"
    assert no_sleep and no_sleep[0] >= 2
    assert 0 not in llm._dead and 0 not in llm._cooldown


def test_medium_429_benches_then_climbs_back(providers, ask, no_sleep):
    best, fallback = providers
    best.script = [("status", 429, 45)]
    assert ask()[0] == "reply from fallback"
    assert 0 not in llm._dead and 0 in llm._cooldown
    assert ask()[0] == "reply from fallback"        # still benched
    llm._cooldown[0] = 0                            # its wait has passed
    assert ask()[0] == "reply from best"            # climbed back up


def test_long_429_benches_for_the_wait_then_climbs_back(providers, ask, no_sleep):
    """A daily-quota 429 retired the best model until restart; the server runs
    for days, so it stayed on the weaker one long after the quota refilled."""
    best, fallback = providers
    best.script = [("status", 429, 3600)]
    assert ask()[0] == "reply from fallback"
    assert 0 not in llm._dead and 0 in llm._cooldown
    llm._cooldown[0] = 0                            # the hour has passed
    assert ask()[0] == "reply from best"


def test_429_without_retry_after_benches_for_a_while(providers, ask, no_sleep):
    """No information about the wait: bench it for DAY_BENCH, not forever."""
    best, fallback = providers
    best.script = [("status", 429, None)]
    assert ask()[0] == "reply from fallback"
    assert 0 not in llm._dead and 0 in llm._cooldown


def test_413_is_not_retried_and_not_retired(providers, ask, no_sleep):
    """413 is deterministic (same payload, same size) and is the payload's
    fault, not the model's. A retry wasted a request; retiring lost the model."""
    best, fallback = providers
    best.script = [("status", 413, None)]
    assert ask()[0] == "reply from fallback"
    assert best.hits == 1
    assert 0 not in llm._dead


def test_transient_500_retries_in_place(providers, ask, no_sleep):
    best, fallback = providers
    best.script = [("status", 500, None)]
    assert ask()[0] == "reply from best"
    assert best.hits == 2 and not llm._dead


def test_empty_completion_is_a_failure_not_an_answer(providers, ask, no_sleep):
    """gpt-oss reasoning consumed max_tokens and returned HTTP 200 with
    content=''. Treated as an answer, sir got a blank reply and no error."""
    best, fallback = providers
    best.script = [("empty",), ("empty",)]
    assert ask()[0] == "reply from fallback"


def test_whole_chain_down_degrades_gracefully(providers, ask, no_sleep):
    llm._dead = {0, 1}
    text, err = ask()
    assert text == "" and err == llm.ALL_DOWN


def test_gemini_gets_a_placeholder_for_foreign_tool_calls():
    """Gemini rejected (HTTP 400) any tool call it did not generate itself, so
    falling forward to it mid-turn always failed."""
    g = Brain("gemini", "x")
    msgs = [{"role": "assistant", "content": None, "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}]}]
    out = llm._adapt(msgs, g)
    sig = out[0]["tool_calls"][0]["extra_content"]["google"]["thought_signature"]
    assert sig == llm._GEMINI_FOREIGN_SIGNATURE
    assert "extra_content" not in msgs[0]["tool_calls"][0], "must not mutate the original"


def test_gemini_own_signature_is_preserved():
    g = Brain("gemini", "x")
    real = {"extra_content": {"google": {"thought_signature": "REAL"}}}
    msgs = [{"role": "assistant", "content": None, "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}, **real}]}]
    out = llm._adapt(msgs, g)
    assert out[0]["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == "REAL"


def test_other_providers_never_see_the_gemini_field():
    groq = Brain("groq", "x")
    msgs = [{"role": "assistant", "content": None, "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}]}]
    assert llm._adapt(msgs, groq) is msgs


# ── from test_request_fit.py ──────────────────────────────────────────────────────────

import json
import pytest

from brain import llm


def _msgs(n_old_turns, pad=1500):
    m = [{"role": "system", "content": "S" * 9000}]
    for i in range(n_old_turns):
        m += [{"role": "user", "content": f"q{i} " + "x" * pad},
              {"role": "assistant", "content": f"a{i} " + "y" * pad}]
    m += [{"role": "user", "content": "the current question"}]
    return m


def test_old_turns_are_dropped_not_the_current_one():
    msgs = _msgs(6)
    out = llm._drop_old_turns(msgs, 5000)
    assert out[0]["role"] == "system" and out[-1]["content"] == "the current question"
    assert len(out) < len(msgs) and out[1]["role"] == "user"
    assert sum(len(json.dumps(m)) for m in msgs) - sum(len(json.dumps(m)) for m in out) >= 5000


def test_a_tool_turn_in_progress_is_kept():
    msgs = _msgs(3) + [
        {"role": "assistant", "content": None, "tool_calls": [{"id": "1"}]},
        {"role": "tool", "tool_call_id": "1", "content": "result"}]
    out = llm._drop_old_turns(msgs, 3000)
    assert out[-1]["role"] == "tool" and out[-2].get("tool_calls")
    assert out[-3]["content"] == "the current question"


def test_groq_request_that_was_too_large_now_fits():
    brain = llm.Brain("groq", "openai/gpt-oss-120b")
    msgs = _msgs(6, pad=1800)
    body = llm._payload(msgs, [], False, brain)       # raised RequestTooLarge before
    assert body["max_tokens"] >= llm.MIN_REPLY_TOKENS
    assert llm.estimate_tokens(body) + body["max_tokens"] + 200 <= llm.TPM_LIMIT["groq"]


def test_still_too_large_after_dropping_is_skipped():
    brain = llm.Brain("groq", "openai/gpt-oss-120b")
    huge = [{"role": "system", "content": "S" * 40000}, {"role": "user", "content": "hi"}]
    with pytest.raises(llm.RequestTooLarge):
        llm._payload(huge, [], False, brain)


def test_a_provider_that_fails_on_its_own_is_rested_not_hammered():
    import requests
    resp = requests.Response()
    resp.status_code = 400
    err = requests.HTTPError("400", response=resp)
    # first failure of a turn: one retry; once retried, it advances and rests
    assert llm._decide(err, 3, True, set())[0] == "retry"
    d = llm._decide(err, 3, True, {3})
    assert d[0] == "advance" and d[1] is False and d[2] == llm.FAIL_BENCH
    blip = llm._decide(llm.EmptyCompletion("x"), 3, True, {3})
    assert blip[2] == llm.BLIP_BENCH


# ── from test_streaming.py ──────────────────────────────────────────────────────────

# tests/test_streaming.py
# The streaming agent loop: tool calls arriving in fragments, text encoding,
# citation markers, and the size of what gets fed back into the context.
import pytest
import requests

import brain.llm as llm


@pytest.fixture
def agent(providers, monkeypatch, no_sleep):
    """The full streaming agent loop against the mock, with tools stubbed."""
    monkeypatch.setattr("brain.council.COUNCIL_MODE", "off")
    calls = []

    def fake_tool(name, args):
        calls.append((name, args))
        return f"[stub] {name} ran with {args}"
    monkeypatch.setattr(llm, "execute_tool", fake_tool)

    def run(prompt):
        events = list(llm.stream_final(prompt, [], interface="text"))
        text = "".join(p for k, p in events if k == "token")
        return text, [p for k, p in events if k == "meta"], calls
    return run


def test_fragmented_tool_call_is_reassembled(providers, agent):
    """Streamed tool calls arrive with the name in one chunk and the JSON
    arguments dribbled across several more, keyed by index."""
    best, _ = providers
    best.script = [("tool", "web_search", '{"query": "ISRO 2027 notification"}', 5),
                   ("text", "Very good, sir.")]
    text, tools, calls = agent("Look up the ISRO 2027 notification.")
    assert tools == ["web_search"]
    assert calls == [("web_search", {"query": "ISRO 2027 notification"})]
    assert text.strip() == "Very good, sir."


def test_utf8_survives_the_stream(providers, agent):
    """requests assumes ISO-8859-1 for text/* with no charset, and SSE never
    names one. Every em dash and rupee sign arrived as mojibake ('sir â target')."""
    best, _ = providers
    # Prove the hazard is real in this mock, so the test cannot pass vacuously.
    r = requests.post(best.base_url + "/chat/completions", json={"stream": True},
                      stream=True, timeout=10)
    assert r.encoding == "ISO-8859-1"
    r.close()
    best.script = [("text", "Cost — ₹500 … done, sir.")]
    text, _, _ = agent("price?")
    assert "—" in text and "₹" in text and "…" in text
    assert "â" not in text


def test_citation_markers_are_stripped_even_across_chunks():
    events = iter([("token", "Slope is 30 【1†L"), ("token", "1-L4】 MHz/us"),
                   ("meta", "web_search"), ("token", " per【2】 spec")])
    out = list(llm._strip_citations(events))
    text = "".join(p for k, p in out if k == "token")
    assert "【" not in text and "】" not in text
    assert ("meta", "web_search") in out


def test_strip_citation_markers_for_documents():
    """complete() bypassed the streaming filter, so 【1】 landed in a prepared
    work product sir was meant to read as a finished document."""
    assert llm.strip_citation_markers("A【1】 b【2†L3】 c") == "A b c"


def test_oversized_tool_results_are_truncated(providers, agent, monkeypatch):
    """Two default-size file reads pushed one turn past the per-request token
    ceiling (HTTP 413). Results fed back into context are capped, and the model
    is told so rather than left to assume it saw everything."""
    best, _ = providers
    monkeypatch.setattr(llm, "execute_tool", lambda n, a: "x" * (llm.TOOL_RESULT_MAX * 3))
    best.script = [("tool", "web_search", '{"query": "q"}', 1), ("text", "done")]
    agent("search for something")
    follow_up = best.requests[-1]["messages"]
    tool_msg = [m for m in follow_up if m.get("role") == "tool"][0]
    assert len(tool_msg["content"]) < llm.TOOL_RESULT_MAX + 400
    assert "Truncated" in tool_msg["content"]


# ── from test_textcalls.py ──────────────────────────────────────────────────────────

from brain import llm


def test_textual_tool_call_is_hidden_and_parsed():
    t = ("Sure.<tool_call>\n<function=list_dir>\n<parameter=path>\ndata/drafts\n"
         "</parameter>\n</function>\n</tool_call>")
    cut = llm._safe_cut(t)
    assert t[:cut] == "Sure."
    calls = llm._parse_text_calls(t[cut:])
    assert calls[0]["function"]["name"] == "list_dir"
    assert '"data/drafts"' in calls[0]["function"]["arguments"]


def test_partial_marker_is_withheld_but_plain_angle_brackets_pass():
    assert llm._safe_cut("hello <tool_") == len("hello ")
    assert llm._safe_cut("a < b") == len("a < b")


def test_blank_turn_gets_an_acknowledgement(monkeypatch):
    monkeypatch.setattr("brain.council.should_deliberate", lambda *a: False)
    monkeypatch.setattr(llm, "_agent_stream", lambda *a, **k: iter([("meta", "x")]))
    out = "".join(p for k, p in llm.stream_final("cancel it", []) if k == "token")
    assert out == "Done, sir."


def _fold(chunks):
    return "".join(p for k, p in llm._fold_tables(iter([("token", c) for c in chunks])))


def test_table_rows_become_bullets_and_prose_streams_through():
    out = _fold(["Here:\n| Task ", "| Min |\n|---|---|\n| #11 | 20 |\n", "Done."])
    assert out == "Here:\n• Task · Min\n• #11 · 20\nDone."


def test_text_without_tables_is_untouched():
    assert _fold(["a | b is fine", " here\n", "  indented"]) == "a | b is fine here\n  indented"


def test_forced_tools_route_the_asks_that_failed():
    from brain.toolsets import forced_tools
    assert forced_tools("take a screenshot of what I'm viewing")[0][0] == "analyse_screen"
    assert forced_tools("what is the value of the rupee today")[0][0] == "web_search"
    assert forced_tools("convert 50 euro to rupees")[0][0] == "web_search"
    assert forced_tools("dollar to rupee")[0][0] == "web_search"
    assert forced_tools("who won the IPL final")[0][0] == "web_search"
    assert forced_tools("what's the gold rate in Pune")[0][0] == "web_search"
    assert forced_tools("what's the latest news")[0][1]["query"] == "India top news today"
    assert forced_tools("tell me a joke, jarvis") == []
    assert forced_tools("hello jarvis") == []          # a greeting is just a greeting


def test_ordinary_asks_are_not_forced_through_a_tool():
    from brain.toolsets import forced_tools
    for ask in ("open chrome on my laptop", "is it worth learning rust",
                "remind me to pay the 50 dollars to Ravi", "clean the screen of my code"):
        assert forced_tools(ask) == [], ask


def test_triggers_match_word_starts_only():
    from brain.toolsets import select, CORE as CORE_TOOLS
    assert "summarize_folder" not in select("explain that circuit", [])
    assert "set_reminder" not in select("what is that", [])
    assert "set_reminder" in select("remind me at 5", [])
    assert "read_file" in select("look at config.py", [])
    assert select("good morning jarvis", []) == list(CORE_TOOLS)


def test_requests_fit_groq_by_shrinking_the_reply_allowance():
    brain = llm.Brain("groq", "openai/gpt-oss-120b")
    msgs = [{"role": "user", "content": "x" * 12000}]          # ~3,300 tokens
    body = llm._payload(msgs, None, True, brain, 3000)
    assert llm.estimate_tokens(body) + body["max_tokens"] <= 8000


def test_oversized_request_skips_groq_before_sending():
    import pytest
    brain = llm.Brain("groq", "openai/gpt-oss-120b")
    with pytest.raises(llm.RequestTooLarge):
        llm._payload([{"role": "user", "content": "x" * 30000}], None, True, brain, 3000)
    gem = llm.Brain("gemini", "gemini-flash-latest")
    assert llm._payload([{"role": "user", "content": "x" * 30000}], None, True, gem, 3000)


def test_history_is_trimmed_to_a_budget():
    hist = [{"role": "assistant" if i % 2 else "user", "content": "y" * 3000} for i in range(20)]
    msgs = llm._to_messages(hist, "hi", "text")
    assert sum(len(m["content"]) for m in msgs[1:-1]) <= llm.HISTORY_CHARS + 100
    assert msgs[-1] == {"role": "user", "content": "hi"}


def test_english_title_filter():
    from tools.youtube import _english
    assert _english("Laplace Transform | Lecture 1")
    assert not _english("लाप्लास ट्रांसफॉर्म")
    assert not _english("Signals in Tamil |")


def test_undelivered_reminder_stays_pending_until_a_device_connects(tmp_path, monkeypatch):
    import sqlite3
    from datetime import datetime, timedelta
    import tools.reminders as r
    db = tmp_path / "m.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE reminders (id INTEGER PRIMARY KEY, text TEXT, due_at TEXT, done INTEGER)")
    due = (datetime.now() - timedelta(minutes=5)).isoformat()
    c.execute("INSERT INTO reminders VALUES (1, 'call', ?, 0)", (due,))
    c.commit(); c.close()
    monkeypatch.setattr(r, "DB_PATH", str(db))
    monkeypatch.setattr(r, "_fire_listeners", [lambda text: False])
    r._fire(1, "call")                                  # nobody connected
    assert [x["id"] for x in r.take_overdue()] == [1]
    monkeypatch.setattr(r, "_fire_listeners", [lambda text: True])
    r._fire(1, "call")                                  # a device received it
    assert r.take_overdue() == []


# ── from test_figure_check.py ──────────────────────────────────────────────────────────

# Wipro quoted at ₹2,420 "from the Economic Times" while every page read showed ₹1,320.
import brain.llm as llm
from brain.llm import _unconfirmed
from brain.toolsets import forced_tools

PAGES = ("Google Finance: Figures on this page, in order: 1,320.00 · 6.60 · 0.51% · "
         "Open:: 1,295.00 · High:: 1,320.00 … xe.com 1 USD = 93.9879 INR … "
         "Gold 22K: ₹ 13,160 · 10 grams: ₹ 1,32,700 (08 Nov 2026)")


def test_figures_on_the_pages_pass():
    assert _unconfirmed("Wipro is at ₹1,320.00 (+0.51%) on Google Finance, opened 1,295.00.",
                        PAGES, "wipro share price") == []
    assert _unconfirmed("About ₹93.99 to the dollar (xe.com).", PAGES, "dollar to rupee") == []
    assert _unconfirmed("22K gold is ₹13,160 a gram, ₹1,32,700 for 10 grams, as of 08 Nov 2026.",
                        PAGES, "gold rate") == []


def test_a_remembered_figure_is_caught():
    assert _unconfirmed("Wipro trades at ₹2,420 per share (Economic Times).",
                        PAGES, "wipro share price") == ["2,420"]


def _fake_turn(monkeypatch, first, retry):
    def fake_agent(user_input, history, on_tool, interface, on_tool_result=None):
        on_tool_result("web_search", {}, PAGES)
        yield ("meta", "web_search")
        yield ("token", first)
    monkeypatch.setattr(llm, "_agent_stream", fake_agent)
    monkeypatch.setattr(llm, "complete", lambda *a, **k: retry)
    out = list(llm.stream_final("what is the price of one Wipro stock", [], interface="text"))
    return "".join(p for k, p in out if k == "token")


def test_wrong_figure_is_replaced_by_the_strict_retry(monkeypatch):
    text = _fake_turn(monkeypatch, "It is ₹2,420, sir.", "It is ₹1,320.00 on Google Finance, sir.")
    assert "1,320.00" in text and "2,420" not in text


def test_never_a_number_that_cannot_be_confirmed(monkeypatch):
    text = _fake_turn(monkeypatch, "It is ₹2,420, sir.", "Still ₹2,410, sir.")
    assert "couldn't confirm" in text and "2,4" not in text


def test_correct_answer_goes_through_untouched(monkeypatch):
    text = _fake_turn(monkeypatch, "Wipro is at ₹1,320.00 on Google Finance, sir.", "unused")
    assert text == "Wipro is at ₹1,320.00 on Google Finance, sir."


def test_share_price_asks_are_searched_first():
    for ask in ("What is the price of one Wipro stock?", "Wipro share price",
                "what is TCS trading at", "Infosys stock value today"):
        assert forced_tools(ask)[0][0] == "web_search", ask


def test_trending_is_indian_news():
    assert forced_tools("What's trending today?") == [
        ("news_search", {"query": "India top news today", "days": 2})]


# ── from test_plain_math.py ──────────────────────────────────────────────────────────

from brain.llm import _delatex, _plain_math


def _run(chunks):
    return "".join(p for k, p in _plain_math(("token", c) for c in chunks))


def test_inline_math_becomes_plain_text():
    s = r"gain \(-\dfrac{R_f}{R_{\text{in}}}\) with \(R_f = 10\,k\Omega\) on \(\pm15\,V\) rails"
    assert _delatex(s) == "gain -R_f/R_in with R_f = 10 kΩ on ±15 V rails"


def test_paths_and_prices_are_left_alone():
    s = r"Saved to D:\jarvis\tools\pictures.txt; it costs $5 and $10."
    assert _run([s]) == s


def test_span_split_across_chunks():
    chunks = ["Use \\", "(R_{in} = 1\\,k", "\\Omega\\) here\nnext ", "line"]
    assert _run(chunks) == "Use R_in = 1 kΩ here\nnext line"


def test_display_block_and_dollars():
    s = "Gain:\n\\[\nA_v = 1 + \\frac{R_f}{R_1}\n\\]\nand $V_{out}^{2}$ done"
    assert _run([s]) == "Gain:\nA_v = 1 + R_f/R_1\nand V_out^2 done"


def test_code_blocks_untouched():
    s = "```python\nprint(\"\\(x\\) costs $5\")\n```\nthen \\(x^{2}\\)"
    assert _run([s]) == "```python\nprint(\"\\(x\\) costs $5\")\n```\nthen x^2"


def test_plain_text_streams_without_waiting():
    events = list(_plain_math(iter([("token", "Hello, "), ("meta", "tool"), ("token", "sir.")])))
    assert events == [("token", "Hello, "), ("meta", "tool"), ("token", "sir.")]


# ── from test_no_double_answer.py ──────────────────────────────────────────────────────────

import brain.llm as llm

FIRST = ("You are viewing the J.A.R.V.I.S. desktop interface, showing a knowledge graph layout "
         "of your projects, notes and tags. No error messages appear; the microphone is muted.")
REPEAT = ("The screen displays the J.A.R.V.I.S. knowledge graph dashboard: a network of nodes for "
          "your projects, notes and tags. No error alerts are visible; the microphone is muted.")
NEW = "I have also saved that you prefer dark themes, sir."


def _turn(monkeypatch, second):
    hops = iter([
        [("text", FIRST), ("done", (FIRST, [{"id": "c1", "type": "function", "function": {
            "name": "remember_about_me", "arguments": '{"key":"x","value":"y"}'}}]))],
        [("text", second), ("done", (second, []))],
    ])
    monkeypatch.setattr(llm, "_stream_model", lambda *a, **k: iter(next(hops)))
    monkeypatch.setattr(llm, "execute_tool", lambda n, a: "saved")
    out = list(llm._agent_stream("what am I looking at", [], None, "text"))
    return "".join(p for k, p in out if k == "token")


def test_a_reworded_second_answer_is_dropped(monkeypatch):
    assert _turn(monkeypatch, REPEAT) == FIRST


def test_a_second_part_that_adds_something_is_kept(monkeypatch):
    text = _turn(monkeypatch, NEW)
    assert text.startswith(FIRST) and NEW in text


# ── from test_empty_after_tools.py ──────────────────────────────────────────────────────────

# Now it is asked once more, without tools, to answer from what the tools found.
import brain.llm as llm


def test_empty_reply_after_tools_gets_a_real_answer(monkeypatch):
    monkeypatch.setattr(llm, "execute_tool", lambda n, a: "USD/INR 88.4 on 8 Nov (RBI)")
    seen_tools = []

    def fake_stream(messages, with_tools, max_tokens=None):
        seen_tools.append(with_tools)
        if with_tools:                       # the hop after the forced search: silence
            yield ("done", ("", []))
        else:                                # the tool-less final answer
            yield ("text", "It is about 88.4 rupees to the dollar, sir.")
            yield ("done", ("It is about 88.4 rupees to the dollar, sir.", []))

    monkeypatch.setattr(llm, "_stream_model", fake_stream)
    out = list(llm.stream_final("what's the dollar to rupee rate today", [], interface="text"))
    text = "".join(p for k, p in out if k == "token")
    assert "88.4" in text and "Done, sir" not in text
    assert seen_tools[-1] is False


def test_plain_small_talk_still_ends_after_one_reply(monkeypatch):
    calls = []

    def fake_stream(messages, with_tools, max_tokens=None):
        calls.append(with_tools)
        yield ("text", "Very well, sir.")
        yield ("done", ("Very well, sir.", []))

    monkeypatch.setattr(llm, "_stream_model", fake_stream)
    out = list(llm.stream_final("tell me a joke", [], interface="text"))
    assert "".join(p for k, p in out if k == "token") == "Very well, sir."
    assert len(calls) == 1


# ── from test_research_summary.py ──────────────────────────────────────────────────────────

import time


def test_research_runs_in_background_and_reports(monkeypatch):
    import tools.research as r
    got = []
    monkeypatch.setattr(r, "_deliver", [lambda title, text: got.append((title, text))])
    monkeypatch.setattr(r, "_work", lambda topic: f"report on {topic}")
    out = r.start("best signals books")
    assert "background" in out and "Do not answer" in out
    for _ in range(50):
        if got:
            break
        time.sleep(0.05)
    assert got == [("Research: best signals books", "report on best signals books")]
    assert not r._running


def test_research_refuses_duplicates_and_floods(monkeypatch):
    import tools.research as r
    monkeypatch.setattr(r, "_running", {"x"})
    assert "already under way" in r.start("X")
    monkeypatch.setattr(r, "_running", {"a", "b"})
    assert "already running" in r.start("c")
    assert "No research topic" in r.start("  ")


def test_summary_rides_along_only_when_older_turns_exist(monkeypatch):
    from datetime import date
    from brain import llm, summary
    monkeypatch.setattr(summary, "_cache", {"key": "k", "text": "Sir chose blue.",
                                            "day": date.today().isoformat()})
    short = [{"role": "user", "content": "hi"}]
    assert "summary" not in llm._to_messages(short, "q", "text")[0]["content"]
    long = [{"role": "assistant" if i % 2 else "user", "content": "z" * 1100} for i in range(20)]
    assert "Sir chose blue." in llm._to_messages(long, "q", "text")[0]["content"]


def test_stale_day_summary_is_not_used(monkeypatch):
    from brain import summary
    monkeypatch.setattr(summary, "_cache", {"key": "k", "text": "old", "day": "2000-01-01"})
    assert summary.current([{"role": "user", "content": "x"}] * 8) == ""
