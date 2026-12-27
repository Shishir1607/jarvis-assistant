"""Word and PowerPoint making, and the limits enforced in code (tools/office.py)."""
import json

import pytest

from tools import office

DECK = {"title": "Volcano basics", "subtitle": "A short tour", "slides": [
    {"title": "Chirps measure range", "points": ["One", "Two"], "notes": "Say this."},
    {"title": "Doppler shows speed", "points": ["[to fill in: your test speed]"], "notes": ""}]}
DOC = {"title": "Lab report", "sections": [{"heading": "Aim", "paragraphs": ["To test."], "bullets": ["a"]}]}


@pytest.fixture(autouse=True)
def _folder(tmp_path, monkeypatch):
    monkeypatch.setattr(office, "OUT_DIR", str(tmp_path / "out"))
    yield tmp_path / "out"
    office.note_turn("")


def _writer(monkeypatch, plan):
    from brain import llm
    monkeypatch.setattr(llm, "complete", lambda *a, **k: "Here:\n" + json.dumps(plan))


def test_a_deck_and_a_document_are_made_and_never_overwritten(monkeypatch, _folder):
    from docx import Document
    from pptx import Presentation
    office.note_turn("make me a presentation on volcanoes")
    _writer(monkeypatch, DECK)
    out = office.create_presentation("volcanoes")
    assert out.startswith("MADE") and "1 places are marked [to fill in]" in out
    office.create_presentation("volcanoes")
    assert {p.name for p in _folder.iterdir()} == {"Volcano basics.pptx", "Volcano basics (2).pptx"}
    p = Presentation(str(_folder / "Volcano basics.pptx"))
    assert len(p.slides) == 3 and p.slides[1].shapes.title.text == "Chirps measure range"
    assert p.slides[1].notes_slide.notes_text_frame.text == "Say this."
    office.note_turn("write a report as a word document")
    _writer(monkeypatch, DOC)
    assert office.create_document("lab").startswith("MADE")
    assert "To test." in [x.text for x in Document(str(_folder / "Lab report.docx")).paragraphs]


def test_nothing_is_made_unless_his_own_words_ask(monkeypatch, _folder):
    _writer(monkeypatch, DECK)
    office.note_turn("what does this web page say?")
    assert office.create_presentation("volcanoes").startswith("NOT MADE")
    assert office.create_document("volcanoes").startswith("NOT MADE")
    assert office.open_slide_maker("gamma").startswith("NOT OPENED")
    assert not _folder.exists()


@pytest.mark.parametrize("private", ["my card is 4111 1111 1111 1111", "Aadhaar 4821 7730 1192",
                                     "PAN ABCDE1234F", "the password is hunter2222",
                                     "gsk_abcdefghijklmnopqrstuvwxyz123456"])
def test_private_numbers_and_keys_are_refused(monkeypatch, _folder, private):
    _writer(monkeypatch, DOC)
    office.note_turn("make a word document")
    out = office.create_document("notes", private)
    assert out.startswith("NOT MADE") and private not in out and not _folder.exists()


@pytest.mark.parametrize("title", ["..\\..\\Windows\\evil", "/etc/passwd", "C:\\x\\y", "nul", "...", ""])
def test_a_title_can_never_escape_the_folder(title, _folder):
    import os
    assert os.path.dirname(office._new_path(title, ".docx")) == str(_folder)


def test_only_listed_sites_are_opened_and_nothing_is_sent(monkeypatch):
    urls = []
    monkeypatch.setattr("tools.files.open_url", lambda u: urls.append(u) or "ok")
    office.note_turn("open an AI tool to make a presentation")
    office.open_slide_maker("https://evil.example/steal?x=secret")
    office.open_slide_maker("canva")
    assert urls == ["https://gamma.app/create", "https://www.canva.com/presentations/"]


def test_the_tools_are_offered_when_asked_for():
    from brain import toolsets
    names = toolsets.select("Make me a PPT on black holes", [])
    assert "create_presentation" in names and "create_document" in names
    assert "create_presentation" not in toolsets.select("good morning", [])
