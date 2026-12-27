# tools/voice_pocket.py Jarvis's own voice:
#
# The model takes ~20 s to load, so it loads in the background at server start;
# until it is ready (or if it fails) callers get None and fall back to edge-tts.
# With the voice prompt cached it runs ~2.5x faster than real time on this
# laptop, first audio in ~0.15 s.
#
# -35 dBFS against -22 for edge-tts and -16 for Gemini — measured), and in Live mode the text showed
# before the voice, because each sentence had to arrive in full before it could be spoken. The code
# stays: JARVIS_VOICE=stuart_bell (or any Pocket preset) turns it on.
import io
import os
import re
import threading

VOICE = os.getenv("JARVIS_VOICE", "edge").strip()
RATE = 24000

_model = None
_state = None
_lock = threading.Lock()          # one generation at a time: the model is not re-entrant
_loading = False
_error = ""


def enabled() -> bool:
    return VOICE.lower() not in ("", "edge", "off")


def ready() -> bool:
    return _state is not None


def status() -> str:
    if not enabled():
        return "edge-tts (Pocket TTS switched off)"
    if ready():
        return f"Pocket TTS, voice {VOICE}"
    return f"Pocket TTS failed: {_error}" if _error else "Pocket TTS loading"


def _load():
    global _model, _state, _error, _loading
    try:
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        import torch
        from pocket_tts import TTSModel
        torch.set_num_threads(min(6, os.cpu_count() or 4))
        m = TTSModel.load_model()
        st = m.get_state_for_audio_prompt(VOICE)
        with _lock:
            m.generate_audio(st, "Ready.")           # first run compiles kernels
        _model, _state = m, st
        print(f"[Jarvis] voice: Pocket TTS ready ({VOICE})")
    except Exception as e:
        _error = f"{type(e).__name__}: {e}"[:200]
        print(f"[Jarvis] voice: Pocket TTS unavailable, using edge-tts ({_error})")
    finally:
        _loading = False


def warm() -> None:
    """Start loading in the background. Safe to call more than once."""
    global _loading
    if not enabled() or ready() or _loading:
        return
    _loading = True
    threading.Thread(target=_load, daemon=True, name="pocket-tts").start()


def clean(text: str) -> str:
    """What the voice should say: no markdown, no URLs, no emoji."""
    t = re.sub(r"https?://\S+", "", text or "")
    t = re.sub(r"[*#`_>|\[\]]", "", t)
    t = re.sub(r"[^\w\s.,!?;:'\"()%&/+\-–—₹$°@]", "", t)
    return re.sub(r"\s+", " ", t).strip()


def _to_pcm16(tensor) -> bytes:
    import numpy as np
    a = tensor.detach().cpu().numpy().reshape(-1)
    return (np.clip(a, -1.0, 1.0) * 32767).astype("<i2").tobytes()


def stream_pcm16(text: str, stop: threading.Event | None = None):
    """Yield 24 kHz mono PCM16 chunks as they are generated. Nothing if not ready."""
    text = clean(text)
    if not ready() or not text:
        return
    with _lock:
        for chunk in _model.generate_audio_stream(_state, text, stop=stop):
            if stop is not None and stop.is_set():
                return
            yield _to_pcm16(chunk)


def mp3(text: str) -> bytes | None:
    """The whole line as mp3 (what the phone's normal voice plays), or None."""
    if not ready():
        return None
    pcm = b"".join(stream_pcm16(text))
    if not pcm:
        return None
    import av
    import numpy as np
    buf = io.BytesIO()
    out = av.open(buf, "w", format="mp3")
    s = out.add_stream("mp3", rate=RATE)
    s.layout = "mono"
    frame = av.AudioFrame.from_ndarray(np.frombuffer(pcm, "<i2")[None, :],
                                       format="s16", layout="mono")
    frame.sample_rate = RATE
    for p in s.encode(frame):
        out.mux(p)
    for p in s.encode(None):
        out.mux(p)
    out.close()
    return buf.getvalue()
