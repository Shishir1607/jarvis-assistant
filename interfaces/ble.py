# interfaces/ble.py — Jarvis over Bluetooth, for when phone and laptop share no Wi-Fi.
#
# The laptop advertises one Bluetooth Low Energy service. The phone connects,
# proves it holds the access token, and from then on this bridge relays its
# messages to the ordinary local Jarvis server (http/ws on 127.0.0.1), so the
# Bluetooth phone joins the same shared conversation as every other device.
#
# Voice too: the phone records with the same recorder as on Wi-Fi (AAC,
# a tenth of WAV's size) and the recording is transcribed here by the same
# /api/listen; each sentence of the reply is spoken by the same /api/speak and
# sent back as mp3. Earlier the phone used its own recogniser and voice over
# Bluetooth, which looked and sounded like a different assistant.
#
# Both characteristics demand an ENCRYPTED link, so Android pairs with the
# laptop the first time (one system prompt) and nothing travels in clear.
#
# Wire format, both directions: UTF-8 JSON objects, each ended by "\n", split
# into chunks that fit the link (JSON escapes newlines, so "\n" is a safe end).
#   phone -> laptop: {"t":"auth","token":…}
#                    {"t":"get"|"post","id":n,"path":"/api/…","body":{…}}
#                    {"t":"listen","id":n,"fmt":"m4a","b64":…}   (a recording)
#                    {"t":"speak","id":n,"text":…}                (one sentence)
#                    {"t":"ws","data":{…}}            (a chat message)
#   laptop -> phone: {"t":"auth","ok":bool,"wifi":…,"name":…}
#                    {"t":"res","id":n,"status":…,"body":…}       (get/post/listen)
#                    {"t":"res","id":n,"status":…,"b64":…}        (speak: mp3)
#                    {"t":"ws","data":{…}}            (what the chat socket said)
import base64
import asyncio
import hmac
import json
import os
import socket
import threading
import uuid

SERVICE = uuid.UUID("4a415256-4953-4c4e-4b00-000000000001")
RX = uuid.UUID("4a415256-4953-4c4e-4b00-000000000002")   # phone writes here
TX = uuid.UUID("4a415256-4953-4c4e-4b00-000000000003")   # laptop notifies here

LOCAL = f"127.0.0.1:{int(os.getenv('JARVIS_WEB_PORT', '8000'))}"
_ALLOWED = ("/api/wled", "/api/remote", "/api/sync", "/api/brief", "/api/history", "/api/history/clear", "/api/reminders",
            "/api/netinfo", "/api/desktop/open", "/api/brief/clear-missed", "/api/health")

status = {"state": "off", "detail": ""}


def _log(msg: str) -> None:
    """One line in data/logs/server.log per Bluetooth step. A phone that could
    not connect left no trace at all, so where it stopped was a guess."""
    import time
    try:
        print(f"[BLE {time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)
    except Exception:
        pass


def _buffer(data: bytes):
    from winrt.windows.storage.streams import DataWriter
    w = DataWriter()
    w.write_bytes(data)
    return w.detach_buffer()


def _bytes(buf) -> bytes:
    try:
        return bytes(buf)
    except TypeError:
        from winrt.windows.storage.streams import DataReader
        r = DataReader.from_buffer(buf)
        out = bytearray(buf.length)
        r.read_bytes(out)
        return bytes(out)


class Bridge:
    def __init__(self, token: str):
        self.token = token
        self.loop = None
        self.tx = None
        self.provider = None
        self.inbox = b""
        self.authed = False
        self.ws = None
        self.ws_task = None
        self.send_lock = None

    # ── GATT setup ────────────────────────────────────────────────────────────
    async def start(self):
        from winrt.windows.devices.bluetooth.genericattributeprofile import (
            GattCharacteristicProperties as P, GattLocalCharacteristicParameters,
            GattProtectionLevel, GattServiceProvider, GattServiceProviderAdvertisingParameters)
        self.loop = asyncio.get_running_loop()
        self.send_lock = asyncio.Lock()
        res = await GattServiceProvider.create_async(SERVICE)
        if res.service_provider is None:
            raise RuntimeError(f"Bluetooth service refused ({res.error})")
        self.provider = res.service_provider

        rxp = GattLocalCharacteristicParameters()
        rxp.characteristic_properties = P.WRITE | P.WRITE_WITHOUT_RESPONSE
        rxp.write_protection_level = GattProtectionLevel.ENCRYPTION_REQUIRED
        rx = (await self.provider.service.create_characteristic_async(RX, rxp)).characteristic
        rx.add_write_requested(self._on_write)

        txp = GattLocalCharacteristicParameters()
        txp.characteristic_properties = P.NOTIFY | P.READ
        txp.read_protection_level = GattProtectionLevel.ENCRYPTION_REQUIRED
        self.tx = (await self.provider.service.create_characteristic_async(TX, txp)).characteristic
        self.tx.add_subscribed_clients_changed(self._on_subscribers)

        adv = GattServiceProviderAdvertisingParameters()
        adv.is_connectable = True
        adv.is_discoverable = True
        self.adv = adv
        self.provider.add_advertisement_status_changed(self._on_adv_status)
        self.provider.start_advertising(adv)
        await asyncio.sleep(1)
        self._on_adv_status(self.provider, None)

    async def keep_advertising(self):
        """Check every 20 s and start it again."""
        while True:
            await asyncio.sleep(20)
            try:
                code = int(self.provider.advertisement_status)
                if code in (2, 4):
                    continue
                try:
                    self.provider.stop_advertising()
                except Exception:
                    pass
                self.provider.start_advertising(self.adv)
                await asyncio.sleep(1)
                _log("advertising restarted")
                self._on_adv_status(self.provider, None)
            except Exception as e:
                _log(f"could not restart advertising: {type(e).__name__}: {e}"[:200])

    _ADV_NAMES = {0: "created", 1: "stopped", 2: "advertising", 3: "aborted",
                  4: "advertising (partial)"}

    def _on_adv_status(self, sender, args):
        """Windows can stop advertising later (radio toggled, sleep); record it."""
        try:
            code = int(args.status) if args is not None else int(sender.advertisement_status)
        except Exception:
            code = int(sender.advertisement_status)
        state = self._ADV_NAMES.get(code, str(code))
        if state != status.get("state"):
            err = ""
            if args is not None and code == 3:
                try:
                    err = f" (error {args.error})"
                except Exception:
                    pass
            _log(f"advertising status: {state}{err}")
        status.update(state=state,
                      detail="advertising the Jarvis service" if code in (2, 4)
                      else "Windows is not advertising the Jarvis service")

    # ── events from Windows (arrive on its thread pool) ───────────────────────
    def _on_write(self, _sender, args):
        deferral = args.get_deferral()
        asyncio.run_coroutine_threadsafe(self._take_write(args, deferral), self.loop)

    async def _take_write(self, args, deferral):
        try:
            req = await args.get_request_async()
            data = _bytes(req.value)
            try:
                req.respond()                 # only needed for write-with-response
            except Exception:
                pass
        finally:
            deferral.complete()
        if not self.inbox and not self.authed:
            _log(f"first write from the phone ({len(data)} bytes)")
        import time as _time
        if not self.inbox:
            self._in_t0 = _time.monotonic()
        self.inbox += data
        if b"\n" in data and len(self.inbox) >= 1500:
            dt = max(_time.monotonic() - getattr(self, "_in_t0", _time.monotonic()), 1e-3)
            _log(f"received {len(self.inbox)} bytes in {dt:.2f}s = "
                 f"{len(self.inbox) / dt / 1024:.1f} KB/s from the phone")
        await self.feed(b"")

    async def feed(self, data: bytes):
        """Take bytes from the phone; act on every whole line."""
        self.inbox += data
        while b"\n" in self.inbox:
            line, self.inbox = self.inbox.split(b"\n", 1)
            if line.strip():
                try:
                    await self._handle(json.loads(line.decode("utf-8")))
                except (ValueError, UnicodeDecodeError):
                    _log("unreadable message from the phone")
                except Exception as e:
                    # Ran in a background future: without this, a failure here
                    # (e.g. the local chat socket refusing) vanished silently.
                    _log(f"handling a phone message failed: {type(e).__name__}: {e}"[:200])

    def _on_subscribers(self, sender, _args):
        n = len(list(sender.subscribed_clients))
        _log(f"phone {'subscribed' if n else 'unsubscribed'} ({n} client(s))")
        if not n:                                      # the phone went away
            asyncio.run_coroutine_threadsafe(self._reset(), self.loop)

    async def _reset(self):
        self.authed, self.inbox = False, b""
        if self.ws_task:
            self.ws_task.cancel()
        if self.ws:
            try:
                await self.ws.close()
            except Exception:
                pass
        self.ws = self.ws_task = None
        status.update(detail="advertising the Jarvis service")

    # ── messages from the phone ───────────────────────────────────────────────
    async def _handle(self, msg: dict):
        kind = msg.get("t")
        if kind == "auth":
            self.authed = bool(msg.get("token")) and hmac.compare_digest(
                str(msg["token"]), self.token)
            from interfaces import lan
            _log("sign-in " + ("accepted" if self.authed else "REFUSED (wrong or missing token)"))
            await self.send({"t": "auth", "ok": self.authed, "wifi": lan.wifi_name(),
                             "name": socket.gethostname()})
            if self.authed:
                status.update(detail="phone connected over Bluetooth")
                await self._open_ws()
                _log("chat relay open")
            return
        if not self.authed:
            await self.send({"t": "auth", "ok": False})
            return
        if kind in ("get", "post"):
            self._note = str(msg.get("path") or "")       # for the transfer log only
            await self.send(await self._http(kind, msg))
        elif kind == "listen":
            self._note = "/api/listen"
            await self.send(await self._listen(msg))
        elif kind == "speak":
            self._note = "/api/speak"
            await self.send(await self._speak(msg))
        elif kind == "ws" and self.ws is not None:
            await self.ws.send(json.dumps(msg.get("data") or {}))

    async def _http(self, kind: str, msg: dict) -> dict:
        import httpx
        path = str(msg.get("path") or "")
        if path.split("?")[0] not in _ALLOWED:
            return {"t": "res", "id": msg.get("id"), "status": 404, "body": {}}
        try:
            async with httpx.AsyncClient(timeout=60) as c:
                r = await c.request(kind.upper(), f"http://{LOCAL}{path}",
                                    headers={"x-jarvis-token": self.token},
                                    json=msg.get("body") if kind == "post" else None)
            try:
                body = r.json()
            except ValueError:
                body = {}
            return {"t": "res", "id": msg.get("id"), "status": r.status_code, "body": body}
        except Exception as e:
            return {"t": "res", "id": msg.get("id"), "status": 502,
                    "body": {"error": type(e).__name__}}

    _AUDIO_TYPES = {"m4a": "audio/mp4", "wav": "audio/wav", "ogg": "audio/ogg",
                    "webm": "audio/webm", "mp3": "audio/mpeg"}

    async def _listen(self, msg: dict) -> dict:
        """A recording from the phone, to the same /api/listen Wi-Fi uses."""
        import httpx
        fmt = str(msg.get("fmt") or "m4a").lower()
        if fmt not in self._AUDIO_TYPES:
            return {"t": "res", "id": msg.get("id"), "status": 400,
                    "body": {"error": f"unsupported audio format {fmt}"}}
        try:
            audio = base64.b64decode(str(msg.get("b64") or ""), validate=True)
        except Exception:
            return {"t": "res", "id": msg.get("id"), "status": 400,
                    "body": {"error": "the recording arrived damaged"}}
        try:
            async with httpx.AsyncClient(timeout=60) as c:
                r = await c.post(f"http://{LOCAL}/api/listen",
                                 headers={"x-jarvis-token": self.token},
                                 files={"audio": (f"speech.{fmt}", audio, self._AUDIO_TYPES[fmt])})
            try:
                body = r.json()
            except ValueError:
                body = {}
            return {"t": "res", "id": msg.get("id"), "status": r.status_code, "body": body}
        except Exception as e:
            return {"t": "res", "id": msg.get("id"), "status": 502,
                    "body": {"error": type(e).__name__}}

    async def _speak(self, msg: dict) -> dict:
        """One sentence in Jarvis's voice, from the same /api/speak Wi-Fi uses."""
        import httpx
        text = str(msg.get("text") or "").strip()
        if not text:
            return {"t": "res", "id": msg.get("id"), "status": 400, "b64": ""}
        try:
            async with httpx.AsyncClient(timeout=60) as c:
                r = await c.post(f"http://{LOCAL}/api/speak",
                                 headers={"x-jarvis-token": self.token}, json={"text": text})
            ok = r.status_code == 200 and r.content
            return {"t": "res", "id": msg.get("id"), "status": r.status_code,
                    "b64": base64.b64encode(r.content).decode("ascii") if ok else ""}
        except Exception as e:
            return {"t": "res", "id": msg.get("id"), "status": 502, "b64": "",
                    "error": type(e).__name__}

    async def _open_ws(self):
        import websockets
        from urllib.parse import quote
        await self._reset_ws_only()
        self.ws = await websockets.connect(f"ws://{LOCAL}/ws/chat?token={quote(self.token)}",
                                           ping_interval=20, max_size=2 ** 22)
        self.ws_task = asyncio.create_task(self._pump_ws(self.ws))

    async def _reset_ws_only(self):
        if self.ws_task:
            self.ws_task.cancel()
        if self.ws:
            try:
                await self.ws.close()
            except Exception:
                pass
        self.ws = self.ws_task = None

    async def _pump_ws(self, ws):
        try:
            async for raw in ws:
                try:
                    await self.send({"t": "ws", "data": json.loads(raw)})
                except ValueError:
                    pass
        except Exception:
            pass

    # ── to the phone ──────────────────────────────────────────────────────────
    async def send(self, obj: dict):
        clients = list(self.tx.subscribed_clients) if self.tx else []
        if not clients:
            return
        data = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
        async with self.send_lock:
            for client in clients:
                try:
                    size = max(20, int(client.session.max_pdu_size) - 3)
                except Exception:
                    size = 20
                t0 = asyncio.get_running_loop().time()
                for i in range(0, len(data), size):
                    await self.tx.notify_value_for_subscribed_client_async(
                        _buffer(data[i:i + size]), client)
                # Measured, so whether audio can travel over this link is a
                # number rather than a guess.
                if len(data) >= 1500:
                    dt = max(asyncio.get_running_loop().time() - t0, 1e-3)
                    _log(f"sent {len(data)} bytes in {dt:.2f}s = {len(data) / dt / 1024:.1f} KB/s "
                         f"(chunk {size} bytes, {obj.get('t')}"
                         f"{' ' + getattr(self, '_note', '') if obj.get('t') == 'res' else ''})")


def _run(token: str):
    async def main():
        said = ""
        while True:
            bridge = Bridge(token)
            try:
                await bridge.start()
                break
            except Exception as e:
                # Refused just after a restart, and it stayed off until the next one: try again.
                status.update(state="unavailable", detail=f"{type(e).__name__}: {e}"[:160])
                if said != status["detail"]:
                    said = status["detail"]
                    _log(f"could not start: {said}; trying again every minute")
                await asyncio.sleep(60)
        await bridge.keep_advertising()
    try:
        asyncio.run(main())
    except Exception as e:
        status.update(state="unavailable", detail=f"{type(e).__name__}: {e}"[:160])


def start(token: str) -> None:
    """Advertise the Jarvis Bluetooth service in a background thread. Never raises."""
    if os.getenv("JARVIS_BLUETOOTH", "1") == "0":
        status.update(state="off", detail="JARVIS_BLUETOOTH=0")
        return
    status.update(state="starting")
    threading.Thread(target=_run, args=(token,), daemon=True, name="jarvis-ble").start()
