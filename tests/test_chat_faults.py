import time

import pytest


@pytest.mark.parametrize("said", ["Thank you.", "Thanks to Javis.", "okay thanks Jarvis", "Thank you so much, Jarvis!"])
def test_thanks_gets_a_short_courtesy_and_no_model(said):
    from brain import fastpath, heard
    a, b = (fastpath.handle(heard.fix(said)) for _ in range(2))
    assert a and a[1] is None and len(a[0]) < 30 and a != b


@pytest.mark.parametrize("said", ["Thanks, now open Chrome and play a song", "thank you note for my professor"])
def test_thanks_with_a_request_still_goes_on(said):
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


def test_misheard_names():
    from brain.heard import fix
    assert fix("difference between USB32 and STM32?") == "difference between ESP32 and STM32?"
    assert fix("buy a USB 32 GB drive") == "buy a USB 32 GB drive"
    assert "Claude Code" in fix("a prompt that I can paste to cloud port")


def test_hints_for_the_turns_that_went_wrong():
    from brain import toolsets as t
    assert t.turn_hint("Make that shorter").startswith(t.SHORTER_HINT)
    assert t.turn_hint("So what are my preferences for working together?").startswith(t.MY_PREFS_HINT)
    assert t.turn_hint("I slept well, thanks.").startswith(t.SMALL_TALK_HINT)
    assert t.turn_hint("Update my resume with this").startswith(t.RESUME_HINT)
    assert t.forced_tools("You have seen my current resume, right?")[0][0] == "search_brain"
    for _ in range(60):
        assert t.WIT_HINT not in t.turn_hint("Give me an example")


def test_the_prompt_does_not_teach_a_wrong_fact():
    import config
    assert "TensorFlow" not in config.get_system_prompt("app")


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


def test_any_news_channel_is_not_an_app_name():
    from brain import fastpath
    assert fastpath.handle("Open any news channel.") is None


def test_asked_to_search_the_web_he_searches():
    from brain.toolsets import forced_tools
    for said, query in (("Search the web: which is better for a beginner, KiCad or Altium?", "which is better for a beginner, KiCad or Altium"),
                        ("Jarvis, google the best soldering iron under 3000", "the best soldering iron under 3000")):
        assert forced_tools(said) == [("web_search", {"query": query})]
    assert forced_tools("Look up my notes on filters") == []           # his own files, perhaps
    assert forced_tools("open google") == [] and forced_tools("google") == []


def test_the_summary_rule_comes_last_and_only_when_there_is_one(monkeypatch):
    from tools import web_search as ws
    monkeypatch.setattr(ws, "_summary", "")
    assert ws.summary_rule() == ""
    monkeypatch.setattr(ws, "_summary", "Apollo 8 orbited the Moon in 1968.")
    assert "Apollo 8" in ws.summary_rule() and "same main point first" in ws.summary_rule()


def test_he_closes_exactly_his_own_tabs_even_after_a_restart(monkeypatch):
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


@pytest.mark.parametrize("tex, plain", [
    (r"\(X\sim\text{Bin}(n,p)\)", "X ~ Bin(n,p)"),
    (r"\(P(X=k)=\binom{n}{k}p^k(1-p)^{n-k}\)", "P(X=k)=C(n,k) p^k(1-p)^(n-k)"),
    (r"\(m!\approx\sqrt{2\pi m}\,\Bigl(\frac{m}{e}\Bigr)^m\)", "m!≈√(2π m) (m/e)^m"),
    (r"\(P\bigl(X=k\bigr)\)", "P(X=k)"),
    (r"\(Z \xrightarrow{d} N(0,1)\)", "Z →(d) N(0,1)"),
    (r"\(\mathcal{L}\{f(t)\}=\int_0^{\infty} f(t)e^{-st}\,dt\)", "L(f(t))=∫_0^∞ f(t)e^(-st) dt"),
    (r"\(\left\{ x \right\}\)", "( x )"),
])
def test_maths_reads_as_plain_text(tex, plain):
    """The Laplace answer said "XsimBin(n,p)", "binomnkp^k" and "Bigl(m/eBigr)^m"."""
    from brain.llm import _delatex
    assert _delatex(tex) == plain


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


@pytest.mark.parametrize("said, action", [
    ("Pass the music.", "pause"), ("Pause the music", "pause"), ("pause", "pause"), ("Jarvis, please pause it", "pause"),
    ("You did not pause the music.", "pause"), ("The music is still playing", "pause"), ("stop the song", "pause"),
    ("Resume the music", "resume"), ("play the music", "resume"), ("skip this song", "next"), ("play the next song", "next"),
    ("What song is this?", "status"), ("What's playing?", "status"),
    ("Pause the video", "pause"), ("resume the video", "resume"), ("skip this video", "next"), ("next video please", "next"),
    ("play the next video", "next"), ("skip ahead 30 seconds", "seek"), ("rewind the video by ten seconds", "seek"),
    ("go to the next page", None), ("skip the next question", None), ("go back a page", None), ("wait 10 seconds", None),
    ("Play Yesterday", None), ("stop", None), ("pass me the notes", None), ("Close the website", None),
    ("open my resume", None), ("how do I pause a thread in Python", None), ("skip the introduction", None),
])
def test_music_controls_are_understood(said, action):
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
