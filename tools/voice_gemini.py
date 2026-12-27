# tools/voice_gemini.py: OPTIONAL Gemini voice for normal replies (JARVIS_VOICE_ENGINE=gemini).
#
# OFF by default. Jarvis speaks with the normal edge-tts voice instead. Kept for a paid key.
#
# So: two calls at a time, a short retry on 429, and repeated lines are remembered.
# gemini-3.8-flash-lite-tts follows the accent instruction without reading it aloud;
# gemini-3.8-flash-tts READ THE INSTRUCTION OUT, so do not switch.
import io
import os
import re
import threading
import time

VOICE = os.getenv("JARVIS_GEMINI_VOICE", "Charon")
MODEL = os.getenv("JARVIS_GEMINI_TTS_MODEL", "gemini-3.8-flash-lite-tts")
ENGINE = os.getenv("JARVIS_VOICE_ENGINE", "edge").strip().lower()      # "gemini" to opt in
STYLE = "Say in a calm, refined British accent: "
RATE = 24000

_gate = threading.Semaphore(2)
_client = None
_down_until = 0.0                  # after a hard failure, skip Gemini for a while
_cache: dict = {}                  # text -> pcm, newest last
_CACHE_MAX = 40


def enabled() -> bool:
    return ENGINE == "gemini" and bool(os.getenv("GEMINI_API_KEY", ""))


def ready() -> bool:
    return enabled() and time.monotonic() >= _down_until


def clean(text: str) -> str:
    text = re.sub(r"[*#`_]+", "", text or "")
    return re.sub(r"\s+", " ", text).strip()


def _get_client():
    global _client
    if _client is None:
        from google import genai
        _client = genai.Client(api_key=os.getenv("GEMINI_API_KEY", ""))
    return _client


def pcm(text: str, stop: threading.Event | None = None):
    """24 kHz mono PCM16 of the line in Jarvis's voice, or None (quota, network)."""
    global _down_until
    text = clean(text)
    if not text or not ready():
        return None
    hit = _cache.get(text)
    if hit is not None:
        return hit
    from google.genai import types
    cfg = types.GenerateContentConfig(
        response_modalities=["AUDIO"],
        speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICE))))
    with _gate:
        for attempt in range(3):
            if stop is not None and stop.is_set():
                return None
            try:
                r = _get_client().models.generate_content(
                    model=MODEL, contents=STYLE + text, config=cfg)
                parts = r.candidates[0].content.parts if r.candidates else []
                data = next((p.inline_data.data for p in parts if p.inline_data), None)
                if not data:
                    raise RuntimeError("no audio returned")
                _cache[text] = data
                while len(_cache) > _CACHE_MAX:
                    _cache.pop(next(iter(_cache)))
                return data
            except Exception as e:
                msg = str(e)
                if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                    wait = 1.5 * (attempt + 1)
                    m = re.search(r"retry in ([\d.]+)s", msg)
                    if m:
                        wait = min(float(m.group(1)), 6.0)
                    if attempt < 2:
                        time.sleep(wait)
                        continue
                    _down_until = time.monotonic() + 60      # quota spent: rest a minute
                print(f"[Jarvis] voice: Gemini speech failed ({type(e).__name__}); stand-in voice")
                return None
    return None


def mp3(text: str):
    """The line as mp3 bytes (what /api/speak serves), or None."""
    data = pcm(text)
    return pcm_to_mp3(data) if data else None


def pcm_to_mp3(data: bytes) -> bytes:
    import av
    import numpy as np
    out = io.BytesIO()
    box = av.open(out, "w", format="mp3")
    stream = box.add_stream("libmp3lame", rate=RATE)
    stream.layout = "mono"
    frame = av.AudioFrame.from_ndarray(
        np.frombuffer(data, dtype="<i2").reshape(1, -1), format="s16", layout="mono")
    frame.sample_rate = RATE
    for pkt in stream.encode(frame):
        box.mux(pkt)
    for pkt in stream.encode(None):
        box.mux(pkt)
    box.close()
    return out.getvalue()
