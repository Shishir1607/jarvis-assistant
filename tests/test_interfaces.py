"""The doors: web, phone, relay, laptop window, and the voices."""
import asyncio
import ctypes
import hashlib
import importlib.util
import json
import os
import sys
import threading
import time
import types
import pytest
from fastapi.testclient import TestClient
from interfaces import ble
from interfaces import power_state, remote
from interfaces import web
from interfaces.web import app, ACCESS_TOKEN
from tools import voice_gemini as vg
from types import SimpleNamespace as NS
from unittest.mock import MagicMock


# ── from test_web.py ──────────────────────────────────────────────────────────

# tests/test_web.py
# The web server is the door the desktop and phone apps come through. It used to
# bind 0.0.0.0 with no authentication and CORS "*": any website sir visited could
# make his own browser ask Jarvis to read .env and return the keys. These tests
# keep that door shut.


H = {"x-jarvis-token": ACCESS_TOKEN}


@pytest.fixture
def client(monkeypatch, tmp_path):
    web._PAIR.update(code=None, expires=0, failures=0)
    web._FAILS.clear()
    web._LOCKED_UNTIL[0] = 0.0
    monkeypatch.setattr(web, "_SECURITY_LOG", str(tmp_path / "security.log"))
    monkeypatch.setattr(web, "_ACCESS_LOG", str(tmp_path / "access.log"))
    return TestClient(app)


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


def test_server_binds_localhost_by_default(monkeypatch):
    monkeypatch.delenv("JARVIS_WEB_HOST", raising=False)
    import importlib
    import config
    assert importlib.reload(config).WEB_HOST == "127.0.0.1"


def test_secrets_are_never_read():
    for path in [".env", r"C:\Users\someone\.ssh\id_rsa",
                                       r"D:\keys\server.pem", r"C:\Users\someone\AppData\x.json"]:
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


def test_the_api_needs_the_token_and_tells_other_sites_nothing(client):
    assert client.get("/api/history").status_code == 401
    assert client.get("/api/history", headers={"x-jarvis-token": "guess"}).status_code == 401
    r = client.get("/api/history", headers=H)
    assert r.status_code == 200
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
    for origin, allowed in (("https://evil.example", None), ("http://localhost:5173", "http://localhost:5173")):    # the dev server is his
        r = client.get("/api/history", headers={"Origin": origin, **H})
        assert r.headers.get("access-control-allow-origin") == allowed


KEY = bytes(range(32))


def test_seal_opens_once_and_only_for_the_right_direction():
    o = remote.Opener(KEY, "up")
    packet = remote.seal(KEY, "up", b'{"t":"ping"}\n')
    assert b"ping" not in packet
    assert o.open(packet) == b'{"t":"ping"}\n'
    assert o.open(packet) is None                                    # replayed
    assert remote.Opener(KEY, "down").open(packet) is None           # reflected back
    assert remote.Opener(bytes(32), "up").open(packet) is None       # another key
    p = remote.seal(KEY, "up", b"x\n")
    assert o.open(p[:-1] + bytes([p[-1] ^ 1])) is None
    assert o.open(remote.seal(KEY, "up", b"x\n", now=time.time() - 600)) is None   # stale


def test_mqtt_packets_survive_being_split_and_joined():
    data = remote.mqtt_publish("a/b", b"x" * 500) + remote.mqtt_publish("c", b"y", retain=True)
    buf, got = bytearray(), []
    for i in range(0, len(data), 7):
        buf += data[i:i + 7]
        got += list(remote.mqtt_take(buf))
    assert [(k, len(b)) for k, b in got] == [(0x30, 505), (0x31, 4)]


def test_a_phone_message_reaches_the_bridge_and_the_reply_is_sealed():
    async def go():
        relay = remote.Relay("secret", KEY, remote.BROKERS[0])
        sent = []

        class Sock:
            async def send(self, data):
                sent.append(bytearray(data))

        relay.sock = Sock()
        line = json.dumps({"t": "get", "id": 1, "path": "/api/history"}).encode() + b"\n"
        name = relay.up.encode()
        relay.on_packet(len(name).to_bytes(2, "big") + name + remote.seal(KEY, "up", line))
        await asyncio.sleep(0.5)
        (_, body), = remote.mqtt_take(sent[0])
        n = int.from_bytes(body[:2], "big")
        assert body[2:2 + n].decode() == relay.down
        reply = remote.Opener(KEY, "down").open(body[2 + n:])
        assert json.loads(reply) == {"t": "auth", "ok": False}       # not signed in: nothing done

    asyncio.run(go())


def test_power_states(monkeypatch):
    monkeypatch.setattr(power_state, "ending", lambda: "restarting")
    assert power_state.state_for(0x218, 0x4) == "sleeping"
    assert power_state.state_for(0x218, 0x12) == "awake"
    assert power_state.state_for(0x11, 0) == "restarting"
    assert power_state.state_for(0x16, 0) == "awake"                 # called off
    assert power_state.state_for(0x200, 0) is None


def test_what_the_phone_did_alone_joins_the_laptop_once(tmp_path, monkeypatch):
    from interfaces import sync
    said, facts, rem = [], [], []
    monkeypatch.setattr("brain.memory.save_message", lambda *a: said.append(a))
    monkeypatch.setattr("brain.profile.remember", lambda *a, **k: facts.append(a))
    monkeypatch.setattr("tools.reminders.set_at", lambda *a: rem.append(a))
    items = [{"id": "1", "kind": "turn", "role": "user", "text": "hello"},
             {"id": "2", "kind": "fact", "key": "tea", "value": "no sugar"},
             {"id": "3", "kind": "reminder", "text": "call", "at": "2099-01-01T09:00:00"},
             {"id": "4", "kind": "reminder", "text": "old", "at": "2001-01-01T09:00:00"},
             {"kind": "turn"}, "rubbish"]
    path = str(tmp_path / "s.json")
    assert sync.take(items, "app", path) == ["1", "2", "3", "4"]
    assert sync.take(items, "app", path) == ["1", "2", "3", "4"]      # the answer was lost: again
    assert (len(said), len(facts), len(rem)) == (1, 1, 1)


def test_a_shut_lid_is_sleep_when_it_sleeps(monkeypatch):
    # Modern Standby sent no SUSPEND, and the phone went on looking for the laptop.
    monkeypatch.setattr(power_state, "_lid", {"sleeps": True, "shut": False})
    assert power_state.lid(True) is None                       # what Windows says at start-up
    assert power_state.lid(False) == "sleeping"
    assert power_state.state_for(0x218, 0x12) is None          # it only stirred
    assert power_state.lid(True) == "awake"
    monkeypatch.setattr(power_state, "_lid", {"sleeps": False, "shut": False})
    assert power_state.lid(False) is None                      # his setting keeps it awake
    assert power_state.state_for(0x218, 0x12) == "awake"


APP_KEY = {"x-jarvis-token": web.ACCESS_TOKEN}


@pytest.fixture
def phone_client(monkeypatch, tmp_path):
    monkeypatch.setattr(web, "_APK", tmp_path / "Jarvis.apk")
    return TestClient(web.app)


def test_the_app_is_offered_with_its_fingerprint(phone_client):
    web._APK.write_bytes(b"an app")
    about = {"version": "9.9.9", "size": 6, "sha256": hashlib.sha256(b"an app").hexdigest()}
    web._APK.with_name("Jarvis.apk.json").write_text(json.dumps(about), encoding="utf-8")
    assert phone_client.get("/api/phone/app", headers=APP_KEY).json() == about
    assert phone_client.get("/api/phone/app/file", headers=APP_KEY).content == b"an app"
    web._APK.write_bytes(b"half")                                 # being rebuilt: not offered
    assert phone_client.get("/api/phone/app", headers=APP_KEY).json() == {}
    assert phone_client.get("/api/phone/app/file", headers=APP_KEY).status_code == 404


def test_only_a_paired_phone_may_have_it(phone_client, monkeypatch):
    monkeypatch.setattr(web, "_record_failure", lambda r: None)
    for path in ("/api/phone/app", "/api/phone/app/file"):
        assert phone_client.get(path).status_code == 401


def test_a_model_cannot_claim_a_shutdown(providers):
    from brain import llm
    providers[0].reset("I've sent the shutdown command; the laptop will power off shortly.")
    said = llm.run_agent("tell the laptop it may shut down once everyone has gone home", [])
    assert "Nothing has been switched off" in said


def test_a_guest_asking_for_the_laptop_is_refused_in_code():
    from brain import demo
    for t in ("Shut down the laptop", "please restart the computer", "read my clipboard", "Set the volume to 100", "what's on my calendar today?"):
        assert demo._his_alone(t), t
    for t in ("What's the weather in Mumbai?", "Tell me a joke", "How tall is Mount Everest?", "Turn the lights red"):
        assert not demo._his_alone(t), t


def test_a_plain_sum_in_calculator_needs_no_model():
    from tools.pilot import _sum
    assert _sum("work out 48 times 25") == ("48", "*", "25")
    assert _sum("subtract 5 from 1,020") == ("1020", "-", "5")
    assert _sum("find the square root of 9") is None and _sum("divide 5 by 0") is None


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ME, OTHER, CLAUDE = os.getpid(), 900001, 900002
EXE = r"d:\jarvis\jarvis.exe"


@pytest.fixture
def laptop_app(monkeypatch):
    """A fresh jarvis_app with a fake webview, fake Windows and no .env read."""
    monkeypatch.setitem(sys.modules, "webview", MagicMock())
    monkeypatch.setenv("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "")
    spec = importlib.util.spec_from_file_location(
        "jarvis_app_under_test", os.path.join(ROOT, "app", "jarvis_app.py"))
    mod = importlib.util.module_from_spec(spec)
    # The module reads .env while loading; hide the file from it.
    mod.open = MagicMock(side_effect=OSError)
    spec.loader.exec_module(mod)
    mod.user32, mod.kernel32 = MagicMock(), MagicMock()
    mod.start_server = MagicMock()
    mod.program_of = lambda pid: {ME: EXE, OTHER: EXE}.get(pid, r"c:\claude\claude.exe")
    return mod


def _mutex(laptop_app, handle, error):
    def create(*_):
        ctypes.set_last_error(error)
        return handle
    laptop_app.kernel32.CreateMutexW.side_effect = create


@pytest.mark.parametrize("handle, error, first", [
    (1, 0, True),          # nobody has it
    (1, 183, False),       # already exists
    (None, 5, False),      # held by a copy running as administrator
    (None, 8, True),       # some other failure: still open Jarvis
])
def test_first_copy(laptop_app, handle, error, first):
    _mutex(laptop_app, handle, error)
    assert laptop_app.first_copy() is first


def test_real_mutex_is_seen_the_second_time(laptop_app):
    laptop_app.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    laptop_app.kernel32.CreateMutexW.restype = ctypes.c_void_p
    laptop_app.MUTEX = f"Local\\JarvisTest{ME}"                 # never the real app's name
    assert laptop_app.first_copy() is True
    assert laptop_app.first_copy() is False


def test_finds_main_window_not_orb_or_other_programs(laptop_app):
    laptop_app.visible_windows = lambda: [(1, CLAUDE, "Jarvis"), (2, OTHER, "Jarvis Mini"),
                                   (3, ME, "Jarvis"), (4, OTHER, "Jarvis")]
    assert laptop_app.running_window() == 4


def test_no_match_without_the_same_program(laptop_app):
    laptop_app.visible_windows = lambda: [(1, CLAUDE, "Jarvis"), (2, OTHER, "Jarvis Mini")]
    assert laptop_app.running_window() is None
    # Two unreadable paths are both "", which must not count as the same program.
    laptop_app.program_of = lambda pid: ""
    laptop_app.visible_windows = lambda: [(1, OTHER, "Jarvis")]
    assert laptop_app.running_window() is None


@pytest.mark.parametrize("minimised", [True, False])
def test_bring_forward_restores_only_when_minimised(laptop_app, minimised):
    laptop_app.user32.IsIconic.return_value = minimised
    laptop_app.bring_forward(4)
    assert laptop_app.user32.ShowWindow.called is minimised
    laptop_app.user32.SetForegroundWindow.assert_called_once_with(4)


@pytest.mark.parametrize("hwnd", [4, None])
def test_second_launch_never_opens_a_window(laptop_app, hwnd):
    laptop_app.first_copy = lambda: False
    laptop_app.running_window = lambda: hwnd
    laptop_app.bring_forward = MagicMock()
    laptop_app.main()
    assert laptop_app.bring_forward.called is bool(hwnd)
    laptop_app.start_server.assert_not_called()
    laptop_app.webview.create_window.assert_not_called()
    laptop_app.webview.start.assert_not_called()


def test_first_launch_opens_and_closing_main_closes_the_orb(laptop_app):
    main_win, mini = types.SimpleNamespace(events=types.SimpleNamespace(closed=[])), MagicMock()

    class Closed(list):
        def __iadd__(self, func):                        # pywebview's "event += handler"
            self.append(func)
            return self

    main_win.events.closed = Closed()
    laptop_app.first_copy = lambda: True
    laptop_app.webview.create_window.side_effect = [main_win, mini]
    laptop_app.main()
    laptop_app.webview.start.assert_called_once()
    mini.destroy.assert_not_called()
    for func in main_win.events.closed:
        func()
    mini.destroy.assert_called_once()


def test_small_jarvis_does_not_flicker_when_chrome_opens(laptop_app):
    """"it used to close and reopen, close and reopen multiple times when it opens the web"."""
    who, seen, t = laptop_app.Presence(), [], 0.0
    # He starts thinking; Chrome opens (no title at first); showing him takes the focus; Chrome
    # comes back; he pauses between two sentences; then he is done.
    for title, state, seconds in (("Jarvis", "thinking", 1), ("", "thinking", 1), ("New Tab - Chrome", "thinking", 1),
                                  ("Jarvis Mini", "thinking", 2), ("", "speaking", 1), ("News - Chrome", None, 1),
                                  ("News - Chrome", "speaking", 3), ("News - Chrome", "idle", 2),
                                  ("News - Chrome", "speaking", 2), ("News - Chrome", "idle", 6)):
        for _ in range(int(seconds / 0.4) + 1):
            t += 0.4
            seen.append(who.update(t, title.lower(), state))
    changes = [b for a, b in zip([False] + seen, seen) if a != b]
    assert changes == [True, False]                     # he came once and left once


def test_small_jarvis_leaves_when_sir_comes_back_and_shows_over_a_jarvis_search(laptop_app):
    who = laptop_app.Presence()
    assert who.update(1, "jarvis - google search - chrome", "speaking")      # a web page about Jarvis
    assert who.update(2, "jarvis", "speaking") and not who.update(2.6, "jarvis", "speaking")


def test_small_jarvis_is_made_see_through_every_time_he_appears(laptop_app):
    """a grey box came back behind him, because Windows' backdrop had been put back."""
    laptop_app.dwmapi, laptop_app.gdi32 = MagicMock(), MagicMock()
    laptop_app.gdi32.CreateRectRgn.return_value = 1
    laptop_app.user32.FindWindowW.return_value = 7
    for _ in range(2):
        laptop_app.dwmapi.reset_mock()
        laptop_app.show_mini()
        asked = {c.args[1]: c.args[2]._obj.value for c in laptop_app.dwmapi.DwmSetWindowAttribute.call_args_list}
        assert asked[38] == 1 and asked[20] == 0
        assert laptop_app.dwmapi.DwmEnableBlurBehindWindow.called


def test_the_window_opens_wholly_on_the_screen(laptop_app):
    screen = (0, 0, 1920, 1032)
    assert laptop_app.fit((400, 300, 2200, 1440), screen) == (60, 0, 1800, 1032)
    left = (-2880, 0, 0, 1548)                                                # a second screen
    assert laptop_app.fit((-2000, 900, -200, 2040), left) == (-2340, 204, 1800, 1140)
    assert laptop_app.fit((100, 50, 1300, 810), screen) == (100, 50, 1200, 760)       # already fine: left alone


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


def test_the_phone_gets_what_its_own_brief_needs_but_never_the_calendar_link(monkeypatch):
    from datetime import datetime
    from interfaces import sync
    from tools import calendar_google as cal, weather
    at = datetime(2027, 1, 4, 10)
    monkeypatch.setattr(cal, "_link", lambda: "https://calendar.google.com/calendar/ical/x/private-abc/basic.ics")
    monkeypatch.setattr(cal, "_events", lambda a, b: [(at, False, "Lab")])
    monkeypatch.setattr(weather, "home", lambda: "Pune")
    monkeypatch.setattr(weather, "_place", lambda c: {"name": c, "latitude": 18.5, "longitude": 73.8})
    got = sync.for_brief()
    assert got["plans"]["events"] == [{"at": "2027-01-04T10:00:00", "whole": False, "title": "Lab"}]
    assert got["place"] == {"name": "Pune", "lat": 18.5, "lon": 73.8} and "private-" not in str(got)
    monkeypatch.setattr(cal, "_events", lambda a, b: "I couldn't reach Google Calendar just now, sir.")
    assert "plans" not in sync.for_brief()                  # the phone keeps the one it has
    monkeypatch.setattr(cal, "_link", lambda: "")
    assert sync.for_brief()["plans"] == {}                  # the link was forgotten: so is the calendar on the phone
