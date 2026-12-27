# tools/voice_id.py — Jarvis knows sir's voice, and leaves other voices alone.
#
# After that, what the laptop's microphone hears is compared with it, and a voice that clearly is
# not his is not answered. Everything runs on this laptop. Off until he sets it up, and never in the
# way: too short to judge, a missing model or any error lets the words through.
#
# Adapted from Open Ultron's src/ultron/voice_id.py (Apache 2.0, Copyright 2026 Nitish,
# github.com/codeWithNitish01/OpenUltron). Model: WeSpeaker ResNet34, VoxCeleb (CC BY 4.0).
import hashlib
import os
import re
import time
import urllib.request
from functools import lru_cache

import numpy as np

DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "voice_id")
MODEL = os.path.join(DIR, "voxceleb_resnet34_LM.onnx")
PRINT = os.path.join(DIR, "sir.npy")
URL = ("https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM/resolve/main/"
       "voxceleb_resnet34_LM.onnx")
SHA256 = "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068"
# Open Ultron measured its owner at 0.36-0.54 and other voices near 0.1.
THRESHOLD = float(os.environ.get("JARVIS_VOICE_ID", "0.3"))
MIN_SECONDS = 0.8       # "yes" and "stop" are too short to judge
SR = 16000
LINES = ["Jarvis, what's the weather like today?",
         "Jarvis, open my notes and read me the latest one.",
         "Jarvis, set a timer for ten minutes and remind me to stretch."]
LEARN_FOR = 180         # seconds he has to read them

_learning = {"until": 0.0, "clips": []}


# ── the voiceprint ────────────────────────────────────────────────────────────
@lru_cache(maxsize=1)
def _mel_bank():
    def mel(f):
        return 1127.0 * np.log(1.0 + np.asarray(f) / 700.0)
    edges = np.linspace(mel(20.0), mel(SR / 2), 82)
    bins = mel(np.arange(256) * SR / 512)
    lo, mid, hi = edges[:-2, None], edges[1:-1, None], edges[2:, None]
    return np.maximum(0.0, np.minimum((bins - lo) / (mid - lo), (hi - bins) / (hi - mid)))


def fbank(audio):
    """(frames, 80) log-mel features, as the model was trained on."""
    x = audio.astype(np.float64) * 32768.0
    n = 1 + (len(x) - 400) // 160
    frames = x[np.arange(400)[None, :] + 160 * np.arange(n)[:, None]]
    frames -= frames.mean(axis=1, keepdims=True)
    frames[:, 1:] -= 0.97 * frames[:, :-1].copy()
    frames[:, 0] *= 0.03
    window = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)) ** 0.85
    power = np.abs(np.fft.rfft(frames * window, 512)) ** 2
    feats = np.log(np.maximum(power[:, :256] @ _mel_bank().T, 1.19e-7))
    return (feats - feats.mean(axis=0)).astype(np.float32)


@lru_cache(maxsize=1)
def _session():
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    return ort.InferenceSession(MODEL, opts, providers=["CPUExecutionProvider"])


def embed(audio):
    out = _session().run(None, {"feats": fbank(audio)[None]})[0][0]
    return out / np.linalg.norm(out)


@lru_cache(maxsize=1)
def _sir():
    return np.load(PRINT) if os.path.exists(PRINT) else None


def active() -> bool:
    return os.path.exists(MODEL) and _sir() is not None


def _speech_seconds(audio) -> float:
    """Seconds of actual voice: judging a clip that is mostly silence rejected its owner."""
    frames = audio[: len(audio) // 320 * 320].reshape(-1, 320)
    if not len(frames):
        return 0.0
    rms = np.sqrt((frames.astype(np.float64) ** 2).mean(axis=1))
    return float((rms > 0.15 * rms.max()).sum() * 0.02) if rms.max() > 0 else 0.0


def _audio(pcm: bytes):
    return np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768.0


def is_sir(pcm: bytes) -> bool:
    """True unless voice ID is on and this clearly is somebody else. [pcm]: 16 kHz, 16-bit, mono."""
    try:
        audio = _audio(pcm)
        if not active() or _speech_seconds(audio) < MIN_SECONDS:
            return True
        s = float(embed(audio) @ _sir())
        print(f"[Jarvis] voice match {s:.2f} (needs {THRESHOLD:.2f})")
        return s >= THRESHOLD
    except Exception as e:                      # a broken model must never make him deaf
        print(f"[Jarvis] voice ID failed: {type(e).__name__}")
        return True


# ── setting it up, by voice or typing ─────────────────────────────────────────
_LEAD = r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:please )?(?:can you )?"
_LEARN = re.compile(_LEAD + r"(?:learn|remember|recogni[sz]e|set up) (?:my voice|voice id)\W*$", re.I)
_FETCH = re.compile(_LEAD + r"(?:yes,? )?(?:download|get) the voice model\W*$", re.I)
_FORGET = re.compile(_LEAD + r"(?:forget|delete|stop checking|stop recogni[sz]ing) my voice(?: id)?\W*$", re.I)
_STATE = re.compile(_LEAD + r"(?:do you (?:know|recogni[sz]e) my voice|is voice id on)\W*$", re.I)


def reply(text: str) -> str:
    """The answer when [text] is about his voice, else ''."""
    if _FORGET.match(text or ""):
        had = os.path.exists(PRINT)
        if had:
            os.remove(PRINT)
        _sir.cache_clear()
        _learning.update(until=0.0, clips=[])
        return "Forgotten, sir. I will answer anyone again." if had else "I had not learned your voice, sir."
    if _STATE.match(text or ""):
        return ("I do, sir. On the laptop I answer only you." if active()
                else "Not yet, sir. Say \"learn my voice\" and I will.")
    if _FETCH.match(text or ""):
        if not os.path.exists(MODEL) and not _download():
            return "The voice model did not arrive intact, sir, so I threw it away. Try again later."
        return _start()
    if _LEARN.match(text or ""):
        if os.path.exists(MODEL):
            return _start()
        return ("I need one small file first, sir: a voice model of 26.5 MB from Hugging Face, made by WeSpeaker. "
                "It runs only on this laptop. Say \"download the voice model\" and I will fetch it.")
    return ""


def _start() -> str:
    _learning.update(until=time.time() + LEARN_FOR, clips=[])
    return f"Ready, sir. Press the microphone on the laptop and read this: {LINES[0]}"


def _download() -> bool:
    """The model, kept only if it is byte for byte the expected one."""
    os.makedirs(DIR, exist_ok=True)
    try:
        with urllib.request.urlopen(urllib.request.Request(URL, headers={"User-Agent": "Jarvis"}), timeout=120) as r:
            data = r.read(60_000_000)
    except OSError:
        return False
    if hashlib.sha256(data).hexdigest() != SHA256:
        return False
    with open(MODEL + ".part", "wb") as f:
        f.write(data)
    os.replace(MODEL + ".part", MODEL)
    return True


def learning() -> bool:
    return time.time() < _learning["until"]


def learn(pcm: bytes) -> str:
    """One of the three lines, read aloud. Returns what to say next."""
    audio = _audio(pcm)
    if _speech_seconds(audio) < MIN_SECONDS:
        return f"That was too short, sir. Once more: {LINES[len(_learning['clips'])]}"
    try:
        _learning["clips"].append(embed(audio))
        done = len(_learning["clips"])
        if done < len(LINES):
            return f"Good. Now: {LINES[done]}"
        clips = _learning["clips"]
        _learning.update(until=0.0, clips=[])
        if min(float(a @ b) for i, a in enumerate(clips) for b in clips[:i]) < THRESHOLD:
            return "Those three did not sound alike, sir, so I kept nothing. Say \"learn my voice\" to try again somewhere quieter."
        mean = np.mean(clips, axis=0)
        np.save(PRINT, mean / np.linalg.norm(mean))
        _sir.cache_clear()
        return "I know your voice now, sir. On this laptop I will answer only you."
    except Exception:
        _learning.update(until=0.0, clips=[])
        return "I could not learn from that, sir. Nothing was kept."
