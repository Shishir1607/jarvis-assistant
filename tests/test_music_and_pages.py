"""songs play on YouTube Music, and a search shows Google and asks which page to open."""
import time

import pytest

from brain import llm, toolsets
from tools import music, web_search as ws


@pytest.mark.parametrize("said,want", [
    ("Play the first song you can see on my screen in YouTube music.", ("screen", 1)),
    ("play the third song on the screen in YouTube music", ("screen", 3)),
    ("Play the second song on YouTube Music", ("screen", 2)),
    ("Can you play Yesterday by The Beatles on YouTube Music?", ("song", "Yesterday by The Beatles")),
    ("Hey Jarvis, play Moonlight Sonata for me", ("song", "Moonlight Sonata")),
    ("Play some music.", None), ("Can you play it?", None), ("play a video about whales", None),
    ("play Yesterday on YouTube", None), ("What role does a capacitor play?", None),
    ("play something upbeat like The Beatles", None)])
def test_which_requests_are_a_song(said, want):
    assert music.wanted(said) == want


def test_a_song_opens_on_youtube_music_never_youtube(monkeypatch):
    opened = []
    monkeypatch.setattr(music, "_find", lambda q: ("MUIzn5TAkXE", 'One Name (From "A Film")'))
    monkeypatch.setattr(music, "song_on_screen", lambda n: "One Name Famous")
    monkeypatch.setattr("tools.files.open_url", lambda u: opened.append(u) or "ok")
    out = "".join(p for k, p in llm.stream_final("Play the first song you see on my screen", []) if k == "token")
    assert opened == ["https://music.youtube.com/watch?v=MUIzn5TAkXE"]
    assert out == 'Playing One Name (From "A Film") on YouTube Music, sir.'


def test_a_song_that_was_not_found_is_not_claimed(monkeypatch):
    monkeypatch.setattr(music, "_find", lambda q: None)
    monkeypatch.setattr("tools.files.open_url", lambda u: 1 / 0)
    assert music.reply("song", "zzz") == "I couldn't find zzz on YouTube Music, sir."


def test_the_model_can_play_music_too():
    names = [t if isinstance(t, str) else t.get("name") for t in toolsets.select("Can you play it?")]
    assert "play_music" in names


def test_the_song_is_read_off_the_screen(monkeypatch):
    monkeypatch.setattr("tools.screen.read_screen", lambda q: "SONG: One Name | Famous Singer")
    assert music.song_on_screen(1) == "One Name Famous Singer"
    monkeypatch.setattr("tools.screen.read_screen", lambda q: "SONG: none")
    assert music.song_on_screen(1) == ""


@pytest.fixture
def offered():
    ws.CHOICES.update(at=time.time(), pages=[("Al Jazeera", "https://aljazeera.com/a", "UN chief"),
                                             ("UN News", "https://news.un.org/b", "Pollard")])


@pytest.mark.parametrize("said,offer,want", [
    ("The second one", True, 1), ("Open Al Jazeera", True, 0), ("yes please", True, 0), ("UN News", True, 1),
    ("open the second link", False, 1), ("Yes", False, None), ("Al Jazeera", False, None),
    ("What is the second law?", True, None), ("no thanks", True, None), ("Open YouTube Music", True, None),
    ("first", False, None), ("the third one", True, None)])
def test_which_page_he_chose(offered, said, offer, want):
    got = ws.pick(said, offer)
    assert got == (None if want is None else ws.CHOICES["pages"][want])


def test_choosing_a_page_opens_it(offered, monkeypatch):
    opened = []
    monkeypatch.setattr(ws, "_show", lambda u, t: opened.append(u) or True)
    hist = [{"role": "assistant", "content": "Long answer. Shall I open Al Jazeera or UN News?"}]
    out = "".join(p for k, p in llm.stream_final("the second one", hist) if k == "token")
    assert opened == ["https://news.un.org/b"] and out == "Opening UN News, sir."


def test_the_offer_comes_after_topics_not_plain_figures(offered):
    long = "Catherine Pollard takes over as interim chief. " * 5
    assert llm._offer_pages("tell me more about the UN chief", long).endswith("Shall I open Al Jazeera or UN News?")
    assert llm._offer_pages("what is the sunset time in Pune", long) == ""
    assert llm._offer_pages("dollar rate", long) == ""
    assert llm._offer_pages("tell me more", "Short.") == ""


def test_site_names_read_well():
    assert ws.site_name("https://www.aljazeera.com/x", "UN names chief | Al Jazeera") == "Al Jazeera"
    assert ws.site_name("https://en.wikipedia.org/wiki/X", "X - Wikipedia") == "Wikipedia"
    assert ws.site_name("https://www.bbc.co.uk/news", "Story") == "BBC"
    assert ws.site_name("https://sites.google.com/view/x", "Goyen") == "Google Sites"
    assert ws.site_name("https://averylongexamplewebsite.com/a", "Goyen") == "averylongexamplewebsite.com"


def test_he_is_never_told_to_recite_the_profile():
    assert "Never list facts about him" in toolsets.PLAIN_HINT and "State only what you know" not in toolsets.PLAIN_HINT
    assert "fenced code block" in toolsets.turn_hint("Write a counter module, code only")
