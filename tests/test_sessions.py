"""Faults found in daily use."""
from datetime import datetime, timedelta

import pytest

from brain import heard, llm, toolsets
from brain.tiers import classify
from tools import reminders

NOW = datetime(2026, 12, 24, 8, 54, 10)


@pytest.mark.parametrize("said, want", [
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
])
def test_reminder_times(said, want):
    got = reminders._parse_time(said, NOW)
    assert got and got.strftime("%Y-%m-%d %H:%M") == want, (said, got)


@pytest.mark.parametrize("said", ["tomorrow", "tomorrow morning", "soon", "", "at 8 am today"])
def test_no_clear_time_is_asked_about_never_guessed(said):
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
