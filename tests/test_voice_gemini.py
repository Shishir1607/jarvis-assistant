"""Gemini's own voice (tools/voice_gemini.py): opt-in, retried on 429, with a stand-in."""
import threading
import types

import pytest

from tools import voice_gemini as vg


@pytest.fixture
def _vg_fresh(monkeypatch):
    monkeypatch.setattr(vg, "ENGINE", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(vg, "_down_until", 0.0)
    vg._cache.clear()
    monkeypatch.setattr(vg.time, "sleep", lambda s: None)


class FakeModels:
    def __init__(self, outcomes):
        self.outcomes, self.calls = list(outcomes), []

    def generate_content(self, model, contents, config):
        self.calls.append((model, contents))
        o = self.outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        part = types.SimpleNamespace(inline_data=types.SimpleNamespace(data=o))
        return types.SimpleNamespace(candidates=[types.SimpleNamespace(
            content=types.SimpleNamespace(parts=[part]))])


def use(monkeypatch, outcomes):
    models = FakeModels(outcomes)
    monkeypatch.setattr(vg, "_get_client", lambda: types.SimpleNamespace(models=models))
    return models


@pytest.mark.usefixtures('_vg_fresh')
def test_speaks_with_the_lite_model_and_the_accent_instruction(monkeypatch):
    m = use(monkeypatch, [b"\x00\x01" * 100])
    assert vg.pcm("Good evening, sir.") == b"\x00\x01" * 100
    model, contents = m.calls[0]
    assert model == "gemini-3.8-flash-lite-tts"          # the non-lite model read the instruction aloud
    assert contents == "Say in a calm, refined British accent: Good evening, sir."


@pytest.mark.usefixtures('_vg_fresh')
def test_a_429_is_retried_then_succeeds(monkeypatch):
    m = use(monkeypatch, [RuntimeError("429 RESOURCE_EXHAUSTED"), b"\x00\x00" * 10])
    assert vg.pcm("Hello there.") is not None and len(m.calls) == 2


@pytest.mark.usefixtures('_vg_fresh')
def test_quota_spent_rests_for_a_minute_and_returns_none(monkeypatch):
    use(monkeypatch, [RuntimeError("429 RESOURCE_EXHAUSTED")] * 3)
    assert vg.pcm("Hello again.") is None
    assert not vg.ready()                                  # callers use the stand-in voice


@pytest.mark.usefixtures('_vg_fresh')
def test_repeated_lines_are_not_synthesised_twice(monkeypatch):
    m = use(monkeypatch, [b"\x00\x00" * 10])
    vg.pcm("Done, sir.")
    vg.pcm("Done, sir.")
    assert len(m.calls) == 1


@pytest.mark.usefixtures('_vg_fresh')
def test_stop_flag_skips_the_call(monkeypatch):
    m = use(monkeypatch, [b"\x00\x00"])
    flag = threading.Event()
    flag.set()
    assert vg.pcm("Skip me.", flag) is None and not m.calls


@pytest.mark.usefixtures('_vg_fresh')
def test_pcm_becomes_an_mp3():
    pcm = b"\x00\x10" * 24000                              # one second
    mp3 = vg.pcm_to_mp3(pcm)
    assert mp3[:3] == b"ID3" or mp3[0] == 0xFF
    assert 1000 < len(mp3) < len(pcm)


@pytest.mark.usefixtures('_vg_fresh')
def test_disabled_without_a_key_or_when_switched_off(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "")
    assert not vg.enabled()
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(vg, "ENGINE", "edge")
    assert not vg.enabled() and vg.pcm("hi") is None
