# interfaces/web.py
# FastAPI backend for the Jarvis web UI. Reuses the exact same brain/tools as
# the CLI and voice interfaces — this is just a different front door.
import asyncio
import json
import base64
import hmac
import os
import re
import secrets
import socket
import threading
import time
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from brain.memory import init_db, save_message, load_history, clear_history, adopt_latest_session
from brain.llm import run_agent, stream_final, is_brain_alive
from tools.reminders import list_reminders, on_fire
from config import WEB_HOST, WEB_PORT, ensure_access_token

init_db()

# No /docs, /redoc or /openapi.json: once the phone reaches Jarvis over the
# internet (Tailscale Funnel), those pages would hand anyone a map of every
# endpoint.
app = FastAPI(title="Jarvis", docs_url=None, redoc_url=None, openapi_url=None)

# ── access control ───────────────────────────────────────────────────────────
# This server used to bind 0.0.0.0 with no authentication and CORS "*". Once
# Jarvis could read any file and run commands, that meant: anyone on the same
# Wi-Fi could drive it, and any website sir visited could make his own browser
# ask Jarvis to read .env and hand back the response — verified, not assumed.
#
# Now every API call and the WebSocket require the access token, compared in
# constant time. Nothing trusts an IP address: behind `tailscale serve` every
# remote request arrives from 127.0.0.1, so "trust localhost" would have trusted
# the phone and anyone else who reached it that way.
ACCESS_TOKEN = ensure_access_token()

# Only Vite's dev server may make cross-origin requests. The built app is served
# from this same origin and needs no CORS at all.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Paths reachable without the token: only redeeming a pairing code, which is
# itself rate-limited and single-use.
_PUBLIC = {"/api/pair"}


def _token_ok(given: str) -> bool:
    return bool(given) and hmac.compare_digest(given, ACCESS_TOKEN)


# Reachable from the internet, so wrong tokens are counted. Guessing a
# 43-character token is hopeless anyway; this makes a flood of attempts stop
# early and leaves a record of it. Every request arrives from 127.0.0.1 behind
# Tailscale, so the lockout is global — a correct token always still works.
_FAILS: list[float] = []
FAIL_WINDOW, FAIL_LIMIT, LOCKOUT = 600, 30, 600
_LOCKED_UNTIL = [0.0]
_SECURITY_LOG = os.path.join(os.path.dirname(__file__), "..", "data", "logs", "security.log")
_ACCESS_LOG = os.path.join(os.path.dirname(__file__), "..", "data", "logs", "access.log")


def _log_access(conn, status) -> None:
    """One line per API call or socket, so a client that "can't connect" can be
    told apart from one that never arrives. No tokens or bodies are written."""
    try:
        who = conn.headers.get("x-forwarded-for") or (conn.client.host if conn.client else "?")
        ua = (conn.headers.get("user-agent") or "-")[:60]
        with open(_ACCESS_LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {status} {conn.url.path} {who} {ua}\n")
    except OSError:
        pass


def _record_failure(request) -> None:
    now = time.time()
    _FAILS[:] = [t for t in _FAILS if now - t < FAIL_WINDOW] + [now]
    if len(_FAILS) >= FAIL_LIMIT:
        _LOCKED_UNTIL[0] = now + LOCKOUT
    try:
        os.makedirs(os.path.dirname(_SECURITY_LOG), exist_ok=True)
        who = request.headers.get("x-forwarded-for") or (request.client.host if request.client else "?")
        with open(_SECURITY_LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} rejected {request.url.path} from {who}\n")
    except OSError:
        pass


def _locked() -> bool:
    return time.time() < _LOCKED_UNTIL[0]


@app.middleware("http")
async def _require_token(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and request.method != "OPTIONS":
        given = (request.headers.get("x-jarvis-token")
                 or request.query_params.get("token") or "")
        if path in _PUBLIC or not _token_ok(given):
            if _locked() and not _token_ok(given):
                return JSONResponse({"error": "too many failed attempts — try again later"},
                                    status_code=429)
            if path not in _PUBLIC:
                _record_failure(request)
                return JSONResponse({"error": "unauthorised — pair this device first"},
                                    status_code=401)
    if path in ("/api/listen", "/api/speak") and request.client and request.client.host not in ("127.0.0.1", "::1"):
        from interfaces.power_state import stay_awake
        stay_awake()
    res = await call_next(request)
    if path.startswith("/api/"):
        _log_access(request, res.status_code)
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["X-Frame-Options"] = "DENY"
    res.headers["Referrer-Policy"] = "no-referrer"
    res.headers["Permissions-Policy"] = "camera=(), geolocation=(), payment=(), usb=(), microphone=(self)"
    # Only Jarvis's own files run in his page, so nothing planted in an answer can. ('unsafe-eval' is pywebview's own way in.)
    res.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob: data:; "
        "connect-src 'self' ws://127.0.0.1:* ws://localhost:*; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
    return res


# ── pairing a phone ──────────────────────────────────────────────────────────
# Typing a 43-character token on a phone is miserable, and a QR library would be
# a new dependency. So: the already-authorised desktop app asks for a 6-digit
# code, the phone enters it, and the code is exchanged once for the real token.
# A code lives 5 minutes, works once, and dies after 5 wrong guesses — at one in
# a million per guess, that is a negligible chance of brute force.
_PAIR = {"code": None, "expires": 0.0, "failures": 0}
PAIR_TTL, PAIR_MAX_FAILURES = 300, 5


class PairRequest(BaseModel):
    code: str


@app.get("/api/wled")
def wled_state():
    """Is the light strip in range of this laptop, and is it on?"""
    from tools import wled
    return wled.status()


@app.get("/api/netinfo")
def netinfo():
    """Which Wi-Fi the laptop is on, so the phone can say "laptop is on X" when
    the two are on different networks. Remembered by the phone on each connect."""
    from interfaces import ble, lan
    return {"wifi": lan.wifi_name(), "name": socket.gethostname(), "fp": lan.fingerprint(),
            "bluetooth": dict(ble.status)}


@app.get("/api/remote")
def remote_setup():
    """What this phone needs to work away from the laptop: the key that reaches it from
    anywhere, and the free AI key so the phone can answer on its own. Token only."""
    from config import TTS_VOICE
    from interfaces import remote
    return {"key": base64.b64encode(remote.load_key()).decode("ascii"), "brokers": remote.BROKERS,
            "groq": os.getenv("GROQ_API_KEY", ""), "voice": TTS_VOICE}


_APK = Path(__file__).resolve().parent.parent / "Jarvis.apk"


def _phone_app() -> dict | None:
    """What build.ps1 wrote about the newest phone app, if the file is still that one."""
    try:
        about = json.loads(_APK.with_name(_APK.name + ".json").read_text(encoding="utf-8-sig"))
        return about if about["size"] == _APK.stat().st_size and about["version"] and about["sha256"] else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


@app.get("/api/phone/app")
def phone_app():
    """The newest phone app, for the phone to compare with itself. Token only, like everything else."""
    return _phone_app() or {}


@app.get("/api/phone/app/file")
def phone_app_file():
    if not _phone_app():
        return JSONResponse({"error": "no phone app here"}, status_code=404)
    return FileResponse(_APK, media_type="application/vnd.android.package-archive", filename="Jarvis.apk")


class SyncRequest(BaseModel):
    items: list[dict] = []


@app.post("/api/sync")
def sync_phone(req: SyncRequest):
    """Take what was said to the phone while it was on its own; give it what it needs
    to know when it next is."""
    from brain.profile import render
    from interfaces import sync
    return {"taken": sync.take(req.items, _session), "facts": render(), **sync.for_brief()}


@app.post("/api/pair/new")
def pair_new():
    """Issue a pairing code. Requires the token, so only a paired device can."""
    _PAIR.update(code=f"{secrets.randbelow(1_000_000):06d}",
                 expires=time.time() + PAIR_TTL, failures=0)
    return {"code": _PAIR["code"], "expires_in": PAIR_TTL}


@app.post("/api/pair")
def pair_redeem(req: PairRequest):
    live = _PAIR["code"] and time.time() < _PAIR["expires"]
    if not live:
        return JSONResponse({"error": "no pairing code is active — make a new one "
                                      "on the laptop"}, status_code=403)
    if not hmac.compare_digest((req.code or "").strip(), _PAIR["code"]):
        _PAIR["failures"] += 1
        _FAILS.append(time.time())
        if _PAIR["failures"] >= PAIR_MAX_FAILURES:
            _PAIR.update(code=None, expires=0)
            return JSONResponse({"error": "too many wrong codes — that code is now "
                                          "dead; make a new one"}, status_code=403)
        return JSONResponse({"error": "wrong code"}, status_code=403)
    _PAIR.update(code=None, expires=0)               # single use
    return {"token": ACCESS_TOKEN}

# One conversation, shared by the laptop and the phone, that survives restarts.
# (It used to be a new random session per server start, so a restart showed an
# empty conversation and two devices could never see each other's turns.)
_session = "app"
adopt_latest_session(_session)
SHOWN_HISTORY = 60     # what a device shows when it opens; the model sees MAX_HISTORY

# Every connected device. A turn from one is mirrored live to the others.
_clients: set[WebSocket] = set()
_hidden: set[WebSocket] = set()      # connected, but not on screen (the phone in his pocket)


def _tell_lights() -> None:
    from tools import wled
    wled.app_open(bool(_clients - _hidden))
_turn_lock = asyncio.Lock()          # one turn at a time, whichever device asked
_main_loop: asyncio.AbstractEventLoop | None = None


async def _broadcast(msg: dict, skip: WebSocket | None = None) -> None:
    for ws in list(_clients):
        if ws is skip:
            continue
        try:
            await ws.send_json(msg)
        except Exception:
            _clients.discard(ws)


def _notify_reminder(text: str):
    """Called from APScheduler's thread — never runs on the event loop.
    Returns True only if a device was connected to receive it."""
    if not _clients or _main_loop is None:
        return False
    asyncio.run_coroutine_threadsafe(_broadcast({"type": "reminder", "text": text}), _main_loop)
    return True


on_fire(_notify_reminder)


def _deliver_report(title: str, text: str) -> None:
    """A background research report (tools/research.py) joins the shared chat:
    saved to history so it is there on next open, and pushed to every device."""
    body = f"**{title}**\n\n{text}"
    save_message("assistant", body, _session)
    if _clients and _main_loop is not None:
        asyncio.run_coroutine_threadsafe(
            _broadcast({"type": "note", "title": title, "text": body}), _main_loop)


def _pilot_step(text: str) -> None:
    """Each step of a job in an app, for the small glowing Jarvis at the side ('' when it is over)."""
    if _clients and _main_loop is not None:
        asyncio.run_coroutine_threadsafe(_broadcast({"type": "pilot", "text": text}), _main_loop)


from tools import pilot as _pilot  # noqa: E402
_pilot.on_step(_pilot_step)

from tools.research import on_report  # noqa: E402
on_report(_deliver_report)


class ChatRequest(BaseModel):
    message: str


class ChatResponse(BaseModel):
    reply: str


class SpeakRequest(BaseModel):
    text: str


# ── speech, shared with the CLI and voice interfaces ─────────────────────────
_AUDIO_MIME = {"wav": "audio/wav", "m4a": "audio/mp4", "mp4": "audio/mp4", "ogg": "audio/ogg",
               "webm": "audio/webm", "mp3": "audio/mpeg", "aac": "audio/aac"}


def _pcm16k(raw: bytes) -> bytes:
    """Any recording -> 16 kHz mono 16-bit PCM, in process (PyAV), for Google's
    recogniser. The phone's Bluetooth recordings are AAC; no extra program is
    started (each one flashed the busy cursor)."""
    import io as _io
    import av
    out = bytearray()
    with av.open(_io.BytesIO(raw)) as container:
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in container.decode(audio=0):
            for f in resampler.resample(frame):
                out.extend(bytes(f.planes[0])[: f.samples * 2])
        for f in resampler.resample(None):
            out.extend(bytes(f.planes[0])[: f.samples * 2])
    return bytes(out)


def _transcribe_upload(raw: bytes, filename: str = "speech.wav") -> str:
    """
    Transcribe a browser or phone recording.

    Groq Whisper is tried first: it returns punctuated, cased text, so "hey
    Jarvis what are my tasks today" comes back as two sentences instead of a
    run-on. Google's free Web Speech API is the fallback — fast but
    uppercase-free and punctuation-free.
    """
    import io as _io
    import json
    import os
    import urllib.request

    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "wav").lower()
    ext = ext if ext in _AUDIO_MIME else "wav"
    key = os.getenv("GROQ_API_KEY", "").strip()
    if key:
        # multipart/form-data by hand so we don't depend on `requests`.
        boundary = "----jarvis" + os.urandom(8).hex()
        parts = [
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n"
            "whisper-large-v3-turbo\r\n",
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"response_format\"\r\n\r\n"
            "json\r\n",
            # Without a language, Whisper guessed from sir's accent and wrote "But the link says
            # 1320" in Devanagari.
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"language\"\r\n\r\n"
            "en\r\n",
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
            f"filename=\"speech.{ext}\"\r\nContent-Type: {_AUDIO_MIME[ext]}\r\n\r\n",
        ]
        body = "".join(parts).encode() + raw + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            method="POST", data=body,
            headers={"Authorization": f"Bearer {key}",
                     "Content-Type": f"multipart/form-data; boundary={boundary}",
                     "User-Agent": "Jarvis/1.0"})
        try:
            res = urllib.request.urlopen(req, timeout=30)
            text = (json.load(res).get("text") or "").strip()
            if text:
                return text
        except Exception:
            pass            # drop to Google

    import speech_recognition as sr
    from config import STT_LANGUAGE
    if ext == "wav":
        with sr.AudioFile(_io.BytesIO(raw)) as src:
            audio = sr.Recognizer().record(src)
        return sr.Recognizer().recognize_google(audio, language=STT_LANGUAGE).strip()
    audio = sr.AudioData(_pcm16k(raw), 16000, 2)
    return sr.Recognizer().recognize_google(audio, language=STT_LANGUAGE).strip()


async def _synthesise(text: str) -> bytes:
    return (await _synthesise_v(text))[0]


def _cache_get(path: str):
    if os.path.exists(path):
        with open(path, "rb") as f:
            return f.read()
    return None


def _cache_put(path: str, audio: bytes) -> None:
    try:
        os.makedirs(_TTS_CACHE, exist_ok=True)
        files = sorted((os.path.join(_TTS_CACHE, n) for n in os.listdir(_TTS_CACHE)),
                       key=os.path.getatime)
        for old in files[:max(0, len(files) - TTS_CACHE_FILES)]:
            os.remove(old)                     # least recently played go first
        with open(path, "wb") as f:
            f.write(audio)
    except OSError:
        pass


def end_lines(text: str) -> str:
    """A full stop on every line that has none, so two headlines are never read as one
    sentence. One-line texts are left alone."""
    if "\n" not in (text or "").strip():
        return text
    return "\n".join(l if not l.strip() or re.search(r"[.!?…,:;—-][\"'”’)\]]*$", l.rstrip()) else l.rstrip() + "."
                     for l in text.split("\n"))


async def _synthesise_v(text: str):
    """(mp3 bytes, voice name): edge-tts normally. Gemini's voice (tools/voice_gemini.py) or
    Pocket TTS only when switched on in .env."""
    import hashlib
    from tools import voice_gemini
    clean = end_lines(text).replace("**", "").replace("*", "").replace("#", "").replace("`", "")
    if voice_gemini.ready():
        who = f"gemini:{voice_gemini.VOICE}"
        path = os.path.join(_TTS_CACHE, hashlib.md5(f"{who}|{clean}".encode("utf-8")).hexdigest() + ".mp3")
        short = len(clean) <= TTS_CACHE_MAX_CHARS
        hit = _cache_get(path) if short else None
        if hit:
            return hit, who
        warm = _TTS_WARM.get(clean)
        if warm is not None:                   # the clock, prepared in advance
            try:
                audio = await asyncio.shield(warm)
                if audio:
                    return audio, who
            except Exception:
                pass
        audio = await asyncio.to_thread(voice_gemini.mp3, clean) or b""
        if audio:
            if short:
                _cache_put(path, audio)
            return audio, who
    audio = await _synthesise_standin(text)
    from tools import voice_pocket
    return audio, (f"pocket:{voice_pocket.VOICE}" if voice_pocket.ready() else "edge")


async def _synthesise_standin(text: str) -> bytes:
    """Text to mp3 bytes: Jarvis's Pocket TTS voice (tools/voice_pocket.py),
    or edge-tts while that is still loading or if it failed."""
    import edge_tts
    from config import TTS_VOICE
    from tools import voice_pocket

    clean = end_lines(text).replace("**", "").replace("*", "").replace("#", "").replace("`", "")
    warm = _TTS_WARM.get(clean)
    if warm is not None:                       # the clock, prepared in advance
        try:
            audio = await asyncio.shield(warm)
            if audio:
                return audio
        except Exception:
            pass
    # Phrases Jarvis says again and again ("Take your time, sir.", "Done, sir.",
    # the reminder line) are kept on disk, so they play at once with no round
    # trip to the speech service. Idea from AbuZar-Ansarii/Jarvis's edge-tts cache.
    import hashlib
    pocket = voice_pocket.ready()
    voice = f"pocket:{voice_pocket.VOICE}" if pocket else TTS_VOICE
    key = hashlib.md5(f"{voice}|{clean}".encode("utf-8")).hexdigest()
    path = os.path.join(_TTS_CACHE, key + ".mp3")
    if len(clean) <= TTS_CACHE_MAX_CHARS and os.path.exists(path):
        with open(path, "rb") as f:
            return f.read()
    audio = b""
    if pocket:
        try:
            audio = await asyncio.to_thread(voice_pocket.mp3, clean) or b""
        except Exception as e:
            print(f"[Jarvis] voice: Pocket TTS failed on a line ({type(e).__name__}); edge-tts")
    if not audio:
        chunks = bytearray()
        async for chunk in edge_tts.Communicate(clean, voice=TTS_VOICE).stream():
            if chunk["type"] == "audio":
                chunks.extend(chunk["data"])
        audio = bytes(chunks)
    if audio and len(clean) <= TTS_CACHE_MAX_CHARS:
        try:
            os.makedirs(_TTS_CACHE, exist_ok=True)
            files = sorted((os.path.join(_TTS_CACHE, n) for n in os.listdir(_TTS_CACHE)),
                           key=os.path.getatime)
            for old in files[:max(0, len(files) - TTS_CACHE_FILES)]:
                os.remove(old)                     # least recently played go first
            with open(path, "wb") as f:
                f.write(audio)
        except OSError:
            pass
    return audio


_TTS_CACHE = os.path.join(os.path.dirname(__file__), "..", "data", "tts_cache")
TTS_CACHE_MAX_CHARS = 160      # short, repeatable lines only; answers are one-offs
TTS_CACHE_FILES = 400          # ~10 MB at most

# While a device is connected, this and the next minute's sentence are synthesised ahead of time and
# kept in memory only (they would otherwise churn the disk cache), so /api/speak returns them at
# once.
_TTS_WARM: dict = {}           # sentence -> asyncio.Task[bytes]
_clock_task = None


async def _clock_audio(text: str) -> bytes:
    import edge_tts
    from config import TTS_VOICE
    from tools import voice_gemini, voice_pocket
    if voice_gemini.ready():
        audio = await asyncio.to_thread(voice_gemini.mp3, text)
        if audio:
            return audio
    if voice_pocket.ready():
        audio = await asyncio.to_thread(voice_pocket.mp3, text)
        if audio:
            return audio
    chunks = bytearray()
    async for chunk in edge_tts.Communicate(text, voice=TTS_VOICE).stream():
        if chunk["type"] == "audio":
            chunks.extend(chunk["data"])
    return bytes(chunks)


async def _warm_clock() -> None:
    from datetime import datetime, timedelta
    from brain.fastpath import time_reply
    try:
        while _clients:
            now = datetime.now()
            wanted = [time_reply(now), time_reply(now + timedelta(minutes=1))]
            for text in wanted:
                if text not in _TTS_WARM:
                    task = asyncio.create_task(_clock_audio(text))
                    # A failed attempt just falls back to speaking it live; read
                    # its error so asyncio does not log it as unhandled.
                    task.add_done_callback(lambda t: t.cancelled() or t.exception())
                    _TTS_WARM[text] = task
            for old in [t for t in _TTS_WARM if t not in wanted]:
                _TTS_WARM.pop(old, None)
            await asyncio.sleep(60 - datetime.now().second + 0.5)
    finally:
        _TTS_WARM.clear()


def _ensure_clock_warm() -> None:
    global _clock_task
    if "PYTEST_CURRENT_TEST" in os.environ:   # tests must not call the speech service
        return
    if _clock_task is None or _clock_task.done():
        _clock_task = asyncio.create_task(_warm_clock())


@app.get("/api/health")
def health():
    return {"brain_alive": is_brain_alive()}


@app.post("/api/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    from brain.nospeech import no_speech, SORRY
    if no_speech(req.message):
        return ChatResponse(reply=SORRY)          # silence is not a question
    history = load_history(_session)
    reply = run_agent(req.message, history, interface="text")
    save_message("user", req.message, _session)
    save_message("assistant", reply, _session)
    return ChatResponse(reply=reply)


MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_CHAT_CHARS = 32000


@app.post("/api/attach")
async def attach(audio: UploadFile = File(...)):
    """A pasted or dropped image/PDF/text file. Gemini Vision reads it; the text
    description is sent back and the laptop prepends it to the next message."""
    from tools.filesystem import redact_secrets, _injection_warning, private, PRIVATE_SAID
    if private(os.path.basename(audio.filename or "")):
        return {"text": "", "error": f"Not read: {PRIVATE_SAID}."}
    data = await audio.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        return JSONResponse({"text": "", "error": "file exceeds 15 MB limit"}, status_code=413)
    mime = (audio.content_type or "").lower() or "application/octet-stream"
    if not data:
        return {"text": "", "error": "empty file"}
    if mime.startswith("text/") or mime in ("application/json", "application/xml"):
        try:
            body = redact_secrets(data.decode("utf-8", errors="replace")[:12000])
            return {"text": body + _injection_warning(body, audio.filename or "attachment")}
        except Exception as e:
            return {"text": "", "error": str(e)}
    from tools.vision import see
    try:
        body = redact_secrets(see(data, mime, "Describe this. Include every readable piece of text verbatim."))
        return {"text": body + _injection_warning(body, audio.filename or "attachment")}
    except Exception as e:
        return {"text": "", "error": f"{type(e).__name__}: {e}"}


@app.get("/api/history")
def history():
    return load_history(_session, SHOWN_HISTORY)


@app.post("/api/history/clear")
def history_clear():
    clear_history(_session)
    return {"ok": True}


@app.get("/api/reminders")
def reminders():
    return list_reminders()


@app.get("/api/brief")
def brief():
    """What happened while Jarvis was closed.

    Being proactive therefore means catching up at open-time rather than interrupting. This also re-arms
    any reminders that were pending, which the in-memory scheduler loses on every exit."""
    from tools.brief import first_showing, gather, render, spoken
    data = gather()
    screen = render(data)
    if screen and not first_showing(screen):
        # Already told sir this today, on this device or the other one.
        return {"screen": "", "spoken": "", "repeat": True}
    if data.get("festival"):
        # Wished once per day, on whichever device opens first. Saved to the
        # chat because the wish ends with a question, so his answer ("yes,
        # home with family") makes sense to the model on the next turn.
        from tools.festivals import mark_told
        mark_told()
        save_message("assistant", data["festival"], _session)
    return {"screen": screen, "spoken": spoken(data),
            "missed": len(data["missed_reminders"]),
            "tasks_today": len(data["tasks_today"]),
            "minutes_today": data["minutes_today"]}


@app.post("/api/desktop/open")
def desktop_open():
    """The phone's "Open on laptop" button: raise the Jarvis window, or open one."""
    from interfaces.desktop import bring_up
    try:
        return {"message": bring_up()}
    except Exception as e:
        return JSONResponse({"error": f"The laptop couldn't open Jarvis ({type(e).__name__})."},
                            status_code=500)


class PhonePerf(BaseModel):
    line: str


_PHONE_PERF_LOG = os.path.join(os.path.dirname(_ACCESS_LOG), "phone_perf.log")


@app.post("/api/phone/perf")
def phone_perf(p: PhonePerf):
    """How smoothly the phone draws Jarvis (phone/lib/smooth.dart), a few lines per opening."""
    line = " ".join(p.line.split())[:200]
    with open(_PHONE_PERF_LOG, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}\n")
    return {"ok": True}


class OpenUrl(BaseModel):
    url: str


@app.post("/api/desktop/mini")
def desktop_mini(open: bool = True):
    """Show or close the small always-on-top Jarvis icon (its x button closes it)."""
    from interfaces import desktop
    return {"message": desktop.open_mini() if open else desktop.close_mini()}


@app.post("/api/open-url")
def open_url_on_laptop(req: OpenUrl):
    """A link clicked in the laptop's Jarvis window opens in Chrome, not in the
    Edge app window Jarvis itself runs in."""
    from tools.files import as_url, open_url
    if not as_url(req.url):
        return JSONResponse({"error": "not a web address"}, status_code=400)
    return {"message": open_url(req.url)}


@app.post("/api/brief/clear-missed")
def brief_clear_missed():
    from tools.brief import clear_missed
    return {"result": clear_missed()}


@app.post("/api/listen")
async def listen(request: Request, audio: UploadFile = File(...)):
    """
    Browser microphone -> transcript.

    Recording happens in the page with MediaRecorder and is transcribed HERE,
    on the server. The browser's own SpeechRecognition API was not used on
    purpose: it is Chrome-only, it ships the audio to Google from the page, and
    in some browsers it is a silent stub that fails with no error at all — the
    worst failure mode there is, because the user talks and simply nothing
    happens. Doing it server-side works in every browser and keeps one STT path
    shared with the CLI and voice interfaces.
    """
    from tools import power
    power.hold()                       # whatever he is saying, a shut down that is counting down waits for it
    raw = await audio.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        return JSONResponse({"text": "", "error": "recording exceeds 15 MB limit"}, status_code=413)
    if not raw:
        return {"text": "", "error": "empty recording"}
    try:
        from brain import demo
        from brain.nospeech import no_speech
        from tools import voice_id
        # Only the laptop's own microphone. The phone is in sir's hand and tapped, so it is not checked,
        # and neither are the guests he is showing Jarvis to.
        here = request.client and request.client.host in ("127.0.0.1", "::1") and (audio.filename or "").lower().endswith(".wav")
        if here and (voice_id.learning() or voice_id.active()):
            pcm = await asyncio.to_thread(_pcm16k, raw)
            if voice_id.learning():
                return {"text": "", "say": await asyncio.to_thread(voice_id.learn, pcm)}
            if not demo.active() and not await asyncio.to_thread(voice_id.is_sir, pcm):
                return {"text": "", "stranger": True}
        text = _transcribe_upload(raw, audio.filename or "speech.wav")
        if no_speech(text):
            return {"text": "", "nospeech": True}
        return {"text": text}
    except Exception as e:
        # Degrade loudly: the page shows this, rather than appearing deaf.
        return {"text": "", "error": f"{type(e).__name__}: {e}"}


@app.post("/api/speak")
async def speak(req: SpeakRequest):
    """
    Text -> spoken audio, synthesised server-side with edge-tts.

    Deliberately not the browser's SpeechSynthesis: that voice is whatever the
    OS happens to ship, varies per machine, and sounds nothing like the one the
    CLI and voice interfaces use. Returning mp3 bytes keeps every interface on
    the same voice.
    """
    from fastapi.responses import Response
    text = (req.text or "").strip()
    if not text:
        return Response(status_code=204)
    try:
        # Which voice made it, so laptop voice mode caches it under the right key.
        audio, who = await _synthesise_v(text)
        return Response(content=audio, media_type="audio/mpeg",
                        headers={"X-Jarvis-Voice": who})
    except Exception as e:
        return Response(content=f"tts failed: {type(e).__name__}: {e}".encode(),
                        status_code=503, media_type="text/plain")


@app.websocket("/ws/chat")
async def ws_chat(websocket: WebSocket):
    """
    Real streaming chat, shared by every device. A client sends
    {"message": "..."}; every connected device then receives the turn: the
    others get {"type": "user"} first, then all get tool/card/token events and
    {"type": "done", "speak": bool} — only the device that asked speaks the
    reply, so the laptop and the phone don't talk over each other.
    """
    global _main_loop
    # HTTP middleware does not cover WebSockets, so the token is checked here.
    # Browsers cannot set headers on a WebSocket, hence the query parameter.
    if not _token_ok(websocket.query_params.get("token", "")):
        _record_failure(websocket)
        await websocket.close(code=4401)
        return
    await websocket.accept()
    _log_access(websocket, 101)
    _clients.add(websocket)
    _tell_lights()
    _main_loop = asyncio.get_running_loop()
    _ensure_clock_warm()
    try:
        # Anything that came due while no device was connected is delivered now.
        from tools.reminders import take_overdue, dismiss
        for r in take_overdue():
            await websocket.send_json({"type": "reminder",
                                       "text": f"{r['text']} (was due {r['due_at'][11:16]})"})
            dismiss(r["id"])
        while True:
            data = await websocket.receive_json()
            if data.get("cancel"):
                # Sir tapped the icon on a turn that is taking too long.
                await cancel_turn()
                continue
            if "mood" in data:                   # listening, thinking, speaking or idle: the light strip follows
                from tools import wled
                wled.mood(id(websocket), str(data["mood"]))
                continue
            if "on_screen" in data:
                (_hidden.discard if data["on_screen"] else _hidden.add)(websocket)
                _tell_lights()
                continue
            user_input = (data.get("message") or "").strip()[:MAX_CHAT_CHARS]
            if user_input:
                # A task, not an await: the loop must keep reading, or a cancel
                # sent mid-turn would wait for the very turn it should stop.
                asyncio.ensure_future(_locked_turn(websocket, user_input))
    except (WebSocketDisconnect, RuntimeError):
        # RuntimeError: the phone vanished without a close frame (laptop going
        # to sleep, Wi-Fi gone); Starlette reports that as "not connected".
        pass
    finally:
        _clients.discard(websocket)
        _hidden.discard(websocket)
        _tell_lights()
        from tools import wled
        wled.mood(id(websocket), None)


_current_turn = None          # the asyncio task of the turn being answered, if any


async def _locked_turn(origin: WebSocket, user_input: str) -> None:
    global _current_turn
    async with _turn_lock:
        _current_turn = asyncio.current_task()
        try:
            await _turn(origin, user_input)
        except asyncio.CancelledError:
            await _broadcast({"type": "cancelled"})
        finally:
            _current_turn = None


async def cancel_turn() -> bool:
    """Stop the turn being answered (if any). True when there was one."""
    task = _current_turn
    if task is None or task.done():
        return False
    task.cancel()
    from tools import ask_claude, pilot, power
    power.halt()
    pilot.halt("Stopped, sir.")
    ask_claude.stop()
    return True


def _close_later(gen) -> None:
    """Close a stopped turn's generator once its worker thread lets go of it."""
    import time as _t
    for _ in range(60):
        try:
            gen.close()
            return
        except ValueError:                  # "generator already executing"
            _t.sleep(0.5)


async def _turn(origin: WebSocket, user_input: str) -> None:
    from brain.nospeech import no_speech, SORRY
    from brain.persona import begin_turn, end_turn
    if no_speech(user_input):
        # A lone "." from a silent mic: apologise, never answer it.
        await _broadcast({"type": "token", "text": SORRY})
        await _broadcast({"type": "done", "speak": False, "listen": False}, skip=origin)
        try:
            await origin.send_json({"type": "done", "speak": True, "listen": False})
        except Exception:
            pass
        return
    await _broadcast({"type": "user", "text": user_input}, skip=origin)
    history = load_history(_session)
    full_reply, asked_at, first = "", time.monotonic(), None
    begin_turn()
    # The agent is synchronous and can take many seconds (tools, several
    # models); stepping it in a worker thread keeps the event loop free, so
    # the other device's socket and the HTTP API stay responsive meanwhile.
    gen = stream_final(user_input, history, interface="text")
    try:
        while True:
            item = await asyncio.to_thread(next, gen, None)
            if item is None:
                break
            kind, text = item
            if kind == "meta":
                print(f"[Jarvis] {datetime.now():%H:%M:%S} tool: {text}")
                from tools import pointer
                pointer.doing(text)          # his cursor moves for whatever he does on the laptop
                await _broadcast({"type": "tool", "tool": text})
            elif kind == "card":
                # Straight to the screen, untouched by the model. The spoken
                # reply that follows is deliberately a headline, not a reading
                # of this table.
                await _broadcast({"type": "card", "card": text})
            else:
                full_reply += text
                first = first or time.monotonic() - asked_at
                await _broadcast({"type": "token", "text": text})
    except asyncio.CancelledError:
        # Stopped by sir. Nothing of this half-answer is saved or spoken.
        print(f"[Jarvis] stopped by him after {time.monotonic() - asked_at:.1f}s")
        threading.Thread(target=_close_later, args=(gen,), daemon=True).start()
        raise
    except Exception as e:
        print(f"[Jarvis] turn failed: {type(e).__name__}: {e}"[:300])
        await _broadcast({"type": "error", "message": str(e)})
        return
    finally:
        end_turn()
    full_reply = _clean_reply(full_reply)
    print(f"[Jarvis] answered: first word {first or 0:.1f}s, all {time.monotonic() - asked_at:.1f}s, {len(full_reply.split())} words")
    save_message("user", user_input, _session)
    save_message("assistant", full_reply, _session)
    # If the reply ends with a question mark, suggest the client re-open the mic
    # for a few seconds. Not for Hindi "?" alone, which Devanagari uses too.
    from brain import demo
    expects_answer = bool(full_reply.rstrip().endswith(("?", "？", "॥"))) or demo.listening()
    await _broadcast({"type": "done", "speak": False, "listen": expects_answer}, skip=origin)
    try:
        await origin.send_json({"type": "done", "speak": True, "listen": expects_answer})
    except Exception:
        pass


# The agent occasionally echoed the raw tool-return format (an MCP-style list
# of content blocks) at the start of a reply. Strip it, so sir never sees it.
import re as _re
_TOOL_LEAK = _re.compile(r"^\s*\[\s*\{\s*['\"]content['\"]\s*:.*?\}\s*\]\s*", _re.DOTALL)


def _clean_reply(text: str) -> str:
    text = _TOOL_LEAK.sub("", text or "")
    return text.lstrip()


# Serve the built React app (frontend/dist, produced by `npm run build`)
# directly from this same server — mounted last, after every /api and /ws
# route above, so it only ever catches requests those don't handle.
_DIST_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend", "dist")
_frontend_built = os.path.isfile(os.path.join(_DIST_DIR, "index.html"))


class _Frontend(StaticFiles):
    """The phone app's WebView cached index.html heuristically, so a rebuilt
    frontend could take hours to reach it. The page must always be
    revalidated; the hashed files under /assets can be cached for good."""
    async def get_response(self, path, scope):
        res = await super().get_response(path, scope)
        res.headers["Cache-Control"] = ("public, max-age=31536000, immutable"
                                        if path.replace("\\", "/").startswith("assets/")
                                        else "no-cache")
        return res


if _frontend_built:
    app.mount("/", _Frontend(directory=_DIST_DIR, html=True), name="frontend")


def run():
    from config import enable_utf8_console
    enable_utf8_console()
    import uvicorn
    if not is_brain_alive():
        print("[Jarvis] Brain offline — no provider in the chain answered.")
        print("          Add a free key to jarvis/.env: GROQ_API_KEY from")
        print("          https://console.groq.com/keys is instant and needs no card.")
        print("          Then run  python -m brain.doctor  to confirm.")
        return
    print(f"[Jarvis] Web backend starting at http://127.0.0.1:{WEB_PORT}")
    if _frontend_built:
        print(f"[Jarvis] Full UI available at http://127.0.0.1:{WEB_PORT}")
    else:
        print("[Jarvis] Frontend not built yet — API only. Run:  cd frontend && npm run build")
    uvicorn.run(app, host=WEB_HOST, port=WEB_PORT)
