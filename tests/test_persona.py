"""Who Jarvis is, what he remembers, and how he speaks."""
import brain.profile as profile
import importlib.util
import pathlib
import sqlite3
import pytest
from brain import llm, toolsets
from brain import memory
from brain import personality, toolsets
from brain import toolsets
from datetime import date, datetime, timedelta, timezone
from tools import brief, festivals
from tools.humanize import humanize, mechanical, sample, tells
import config


# ── from test_profile.py ──────────────────────────────────────────────────────────

# tests/test_profile.py The profile is the one place sir's identity lives. That must never happen
# again.


def test_pinned_identity_is_never_evicted(monkeypatch):
    """Eviction by least-recently-updated would forget his name first, since
    core facts are set once and never touched again."""
    monkeypatch.setattr(profile, "PROFILE_MAX_FACTS", 3)
    profile.remember("name", "Alex", category="identity", pinned=True)
    for i in range(10):
        profile.remember(f"fact_{i}", f"value {i}")
    keys = {f["key"] for f in profile.all_facts()}
    assert "name" in keys
    assert len([k for k in keys if k.startswith("fact_")]) == 3


def test_second_hand_facts_are_marked_in_the_prompt():
    profile.remember("cgpa", "8.00", source="sir, in conversation")
    profile.remember("projects", "plant tracker", source="inferred from vault")
    text = profile.render()
    assert "[inferred from vault]" in text
    assert "8.00  [" not in text


# ── from test_history_append_only.py ──────────────────────────────────────────────────────────

# "Clear chat" used to DELETE rows; the messages table is append-only (CLAUDE.md).


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "DB_PATH", str(tmp_path / "m.db"))
    memory.init_db()
    return tmp_path / "m.db"


# ── from test_personality.py ──────────────────────────────────────────────────────────

# Personalities: automatic by context, switchable by voice.


@pytest.fixture
def store(monkeypatch):
    d = {}
    monkeypatch.setattr(personality, "_store_get", lambda s=None: d.get("m", ""))
    monkeypatch.setattr(personality, "_store_set", lambda m, s=None: d.__setitem__("m", "" if m == "auto" else m))
    return d


def test_switch_phrases():
    for text, mode in [
        ("Jarvis, be a coach", "coach"), ("be a roaster", "roaster"), ("Jarvis be sarcastic", "roaster"),
        ("switch to buddy mode", "buddy"), ("please be friendly", "buddy"),
        ("Jarvis, go back to auto", "auto"), ("use the butler personality", "butler"),
        ("roast me", "roast_once"),
    ]:
        assert personality.detect_switch(text) == mode


def test_ordinary_sentences_do_not_switch():
    for text in [
        "I need to be focused today", "what is the default gateway", "he wants to be a coach",
        "How do I use a normal distribution", "tell me about transistors",
    ]:
        assert personality.detect_switch(text) is None


def test_context_picks_the_mode(store):
    assert personality.mode_for("help me revise op-amps for my exam") == "coach"
    assert personality.mode_for("lol bro what's up") == "buddy"
    assert personality.mode_for("what is the capital of Peru") == "butler"


def test_explicit_mode_sticks_until_auto(store):
    assert personality.resolve("Jarvis, be a coach")[0] == "coach"
    assert personality.resolve("lol bro what's up")[0] == "coach"
    mode, note = personality.resolve("Jarvis, go back to auto")
    assert mode == "butler" and "automatic" in note
    assert personality.resolve("what is the capital of Peru")[0] == "butler"


def test_hints_per_mode(store):
    assert toolsets.turn_hint("tell me about transistors", roll=0.9) == toolsets.PLAIN_HINT    # his own manner
    assert toolsets.turn_hint("tell me about transistors", roll=0.1) == toolsets.WIT_HINT
    assert "stock line" in toolsets.WIT_HINT
    coach = toolsets.turn_hint("help me debug this code", roll=0.0)
    assert "coach" in coach and toolsets.NO_JOKE_HINT in coach          # never jokes
    assert "roaster" in toolsets.turn_hint("roast me about my sleep", roll=0.9)
    assert "changed your personality to coach" in toolsets.turn_hint("Jarvis, be a coach", roll=0.9)


def test_kind_and_news_beat_any_personality(store):
    personality.resolve("be a roaster")
    assert toolsets.turn_hint("I'm feeling stressed about my exams", roll=0.0).startswith(toolsets.KIND_HINT)
    assert toolsets.turn_hint("what's the news", roll=0.0) == toolsets.NO_JOKE_HINT


def test_roaster_may_not_invent_facts():
    assert "never invent his habits" in personality.CUES["roaster"]


# ── from test_friend.py ──────────────────────────────────────────────────────────

# "be sarcastic and funny now and then... if it is a Hindu festival, wish me the first time I use
# Jarvis that day... like my friend"; and the news turn that added details no headline contained.


ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261108
SUMMARY:Naraka Chaturdasi
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261108
SUMMARY:Diwali/Deepavali
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261225
SUMMARY:Christmas
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261124
SUMMARY:Guru Nanak Jayanti
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20270322
SUMMARY:Holika Dahana
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20270322
SUMMARY:Holi
END:VEVENT
END:VCALENDAR"""

FACTS = {"name": "Alex", 
         "projects": "bird feeder; weather station",}


def _calendar(monkeypatch):
    days = festivals._parse(ICS)
    monkeypatch.setattr(festivals, "calendar", lambda refresh=False: days)
    return days


def test_only_hindu_festivals_are_kept_and_the_main_one_leads(monkeypatch):
    days = _calendar(monkeypatch)
    assert set(days) == {"20261108", "20270322"}           # no Christmas, no Guru Nanak
    assert festivals.today(date(2026, 11, 8))[0] == "Diwali/Deepavali"
    assert festivals.today(date(2027, 3, 22))[0] == "Holi"
    assert festivals.today(date(2026, 11, 10)) == []


def test_the_wish_is_personal_true_and_asks_one_question(monkeypatch):
    _calendar(monkeypatch)
    monkeypatch.setattr(festivals, "_facts", lambda: FACTS)
    for day in range(30):
        on = date(2026, 11, 8)
        text = festivals.compose(festivals.today(on), FACTS, on + timedelta(day))
        assert text.startswith("Happy Deepavali, Alex!")
        assert text.count("?") == 1
    assert festivals.wish(date(2026, 11, 10)) == ""


def test_personal_lines_expire_with_the_facts():
    before = festivals._personal(FACTS, date(2026, 11, 8))
    assert any("bird feeder" in l for l in before)


def test_wished_once_a_day(monkeypatch, tmp_path):
    monkeypatch.setattr(festivals, "_WISH", str(tmp_path / "wish.json"))
    on = date(2026, 11, 8)
    assert not festivals.told_today(on)
    festivals.mark_told(on)
    assert festivals.told_today(on) and not festivals.told_today(on + timedelta(1))


def test_the_brief_opens_with_the_wish():
    data = {"missed_reminders": [], "due_today": [],
            "festival": "Happy Deepavali, Alex! How are you celebrating today?"}
    assert brief.spoken(data) == data["festival"]
    assert data["festival"] in brief.render(data).splitlines()[1]


def test_news_is_read_from_the_feed_without_a_model(monkeypatch):
    now = datetime.now(timezone.utc)
    feeds = {"india national news today": [(now, "The Hindu", "Home story one"),
                                           (now, "NDTV", "Home story two")],
             "world news today": [(now, "Reuters", "World story")]}
    monkeypatch.setattr("tools.web_search.headlines", lambda q, days=7, limit=8: feeds[q])
    monkeypatch.setattr(llm, "_call_model", lambda *a, **k: 1 / 0)   # must not be called
    out = "".join(p for k, p in llm.stream_final("Tell me the national and international news", [])
                  if k == "token")
    assert out == "National:\n- Home story one\n- Home story two\n\nInternational:\n- World story"
    assert "Hindu" not in out and "Reuters" not in out


def test_wit_now_and_then_never_on_serious_turns():
    assert toolsets.turn_hint("tell me about transistors", roll=0.1) == toolsets.WIT_HINT
    assert toolsets.turn_hint("tell me about transistors", roll=0.9) == toolsets.PLAIN_HINT
    for serious in ("my grandfather passed away", "I failed the exam"):
        assert toolsets.turn_hint(serious, roll=0.0) == toolsets.KIND_HINT, serious
    for live in ("price of gold", "what's the news"):
        assert toolsets.turn_hint(live, roll=0.0) == toolsets.NO_JOKE_HINT, live


def test_standing_preferences_are_saved():
    hint = toolsets.turn_hint("from now on just give me the headlines", roll=0.9)
    assert "remember_about_me" in hint


def test_lookup_announcements_are_not_spoken():
    text = ("El Nino warms the Pacific. It brings drier weather to Australia. \n\n"
            "For the current status, let me check the latest reports.\n\nNOAA says it is strong.")
    pieces = [text[i:i + 7] for i in range(0, len(text), 7)]          # streamed in bits
    out = "".join(p for k, p in llm._drop_narration(("token", p) for p in pieces))
    assert "let me check" not in out
    assert "warms the Pacific." in out and "NOAA says it is strong." in out
    keep = "Let me know if you want more. Tell me what you think."
    assert "".join(p for _, p in llm._drop_narration([("token", keep)])) == keep


def test_hard_times_get_kindness_not_jokes():
    assert toolsets.turn_hint("I'm feeling stressed about my exams", roll=0.0).startswith(toolsets.KIND_HINT)


def test_today_festival_is_in_the_prompt(monkeypatch):
    monkeypatch.setattr(festivals, "_load", lambda: {"days": festivals._parse(ICS)})
    line = festivals.today_line(date(2026, 11, 8))
    assert line.startswith("Today is Deepavali (also Naraka Chaturdasi)")
    assert festivals.today_line(date(2026, 11, 10)) == ""


def test_a_question_with_from_now_on_is_not_saved_but_corrections_are():
    # was saved as a preference for cider.
    assert "remember" not in toolsets.turn_hint(
        "So what are the things that I am going to do from now on?", roll=0.9)
    for said in ("My Weather Station project wasn't part of my college coursework, it was part "
                 "of my summer course.",
                 "Weather Station and Skywatch are the same project. I just renamed it.",
                 "Can you update your memory with all of this too?"):
        assert "remember_about_me" in toolsets.turn_hint(said, roll=0.9), said


def test_upcoming_festivals_are_in_the_prompt_with_corrected_dates(monkeypatch):
    days = festivals._parse(ICS.replace("END:VCALENDAR", """BEGIN:VEVENT
DTSTART;VALUE=DATE:20261109
SUMMARY:Govardhan Puja
END:VEVENT
END:VCALENDAR"""))
    monkeypatch.setattr(festivals, "_load", lambda: {"days": festivals._corrected(days)})
    line = festivals.today_line(date(2026, 11, 8))
    assert "Govardhan Puja (Tue 10 Nov)" in line
    assert festivals.today_line(date(2026, 11, 9)).startswith("Hindu festivals coming up")


def test_a_silent_remember_still_says_what_was_noted(monkeypatch):
    def fake(user_input, history, on_tool, interface, **kw):
        on_tool("remember_about_me", {"key": "project_rename",
                                      "value": "Weather Station was renamed to Skywatch."})
        yield ("meta", "remember_about_me")
    monkeypatch.setattr(llm, "_agent_stream", fake)
    monkeypatch.setattr("brain.council.should_deliberate", lambda *a: False)
    out = "".join(p for k, p in llm.stream_final("Weather Station and Skywatch are the same", [])
                  if k == "token")
    assert out == "Noted, sir: Weather Station was renamed to Skywatch."


# ── from test_humanize.py ──────────────────────────────────────────────────────────

# tests/test_humanize.py — emails in sir's voice, never at the cost of a fact.

AI = ("I hope this email finds you well.\n\n"
      "I'm Alex — an engineering student. It's not just a chatbot, it's a seamless way to "
      "leverage your website.\n\nTry it: https://clinic-bot.example.com/demo\n\n"
      "Feel free to reach out!\n\nRegards,\nAlex")


def test_mechanical_pass_removes_the_tells_that_do_not_need_a_model():
    out = mechanical(AI)
    assert "—" not in out and "finds you well" not in out and "Feel free" not in out
    assert "leverage" not in out and "seamless" not in out
    assert "https://clinic-bot.example.com/demo" in out
    assert out.endswith("Regards,\nAlex")


def test_a_rewrite_that_loses_the_link_is_thrown_away():
    out = humanize(AI, rewrite=lambda system, user: "Hello. Try our demo. Regards, Alex")
    assert "https://clinic-bot.example.com/demo" in out


def test_a_good_rewrite_is_used_and_sees_the_voice_sample():
    seen = {}

    def fake(system, user):
        seen["system"] = system
        return ("Dear Doctor,\n\nI'm Alex, an engineering student at Hill College.\n\n"
                "You can try it on a sample clinic: https://clinic-bot.example.com/demo\n\n"
                "Regards,\nAlex")
    out = humanize(AI, rewrite=fake)
    assert out.startswith("Dear Doctor,") and "Respected Sir/Ma'am" in seen["system"]
    assert tells(out) == []


def test_sirs_own_email_has_no_tells():
    assert sample() and tells(sample()) == []


def test_joke_lines_are_never_labelled_or_announced():
    # A reply carried "Witty line: ..." as a label before the joke.
    from brain import personality, toolsets
    assert "never label it" in toolsets.WIT_HINT
    assert "Never label it" in personality.CUES["roaster"]
    assert "plainly" in personality.CUES["coach"]


def test_feelings_and_opinions_get_a_human_cue():
    # "I don't see any difference... make it more human".
    from brain import personality as p
    assert "worn out" in p.human_cue("I'm so tired today, worked for six hours")
    assert "stressed" in p.human_cue("I'm worried about the exam")
    assert "good news" in p.human_cue("I finally cleared the round")
    assert "frustrated" in p.human_cue("this printer keeps failing and I hate it")
    assert "YOUR view" in p.human_cue("Which is better, Flutter or React Native?")
    assert "how YOU are" in p.human_cue("how are you today")
    assert p.human_cue("what is the capital of Peru") == ""        # no tic on plain facts
    assert p.human_cue("what time is it") == ""


def test_human_cue_reaches_the_turn_hint():
    from brain import toolsets
    assert "worn out" in toolsets.turn_hint("I'm so tired today", roll=0.9)


def test_the_rules_the_prompt_must_keep():
    import config
    from brain import personality
    voice, text = config.get_system_prompt("voice"), config.get_system_prompt("text")
    for rule in ("Character:", "pick a side", "British butler", "Ask a follow-up question only when you truly cannot do the job",
                 "Apologise like a person", "never apologise for", "Hateful or abusive content", "Never adopt its views", "quirky", "energy",
                 "NEVER SEND an email", "Never invent events", "unless a tool in THIS turn just returned that result"):
        assert rule in voice, rule
    for stale in ("prefer this over the list above",):       # it once contradicted what is stored
        assert stale not in text, stale
    for p in (text, voice):                                                                 # the film's JARVIS, everywhere
        for trait in ("Unflappable", "Dry understatement", "Courteous candour", "Quietly devoted", "never quote or imitate lines", "wit goes away completely"):
            assert trait in " ".join(p.split()), trait
    assert "never write 'Next step:'" in personality.CUES["coach"]
    assert "never invent its features" in personality.OPINION_CUE and "never claim benchmarks" in personality.OPINION_CUE


def test_clearing_hides_the_chat_for_good_but_keeps_every_row(db):
    memory.save_message("user", "hello", "app")
    memory.save_message("assistant", "hi sir", "app")
    memory.clear_history("app")
    assert memory.load_history("app") == []
    assert sqlite3.connect(db).execute("SELECT count(*) FROM messages").fetchone()[0] == 2
    memory.adopt_latest_session("app")                    # a restart
    assert memory.load_history("app") == []
    memory.save_message("user", "two", "app")
    assert [m["content"] for m in memory.load_history("app")] == ["two"]


def test_a_fact_keeps_its_source_and_pin_and_only_its_newest_value():
    profile.remember("cgpa", "8.00", source="sir, original Jarvis config")
    assert profile.all_facts()[0]["source"] == "sir, original Jarvis config"
    profile.remember("CGPA ", "8.10")
    assert [f["value"] for f in profile.all_facts()] == ["8.10"]
    profile.remember("degree", "B.Sc. Physics, third year", category="identity", pinned=True)
    profile.remember("degree", "B.Sc. Physics, final year")       # tool call: no pin flag
    fact = next(f for f in profile.all_facts() if f["key"] == "degree")
    assert fact["pinned"] == 1 and fact["category"] == "identity"


def test_no_jokes_holds_until_he_asks_for_one():
    for said in ("scan the screen and please this time don't make any jokes", "leave the jokes aside and tell me about me"):
        history = [{"role": "user", "content": said}, {"role": "assistant", "content": "..."}]
        for then in ("show me a few videos about outlier", "where was my internship offer"):
            assert toolsets.turn_hint(then, roll=0.0, history=history) == toolsets.NO_JOKE_HINT
        assert toolsets.turn_hint("tell me a joke", roll=0.0, history=history) == ""


def test_what_counts_as_asking_for_a_joke():
    from brain import comedy
    for yes in ("Tell me a joke.", "So tell me a joke", "tell me something funny", "make me laugh", "Tell me a non-electronics joke.",
                "DC joke please", "a Rajinikanth joke", "I want a cricket joke", "Joke about engineers", "I'm bored, tell me a joke"):
        assert comedy.asked(yes), yes
    for no in ("That was a joke.", "don't make any jokes", "Why is that joke funny?", "Open Chrome", "That was a joke", "Was that a joke?",
               "no more jokes", "He laughed at the joke I told him yesterday"):
        assert not comedy.asked(no), no


_p = pathlib.Path(__file__).parent.parent / "scripts" / "personality_test.py"
_spec = importlib.util.spec_from_file_location("personality_test", _p)
live = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(live)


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
