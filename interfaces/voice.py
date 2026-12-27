# interfaces/voice.py
# Voice pipeline (hands-free):
#   trigger    -> continuous listening; STT transcribes, we fuzzy-match for "Jarvis"
#   capture    -> webrtcvad voice-activity detection + software mic gain (MIC_GAIN)
#   transcribe -> Google Web Speech API (free, no key, no local model — fast,
#                 and far better than local Whisper on accented English)
#   brain      -> OpenAI-compatible tool-calling agent (Groq/Cerebras/...)
#   speak      -> Jarvis's voice (Pocket TTS) from the running server's /api/speak,
#                 else edge-tts; the mic stopped for the duration (see MicGate)
import asyncio
import contextlib
import difflib
import hashlib
import os
import tempfile
import time
import uuid
from collections import deque
from datetime import datetime

import numpy as np
import pyaudio
import webrtcvad
import edge_tts
import pygame
import speech_recognition as sr

from brain.memory import init_db, save_message, load_history
from brain.llm import run_agent, is_brain_alive
from config import (
    TTS_VOICE, STT_LANGUAGE, MIC_GAIN, VOICE_DEBUG, SILENCE_LIMIT,
    MIC_SETTLE, ECHO_WINDOW, BARGE_IN,
)

# ── audio config ──────────────────────────────────────────────────────────────
RATE          = 16000
FORMAT        = pyaudio.paInt16
CHANNELS      = 1
FRAME_MS      = 30                      # webrtcvad wants 10/20/30 ms frames
FRAME_SAMPLES = RATE * FRAME_MS // 1000  # 480 samples @ 16 kHz
MAX_RECORD    = 15                      # hard cap on a single utterance
START_TIMEOUT = 6                       # give up if no speech starts within N s

vad = webrtcvad.Vad(2)  # 0 (lax) .. 3 (aggressive)

_recognizer = sr.Recognizer()
_recognizer.operation_timeout = 6  # seconds — don't hang on a bad connection

# ── TTS ───────────────────────────────────────────────────────────────────────
# Fixed phrases ("Yes sir?", error messages, greetings...) repeat every session —
# synthesizing them fresh over the network each time is wasted latency. Cache
# them to disk once; dynamic model replies are never cached (always unique).
_CACHE_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "tts_cache")
os.makedirs(_CACHE_DIR, exist_ok=True)


def _cache_path(text: str, voice: str = TTS_VOICE) -> str:
    h = hashlib.md5(f"{voice}|{text}".encode("utf-8")).hexdigest()
    return os.path.join(_CACHE_DIR, f"{h}.mp3")


def _server_voice(text: str):
    """"make the laptop voice mode use it too"). Asking it rather than loading Pocket TTS here saves ~20 s
    and ~1 GB of RAM per start. (None, "") if the server is not up or cannot speak."""
    import urllib.request
    import json as _json
    from config import WEB_PORT, ensure_access_token
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{WEB_PORT}/api/speak",
            data=_json.dumps({"text": text}).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "x-jarvis-token": ensure_access_token()})
        with urllib.request.urlopen(req, timeout=30) as r:
            if r.status == 200:
                return r.read(), r.headers.get("X-Jarvis-Voice", "edge")
    except Exception:
        pass
    return None, ""


def _voice_key(voice: str = "") -> str:
    """Cache key for a voice name from the server ('edge' is TTS_VOICE)."""
    if not voice:
        from tools import voice_gemini, voice_pocket
        voice = (f"gemini:{voice_gemini.VOICE}" if voice_gemini.enabled()
                 else f"pocket:{voice_pocket.VOICE}" if voice_pocket.enabled() else "edge")
    return TTS_VOICE if voice == "edge" else voice


async def _speak_async(text: str, cached: bool = False):
    if cached and os.path.exists(_cache_path(text, _voice_key())):
        tmp_path = _cache_path(text, _voice_key())
    else:
        audio, voice = await asyncio.to_thread(_server_voice, text)
        if cached and audio and _voice_key(voice) == _voice_key():
            tmp_path = _cache_path(text, _voice_key())
            with open(tmp_path, "wb") as f:
                f.write(audio)
        elif cached and not audio and os.path.exists(_cache_path(text)):
            tmp_path = _cache_path(text)          # old voice, already on disk
        elif audio:
            # Not cached: a one-off reply, or a stand-in voice (the server still
            # loading Pocket TTS) that must not be saved as the real one.
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
                f.write(audio)
                tmp_path = f.name
            cached = False
        elif cached:
            tmp_path = _cache_path(text)
            await edge_tts.Communicate(text, voice=TTS_VOICE).save(tmp_path)
        else:
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
                tmp_path = f.name
            await edge_tts.Communicate(text, voice=TTS_VOICE).save(tmp_path)

    # Deaf for the whole of playback — see MicGate. Synthesis happens above,
    # outside the gate, so network time is not spent with the mic shut.
    with _mic.deaf():
        pygame.mixer.init()
        pygame.mixer.music.load(tmp_path)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            if _barge_in_pressed():
                pygame.mixer.music.stop()
                print("  [interrupted]")
                break
            pygame.time.Clock().tick(10)
        pygame.mixer.music.unload()
        pygame.mixer.quit()

    if not cached:
        os.unlink(tmp_path)


def speak(text: str, cached: bool = False):
    global _last_spoken, _last_spoke_at
    clean = text.replace("**", "").replace("*", "").replace("#", "").replace("`", "")
    # Remembered so a transcript that is really our own echo can be recognised
    # and dropped — the second layer of the self-hearing guard.
    _last_spoken = clean
    asyncio.run(_speak_async(clean, cached=cached))
    _last_spoke_at = time.monotonic()


# ── the self-hearing guard ────────────────────────────────────────────────────
# LAYER 1 — the mic is stopped outright while Jarvis talks.
#
# The stream used to stay open for the entire session, so every reply was
# captured by the microphone and only cleared afterwards by _flush(). That
# mostly worked, but pygame reports a track finished when the *file* ends, which
# is before the sound has travelled from the speakers back to the mic. The
# 100-300 ms tail arrived after the flush, tripped the voice-activity detector,
# and got transcribed. Since Jarvis says its own name out loud ("Jarvis is
# online and at your service"), the transcript matched the wake word and ran as
# a command — a loop that needs no user at all to sustain it.
#
# Stopping the stream means the OS captures nothing in the first place, and
# MIC_SETTLE covers the acoustic tail before listening resumes.
class MicGate:
    """Holds the input stream and makes Jarvis deaf while it speaks."""

    def __init__(self):
        self.stream = None

    def attach(self, stream):
        self.stream = stream

    @contextlib.contextmanager
    def deaf(self):
        s = self.stream
        if s is None:                       # speaking before the mic is open
            yield
            return
        stopped = False
        try:
            s.stop_stream()
            stopped = True
        except Exception as e:
            # Some drivers refuse to stop and restart cleanly. Degrade loudly:
            # _flush() below is still a real (if weaker) guard, and the echo
            # check is untouched, but sir should know the strong one is off.
            print(f"  [mic gate unavailable ({type(e).__name__}) — relying on flush]")
        try:
            yield
        finally:
            time.sleep(MIC_SETTLE)          # let the room go quiet
            if stopped:
                try:
                    s.start_stream()
                except Exception as e:
                    print(f"  [mic failed to restart: {type(e).__name__}]")
            _flush(s)


_mic = MicGate()
_last_spoken = ""
_last_spoke_at = 0.0


def _barge_in_pressed() -> bool:
    """True if sir hit a key to cut off a reply. Windows only; no-op elsewhere."""
    if not BARGE_IN:
        return False
    try:
        import msvcrt
    except ImportError:
        return False
    if not msvcrt.kbhit():
        return False
    msvcrt.getch()                          # consume it so it can't leak onward
    return True


def _norm_words(text: str) -> list:
    return [w for w in "".join(
        c.lower() if c.isalnum() or c.isspace() else " " for c in text
    ).split() if w]


def is_own_echo(heard: str) -> bool:
    """
    LAYER 2 — did we just transcribe our own voice?

    Even with the mic stopped, a reverberant room or an unusually slow audio
    path can deliver a fragment late. If most of what we heard is also in what
    we just said, and it arrived inside ECHO_WINDOW, it is our echo.

    Only applies briefly after speaking, so sir quoting Jarvis back ten seconds
    later is still heard normally.
    """
    if not _last_spoken or time.monotonic() - _last_spoke_at > ECHO_WINDOW:
        return False
    heard_words = _norm_words(heard)
    if len(heard_words) < 2:
        # One word is too little to attribute confidently — except our own name,
        # which is the single most dangerous thing to mishear right now.
        return bool(heard_words) and heard_words[0] in WAKE_VARIANTS
    spoken = set(_norm_words(_last_spoken))
    overlap = sum(1 for w in heard_words if w in spoken) / len(heard_words)
    return overlap >= 0.75


# ── mic gain ──────────────────────────────────────────────────────────────────
def _boost(data: bytes) -> bytes:
    """Amplify quiet mic input so VAD and the STT engine both get a stronger signal."""
    if MIC_GAIN == 1.0:
        return data
    audio = np.frombuffer(data, dtype=np.int16).astype(np.float32) * MIC_GAIN
    return np.clip(audio, -32768, 32767).astype(np.int16).tobytes()


# ── push-to-talk ──────────────────────────────────────────────────────────────
def _flush(stream) -> None:
    """Discard any audio buffered while we were waiting, so we don't capture it."""
    try:
        avail = stream.get_read_available()
        while avail > 0:
            stream.read(min(avail, 4096), exception_on_overflow=False)
            avail = stream.get_read_available()
    except Exception:
        pass


# ── wake word ─────────────────────────────────────────────────────────────────
# The STT engine may transcribe an accented "Jarvis" a few ways — accept common variants.
WAKE_VARIANTS = ("jarvis", "jarvi", "javis", "jervis", "jaravis", "jarvist")


def _strip_wake(text: str):
    """
    If the text contains (or closely resembles) the wake word, return the
    command after it (or '' if it was just the wake word alone).
    Falls back to fuzzy word matching for short, garbled misfires like
    "Jadwas" — single-word utterances transcribe worse than sentences.
    """
    low = text.lower()

    for w in WAKE_VARIANTS:
        i = low.find(w)
        if i != -1:
            rest = text[i + len(w):]
            return rest.lstrip(" ,.-!?").strip()

    # fuzzy fallback: any word close enough to "jarvis"? Threshold 0.7 is tuned
    # to catch real near-misses (javis, jervis, jarviss...) with zero false
    # positives against common English words (travis, harvest, garlic, ...).
    words = low.replace(",", " ").replace(".", " ").replace("?", " ").replace("!", " ").split()
    for idx, word in enumerate(words):
        if len(word) >= 4 and difflib.SequenceMatcher(None, word, "jarvis").ratio() >= 0.7:
            if VOICE_DEBUG:
                print(f"  [fuzzy wake match: '{word}']")
            rest_words = words[idx + 1:]
            return " ".join(rest_words)

    return None  # no wake word present


# ── VAD capture ───────────────────────────────────────────────────────────────
def record_utterance(stream, wait_forever: bool = False) -> bytes | None:
    """
    Record one utterance: wait for speech to begin, then stop after a short
    trailing silence. Returns raw 16-bit PCM audio, or None if nothing was said.
    With wait_forever=True, keeps waiting for speech instead of timing out.
    """
    silence_frames_limit = int(SILENCE_LIMIT * 1000 / FRAME_MS)
    start_frames_limit   = int(START_TIMEOUT * 1000 / FRAME_MS)
    max_frames           = int(MAX_RECORD * 1000 / FRAME_MS)

    ring = deque(maxlen=8)  # ~240 ms pre-roll so we don't clip the first word
    frames: list[bytes] = []
    started = False
    silent = 0
    waited = 0

    while True:
        data = _boost(stream.read(FRAME_SAMPLES, exception_on_overflow=False))
        is_speech = vad.is_speech(data, RATE)

        if not started:
            ring.append(data)
            if is_speech:
                started = True
                frames.extend(ring)   # include the pre-roll
            else:
                waited += 1
                if not wait_forever and waited >= start_frames_limit:
                    return None       # user never spoke
            continue

        frames.append(data)
        silent = silent + 1 if not is_speech else 0
        if silent >= silence_frames_limit or len(frames) >= max_frames:
            break

    if not frames:
        return None

    return b"".join(frames)


def transcribe(raw_audio: bytes) -> str:
    """Send raw PCM straight to Google's free Web Speech API — no temp file,
    no local model. Returns '' on silence, no network, or an API hiccup."""
    audio = sr.AudioData(raw_audio, RATE, 2)  # 2 bytes/sample (16-bit PCM)
    try:
        return _recognizer.recognize_google(audio, language=STT_LANGUAGE).strip()
    except sr.UnknownValueError:
        return ""  # audio was captured but not understood
    except sr.RequestError as e:
        if VOICE_DEBUG:
            print(f"  [STT request error: {e}]")
        return ""


# ── main loop ─────────────────────────────────────────────────────────────────
def run():
    init_db()
    from config import enable_utf8_console
    enable_utf8_console()

    if not is_brain_alive():
        speak("My brain is offline, sir. No model provider is reachable.", cached=True)
        print("[Jarvis] No brain provider answered. Add a free GROQ_API_KEY to "
              "jarvis/.env (console.groq.com/keys), then run: python -m brain.doctor")
        return

    session = str(uuid.uuid4())

    hour = datetime.now().hour
    greeting = ("Good morning" if 5 <= hour < 12 else
                "Good afternoon" if 12 <= hour < 17 else
                "Good evening" if 17 <= hour < 21 else "Good night")
    speak(f"{greeting}, sir. Jarvis is online and at your service.", cached=True)
    print('\n[Jarvis] Listening. Say "Jarvis ..." to give a command. Ctrl+C to quit.')
    if BARGE_IN:
        print("[Jarvis] Press any key while Jarvis is speaking to cut it off.")

    pa = pyaudio.PyAudio()
    stream = pa.open(format=FORMAT, channels=CHANNELS, rate=RATE,
                     input=True, frames_per_buffer=FRAME_SAMPLES)
    # From here on, every speak() stops this stream for the duration of playback.
    _mic.attach(stream)

    def handle_command(command: str) -> bool:
        """Run one command through the brain. Returns False to shut down."""
        if any(w in command.lower() for w in ["goodbye jarvis", "shut down", "power down"]):
            speak("Goodbye, sir. Do try to get some rest.", cached=True)
            return False
        history = load_history(session)
        tb0 = time.monotonic()
        reply = run_agent(command, history,
                          on_tool=lambda name, args: print(f"  [tool: {name}] {args}"))
        tb1 = time.monotonic()
        print(f"Jarvis: {reply}\n")
        speak(reply)
        tb2 = time.monotonic()
        if VOICE_DEBUG:
            print(f"  [brain {tb1-tb0:0.1f}s, speak {tb2-tb1:0.1f}s]")
        save_message("user", command, session)
        save_message("assistant", reply, session)
        return True

    try:
        while True:
            _flush(stream)  # drop echo of Jarvis's own reply / greeting
            # wait for any speech, transcribe, and check for the wake word
            t0 = time.monotonic()
            audio = record_utterance(stream, wait_forever=True)
            t1 = time.monotonic()
            if not audio:
                continue
            heard = transcribe(audio)
            t2 = time.monotonic()
            if VOICE_DEBUG:
                print(f"  [record {t1-t0:0.1f}s, transcribe {t2-t1:0.1f}s]")
            if not heard:
                continue
            if is_own_echo(heard):
                if VOICE_DEBUG:
                    print(f"  [ignored own echo: {heard!r}]")
                continue

            command = _strip_wake(heard)
            if command is None:
                continue  # wake word not spoken — ignore
            print(f'\nYou said: "{heard}"')

            if command:
                # one-breath command, e.g. "Jarvis, what's the weather"
                if not handle_command(command):
                    break
            else:
                # just "Jarvis" — ask, then record the command
                speak("Yes sir?", cached=True)
                _flush(stream)
                print("[Listening...]")
                audio2 = record_utterance(stream)
                if not audio2:
                    speak("I didn't catch that, sir.", cached=True)
                    continue
                cmd_text = transcribe(audio2)
                if not cmd_text or is_own_echo(cmd_text):
                    speak("I didn't catch that, sir.", cached=True)
                    continue
                print(f"You said: {cmd_text}")
                if not handle_command(cmd_text):
                    break

    except KeyboardInterrupt:
        speak("Shutting down, sir.", cached=True)
    finally:
        stream.stop_stream()
        stream.close()
        pa.terminate()
