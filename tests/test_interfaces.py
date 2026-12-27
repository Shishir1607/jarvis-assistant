# Consolidated Web API/WebSocket, BLE bridge & laptop voice interface tests.


# ── from test_web.py ──────────────────────────────────────────────────────────

# tests/test_web.py
# The web server is the door the desktop and phone apps come through. It used to
# bind 0.0.0.0 with no authentication and CORS "*": any website sir visited could
# make his own browser ask Jarvis to read .env and return the keys. These tests
# keep that door shut.
import pytest
from fastapi.testclient import TestClient

from interfaces import web
from interfaces.web import app, ACCESS_TOKEN

H = {"x-jarvis-token": ACCESS_TOKEN}


@pytest.fixture
def client(monkeypatch, tmp_path):
    web._PAIR.update(code=None, expires=0, failures=0)
    web._FAILS.clear()
    web._LOCKED_UNTIL[0] = 0.0
    monkeypatch.setattr(web, "_SECURITY_LOG", str(tmp_path / "security.log"))
    monkeypatch.setattr(web, "_ACCESS_LOG", str(tmp_path / "access.log"))
    return TestClient(app)


def test_api_refuses_requests_without_the_token(client):
    assert client.get("/api/history").status_code == 401
    assert client.get("/api/history", headers={"x-jarvis-token": "guess"}).status_code == 401


def test_api_works_with_the_token(client):
    assert client.get("/api/history", headers=H).status_code == 200


def test_other_websites_cannot_read_responses(client):
    r = client.get("/api/history", headers={"Origin": "https://evil.example", **H})
    assert r.headers.get("access-control-allow-origin") is None


def test_dev_server_origin_is_still_allowed(client):
    r = client.get("/api/history", headers={"Origin": "http://localhost:5173", **H})
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"


@pytest.mark.parametrize("url,accepted", [
    ("/ws/chat", False), ("/ws/chat?token=nope", False), (f"/ws/chat?token={ACCESS_TOKEN}", True),
])
def test_websocket_requires_the_token(client, url, accepted):
    try:
        with client.websocket_connect(url):
            got = True
    except Exception:
        got = False
    assert got is accepted


def test_only_a_paired_device_can_issue_a_pairing_code(client):
    assert client.post("/api/pair/new").status_code == 401
    assert client.post("/api/pair/new", headers=H).status_code == 200


def test_pairing_code_is_exchanged_for_the_token_once(client):
    code = client.post("/api/pair/new", headers=H).json()["code"]
    r = client.post("/api/pair", json={"code": code})
    assert r.status_code == 200 and r.json()["token"] == ACCESS_TOKEN
    assert client.post("/api/pair", json={"code": code}).status_code == 403


def test_pairing_code_dies_after_five_wrong_guesses(client):
    code = client.post("/api/pair/new", headers=H).json()["code"]
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        client.post("/api/pair", json={"code": wrong})
    assert client.post("/api/pair", json={"code": code}).status_code == 403


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_no_public_map_of_the_api(client, path):
    """Over Funnel these would list every endpoint to anyone."""
    assert "openapi" not in client.get(path).text.lower()


def test_a_flood_of_wrong_tokens_locks_out_guessers_not_sir(client):
    for _ in range(web.FAIL_LIMIT):
        client.get("/api/history", headers={"x-jarvis-token": "guess"})
    assert client.get("/api/history", headers={"x-jarvis-token": "guess"}).status_code == 429
    assert client.post("/api/pair", json={"code": "123456"}).status_code == 429
    assert client.get("/api/history", headers=H).status_code == 200
    assert "rejected /api/history" in open(web._SECURITY_LOG, encoding="utf-8").read()


def test_security_headers(client):
    r = client.get("/api/history", headers=H)
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_server_binds_localhost_by_default(monkeypatch):
    monkeypatch.delenv("JARVIS_WEB_HOST", raising=False)
    import importlib
    import config
    assert importlib.reload(config).WEB_HOST == "127.0.0.1"


@pytest.mark.parametrize("path", [".env", r"C:\Users\someone\.ssh\id_rsa",
                                   r"D:\keys\server.pem", r"C:\Users\someone\AppData\x.json"])
def test_secrets_are_never_read(path):
    from tools.filesystem import read_file
    assert read_file(path).startswith("I will not read that")


def test_a_turn_on_one_device_shows_live_on_the_other(client, monkeypatch):
    """Phone and laptop share one conversation; only the asker speaks."""
    def fake_stream(user_input, history, on_tool=None, interface="text"):
        yield ("meta", "search_jobs")
        yield ("token", "Two ")
        yield ("token", "openings.")
    monkeypatch.setattr(web, "stream_final", fake_stream)
    monkeypatch.setattr(web, "save_message", lambda *a: None)
    url = f"/ws/chat?token={ACCESS_TOKEN}"
    # One shared event loop for both sockets, as under uvicorn.
    with TestClient(app) as c, c.websocket_connect(url) as phone, c.websocket_connect(url) as laptop:
        phone.send_json({"message": "any new jobs?"})
        seen_laptop = [laptop.receive_json() for _ in range(5)]
        seen_phone = [phone.receive_json() for _ in range(4)]
    assert seen_laptop[0] == {"type": "user", "text": "any new jobs?"}
    assert [m["type"] for m in seen_laptop[1:]] == ["tool", "token", "token", "done"]
    assert seen_laptop[-1]["speak"] is False
    assert [m["type"] for m in seen_phone] == ["tool", "token", "token", "done"]
    assert seen_phone[-1]["speak"] is True


def test_the_brief_is_told_once_not_on_every_open(client, monkeypatch, tmp_path):
    import tools.brief as b
    monkeypatch.setattr(b, "_SHOWN", str(tmp_path / "shown.json"))
    monkeypatch.setattr(b, "gather", lambda: {"missed_reminders": [], "tasks_today": [], "minutes_today": 0})
    monkeypatch.setattr(b, "render", lambda d=None: "Hello, sir.\n2 tasks due today.")
    monkeypatch.setattr(b, "spoken", lambda d=None: "Hello, sir. 2 tasks.")
    first = client.get("/api/brief", headers=H).json()
    again = client.get("/api/brief", headers=H).json()       # e.g. the phone, an hour later
    assert first["screen"] and first["spoken"]
    assert again["screen"] == "" and again["spoken"] == ""
    monkeypatch.setattr(b, "render", lambda d=None: "Hello, sir.\n1 task due today.")
    assert client.get("/api/brief", headers=H).json()["screen"]   # something changed


# ── from test_ble_bridge.py ──────────────────────────────────────────────────────────

import asyncio

from interfaces import ble


def _bridge(monkeypatch):
    b = ble.Bridge("right-token")
    sent = []

    async def send(obj):
        sent.append(obj)

    async def no_ws():
        b.ws = None

    b.send = send
    b._open_ws = no_ws
    monkeypatch.setattr("interfaces.lan.wifi_name", lambda: "Home-WiFi")
    return b, sent


def test_wrong_token_is_refused_and_nothing_else_is_served(monkeypatch):
    b, sent = _bridge(monkeypatch)
    asyncio.run(b._handle({"t": "auth", "token": "wrong"}))
    assert sent[-1]["ok"] is False and not b.authed
    asyncio.run(b._handle({"t": "get", "id": 1, "path": "/api/history"}))
    assert sent[-1] == {"t": "auth", "ok": False}          # no data before auth


def test_right_token_reports_the_laptop_wifi(monkeypatch):
    b, sent = _bridge(monkeypatch)
    asyncio.run(b._handle({"t": "auth", "token": "right-token"}))
    assert sent[-1]["ok"] is True and sent[-1]["wifi"] == "Home-WiFi" and b.authed


def test_only_listed_endpoints_are_relayed(monkeypatch):
    b, sent = _bridge(monkeypatch)
    b.authed = True
    asyncio.run(b._handle({"t": "post", "id": 7, "path": "/api/pair/new"}))
    assert sent[-1] == {"t": "res", "id": 7, "status": 404, "body": {}}


class _FakeHttp:
    """Stands in for httpx.AsyncClient; records what the bridge sent to Jarvis."""
    calls = []

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, headers=None, json=None, files=None):
        _FakeHttp.calls.append({"url": url, "headers": headers, "json": json, "files": files})

        class R:
            status_code = 200
            content = b"ID3-mp3-bytes" if url.endswith("/api/speak") else b""

            def json(self):
                return {"text": "Open Chrome."}
        return R()


def test_voice_travels_over_bluetooth_to_the_same_endpoints(monkeypatch):
    """Bluetooth used the phone's own recogniser and voice. Now the recording goes to /api/listen and each
    sentence comes from /api/speak, as on Wi-Fi."""
    import base64
    import httpx
    b, sent = _bridge(monkeypatch)
    b.authed = True
    _FakeHttp.calls = []
    monkeypatch.setattr(httpx, "AsyncClient", _FakeHttp)

    audio = b"\x00\x00\x00\x1cftypM4A fake aac"
    asyncio.run(b._handle({"t": "listen", "id": 3, "fmt": "m4a",
                           "b64": base64.b64encode(audio).decode()}))
    call = _FakeHttp.calls[-1]
    assert call["url"].endswith("/api/listen")
    assert call["files"]["audio"] == ("speech.m4a", audio, "audio/mp4")
    assert call["headers"]["x-jarvis-token"] == "right-token"
    assert sent[-1] == {"t": "res", "id": 3, "status": 200, "body": {"text": "Open Chrome."}}

    asyncio.run(b._handle({"t": "speak", "id": 4, "text": "It is 8:15 AM, sir."}))
    assert _FakeHttp.calls[-1]["url"].endswith("/api/speak")
    assert _FakeHttp.calls[-1]["json"] == {"text": "It is 8:15 AM, sir."}
    assert base64.b64decode(sent[-1]["b64"]) == b"ID3-mp3-bytes" and sent[-1]["status"] == 200


def test_damaged_or_odd_recordings_are_refused(monkeypatch):
    b, sent = _bridge(monkeypatch)
    b.authed = True
    asyncio.run(b._handle({"t": "listen", "id": 5, "fmt": "exe", "b64": "AAAA"}))
    assert sent[-1]["status"] == 400
    asyncio.run(b._handle({"t": "listen", "id": 6, "fmt": "m4a", "b64": "not base64!!"}))
    assert sent[-1]["status"] == 400


def test_voice_needs_sign_in_first(monkeypatch):
    b, sent = _bridge(monkeypatch)
    asyncio.run(b._handle({"t": "speak", "id": 1, "text": "hello"}))
    assert sent[-1] == {"t": "auth", "ok": False}


def test_framing_splits_on_newlines(monkeypatch):
    b, sent = _bridge(monkeypatch)
    got = []

    async def handle(msg):
        got.append(msg)

    b._handle = handle

    class Req:
        value = b'{"t":"a"}\n{"t":'
        def respond(self):
            pass

    class Args:
        async def get_request_async(self):
            return Req()

    class Deferral:
        def complete(self):
            pass

    async def run():
        await b._take_write(Args(), Deferral())
        Req.value = b'"b"}\n'
        await b._take_write(Args(), Deferral())

    monkeypatch.setattr(ble, "_bytes", lambda v: v)
    asyncio.run(run())
    assert got == [{"t": "a"}, {"t": "b"}]


# ── from test_laptop_voice.py ──────────────────────────────────────────────────────────

# tests/test_laptop_voice.py — laptop voice mode speaks in Jarvis's Pocket TTS
# voice by asking the running server, and still talks if the server is down.
import os
from types import SimpleNamespace as NS

import pytest

voice = pytest.importorskip("interfaces.voice")


class FakeMusic:
    def __init__(self):
        self.loaded = []

    def load(self, p):
        self.loaded.append(open(p, "rb").read())

    def play(self): pass
    def get_busy(self): return False
    def unload(self): pass
    def stop(self): pass


@pytest.fixture
def fake_audio(monkeypatch, tmp_path):
    music = FakeMusic()
    monkeypatch.setattr(voice, "pygame", NS(mixer=NS(init=lambda: None, quit=lambda: None,
                                                     music=music),
                                            time=NS(Clock=lambda: NS(tick=lambda n: None))))
    monkeypatch.setattr(voice, "_CACHE_DIR", str(tmp_path))
    return music


@pytest.fixture
def no_gemini(monkeypatch):
    """The stand-in voices (Pocket / edge-tts) when Gemini's voice is off or spent."""
    from tools import voice_gemini
    monkeypatch.setattr(voice_gemini, "ENGINE", "edge")


def test_uses_the_servers_gemini_voice_and_caches_it(fake_audio, monkeypatch):
    """one voice everywhere, Gemini's."""
    from tools import voice_gemini
    monkeypatch.setattr(voice_gemini, "ENGINE", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    calls = []
    monkeypatch.setattr(voice, "_server_voice",
                        lambda t: (calls.append(t), (b"GEM", f"gemini:{voice_gemini.VOICE}"))[1])
    voice.speak("Done, sir.", cached=True)
    voice.speak("Done, sir.", cached=True)
    assert fake_audio.loaded == [b"GEM", b"GEM"] and calls == ["Done, sir."]


def test_uses_the_servers_jarvis_voice_and_caches_it(fake_audio, monkeypatch, tmp_path, no_gemini):
    from tools import voice_pocket
    monkeypatch.setattr(voice_pocket, "VOICE", "stuart_bell")
    calls = []
    monkeypatch.setattr(voice, "_server_voice",
                        lambda t: (calls.append(t), (b"POCKET", "pocket:stuart_bell"))[1])
    voice.speak("Done, sir.", cached=True)
    voice.speak("Done, sir.", cached=True)
    assert fake_audio.loaded == [b"POCKET", b"POCKET"]
    assert calls == ["Done, sir."]                      # second time from disk


def test_edge_audio_from_a_loading_server_is_not_cached(fake_audio, monkeypatch, tmp_path):
    from tools import voice_pocket
    monkeypatch.setattr(voice_pocket, "VOICE", "stuart_bell")
    monkeypatch.setattr(voice, "_server_voice", lambda t: (b"EDGE", "edge"))
    voice.speak("Done, sir.", cached=True)
    assert fake_audio.loaded == [b"EDGE"] and os.listdir(tmp_path) == []


def test_default_voice_is_the_previous_one_and_is_cached(fake_audio, monkeypatch, tmp_path, no_gemini):
    from tools import voice_pocket
    assert not voice_pocket.enabled()
    calls = []
    monkeypatch.setattr(voice, "_server_voice",
                        lambda t: (calls.append(t), (b"EDGE", "edge"))[1])
    voice.speak("Done, sir.", cached=True)
    voice.speak("Done, sir.", cached=True)
    assert fake_audio.loaded == [b"EDGE", b"EDGE"] and calls == ["Done, sir."]


def test_server_down_falls_back_to_edge(fake_audio, monkeypatch):
    monkeypatch.setattr(voice, "_server_voice", lambda t: (None, ""))

    class Comm:
        def __init__(self, text, voice): pass
        async def save(self, path):
            open(path, "wb").write(b"EDGE-DIRECT")
    monkeypatch.setattr(voice.edge_tts, "Communicate", Comm)
    voice.speak("Hello, sir.")
    assert fake_audio.loaded == [b"EDGE-DIRECT"]


def test_a_tap_on_the_icon_cancels_a_slow_turn(client, monkeypatch):
    """if Jarvis takes too long, sir taps the icon and the turn stops: nothing is saved or spoken, and
    every device is told so."""
    import time as _t
    saved = []

    def slow_stream(user_input, history, on_tool=None, interface="text"):
        yield ("meta", "web_search")
        for _ in range(100):
            _t.sleep(0.05)
            yield ("token", "word ")
    monkeypatch.setattr(web, "stream_final", slow_stream)
    monkeypatch.setattr(web, "save_message", lambda *a: saved.append(a))
    url = f"/ws/chat?token={ACCESS_TOKEN}"
    with TestClient(app) as c, c.websocket_connect(url) as phone, c.websocket_connect(url) as laptop:
        laptop.send_json({"message": "take your time"})
        assert phone.receive_json()["type"] == "user"
        assert phone.receive_json()["type"] == "tool"
        laptop.send_json({"cancel": True})
        seen = []
        while not seen or seen[-1]["type"] != "cancelled":
            seen.append(phone.receive_json())
        assert seen[-1] == {"type": "cancelled"}
        assert not any(m["type"] == "done" for m in seen)
        # and the next question still works
        monkeypatch.setattr(web, "stream_final", lambda *a, **k: iter([("token", "Hello.")]))
        laptop.send_json({"message": "again"})
        kinds = []
        while "done" not in kinds:
            kinds.append(phone.receive_json()["type"])
    assert saved == [("user", "again", web._session), ("assistant", "Hello.", web._session)] or \
        [s[0] for s in saved] == ["user", "assistant"]


def test_a_lone_full_stop_gets_an_apology_not_the_brain(client, monkeypatch):
    called = []
    monkeypatch.setattr(web, "run_agent", lambda *a, **k: called.append(a) or "brain")
    monkeypatch.setattr(web, "stream_final", lambda *a, **k: called.append(a) or iter([("token", "brain")]))
    monkeypatch.setattr(web, "save_message", lambda *a: called.append(("saved",) + a))
    r = client.post("/api/chat", json={"message": "."}, headers=H)
    assert r.json()["reply"] == "Sorry, I didn't catch that, sir."
    url = f"/ws/chat?token={ACCESS_TOKEN}"
    with TestClient(app) as c, c.websocket_connect(url) as ws:
        ws.send_json({"message": " . "})
        kinds = []
        while not kinds or kinds[-1]["type"] != "done":
            kinds.append(ws.receive_json())
    assert kinds[0] == {"type": "token", "text": "Sorry, I didn't catch that, sir."}
    assert kinds[-1]["speak"] is True
    assert called == []                       # no model call, nothing saved to the history


def test_listen_reports_silence_as_empty_text(client, monkeypatch):
    monkeypatch.setattr(web, "_transcribe_upload", lambda raw, name="x": ".")
    r = client.post("/api/listen", files={"audio": ("s.wav", b"RIFFxxxx", "audio/wav")}, headers=H)
    assert r.json() == {"text": "", "nospeech": True}


def test_the_phone_can_report_how_smoothly_it_draws():
    """"it is moving 1 frame per second"; the phone's own figures now reach the laptop."""
    from interfaces import web
    assert web.phone_perf(web.PhonePerf(line="fps 60 of 60\nx" + "y" * 400)) == {"ok": True}
    text = open(web._PHONE_PERF_LOG, encoding="utf-8").read()
    assert "fps 60 of 60 x" in text and text.count("\n") == 1 and len(text) < 240
