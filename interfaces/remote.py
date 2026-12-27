# interfaces/remote.py — Jarvis over the internet, for when the phone is nowhere near.
#
# Both sides connect OUT to a free public MQTT relay, so the laptop opens no port
# and the phone needs no extra app. The relay only ever sees sealed bytes on an
# unguessable topic: the 32-byte key is made here and handed to the phone over
# the paired Wi-Fi or Bluetooth link (/api/remote). Inside the seal it is the
# same wire format as Bluetooth (ble.py), so it is the same Jarvis.
#
#   packet = nonce(16) | zlib(time(8) | json lines) XOR keystream | tag(32)
#   keystream = HMAC-SHA256(enc, nonce | counter), tag = HMAC-SHA256(mac, way | nonce | body)
#
# Nothing is stored by the relay (QoS 0, not retained): if the laptop is off, a
# command is lost, never run later. Stale or repeated packets are refused.
import asyncio
import base64
import hashlib
import hmac
import json
import os
import secrets
import struct
import threading
import time
import zlib

from interfaces import ble, power_state

BROKERS = ["wss://broker.emqx.io:8084/mqtt", "wss://broker.hivemq.com:8884/mqtt"]
MAX_AGE = 120                       # seconds a packet stays good (either clock may be a bit off)
MAX_PACKET = 900_000                # a long recording; the public relays take about 1 MB


def _h(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def load_key(path: str | None = None) -> bytes:
    if path is None:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        path = os.path.join(root, "data", "remote.json")
    try:
        with open(path, encoding="utf-8") as f:
            key = base64.b64decode(json.load(f)["key"])
        if len(key) == 32:
            return key
    except (OSError, ValueError, KeyError):
        pass
    key = secrets.token_bytes(32)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"key": base64.b64encode(key).decode("ascii")}, f)
    return key


def topic(key: bytes, way: str) -> str:
    return f"jv/{_h(key, b'topic').hex()[:32]}/{way}"


def _stream(enc: bytes, nonce: bytes, data: bytes) -> bytes:
    pad = b"".join(_h(enc, nonce + struct.pack(">I", i)) for i in range((len(data) + 31) // 32))
    n = len(data)
    return (int.from_bytes(data, "big") ^ int.from_bytes(pad[:n], "big")).to_bytes(n, "big")


def seal(key: bytes, way: str, lines: bytes, now: float | None = None) -> bytes:
    nonce = secrets.token_bytes(16)
    plain = zlib.compress(struct.pack(">d", now or time.time()) + lines)
    body = _stream(_h(key, b"enc"), nonce, plain)
    return nonce + body + _h(_h(key, b"mac"), way.encode() + nonce + body)


class Opener:
    """Unseals packets, refusing forged, stale and repeated ones."""

    def __init__(self, key: bytes, way: str):
        self.key, self.way, self.seen = key, way, {}

    def open(self, packet: bytes, now: float | None = None) -> bytes | None:
        if not 48 < len(packet) <= MAX_PACKET:
            return None
        nonce, body, tag = packet[:16], packet[16:-32], packet[-32:]
        if not hmac.compare_digest(tag, _h(_h(self.key, b"mac"), self.way.encode() + nonce + body)):
            return None
        plain = zlib.decompress(_stream(_h(self.key, b"enc"), nonce, body))
        now = now or time.time()
        sent = struct.unpack(">d", plain[:8])[0]
        self.seen = {n: t for n, t in self.seen.items() if now - t <= MAX_AGE}
        if abs(now - sent) > MAX_AGE or nonce in self.seen:
            return None
        self.seen[nonce] = sent
        return plain[8:]


# ── the four MQTT 3.1.1 packets needed (QoS 0), over a websocket ─────────────
def _packet(kind: int, body: bytes) -> bytes:
    n, size = len(body), bytearray()
    while True:
        n, digit = divmod(n, 128)
        size.append(digit | (128 if n else 0))
        if not n:
            return bytes([kind]) + bytes(size) + body


def _str(s: str) -> bytes:
    return struct.pack(">H", len(s.encode())) + s.encode()


def mqtt_connect() -> bytes:
    return _packet(0x10, _str("MQTT") + bytes([4, 2, 0, 60]) + _str("jv" + secrets.token_hex(8)))


def mqtt_subscribe(name: str) -> bytes:
    return _packet(0x82, b"\x00\x01" + _str(name) + b"\x00")


def mqtt_publish(name: str, payload: bytes, retain: bool = False) -> bytes:
    return _packet(0x31 if retain else 0x30, _str(name) + payload)


def mqtt_take(buf: bytearray):
    """Whole packets from the front of [buf] as (kind, body); a part stays in it."""
    while len(buf) >= 2:
        n, shift, i = 0, 0, 1
        while True:
            if i >= len(buf):
                return
            n |= (buf[i] & 127) << shift
            shift += 7
            i += 1
            if not buf[i - 1] & 128:
                break
            if i > 4:
                raise ValueError("bad length")
        if n > MAX_PACKET + 200:
            raise ValueError("too big")
        if len(buf) < i + n:
            return
        kind, body = buf[0], bytes(buf[i:i + n])
        del buf[:i + n]
        yield kind, body


class Relay(ble.Bridge):
    """The Bluetooth bridge, with a public relay in place of the radio."""

    def __init__(self, token: str, key: bytes, url: str):
        super().__init__(token)
        self.url, self.sock = url, None
        self.up, self.down = topic(key, "up"), topic(key, "down")
        self.opener, self.key = Opener(key, "up"), key
        self.out, self.flusher, self.heard = bytearray(), None, 0.0
        self.send_lock = asyncio.Lock()
        self.state = "awake"

    async def announce(self, state: str | None = None):
        """What the laptop is doing. The relay keeps only the latest one."""
        self.state = state or self.state
        if self.sock is None:
            return
        try:
            await self.sock.send(mqtt_publish(
                topic(self.key, "status"),
                seal(self.key, "status", json.dumps({"state": self.state}).encode()), retain=True))
        except Exception:
            pass

    async def send(self, obj: dict):
        # A reply arrives a word at a time; publishing each one would get the
        # relay to throttle us, so what arrives within 0.2 s goes as one packet.
        self.out += (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
        if self.flusher is None or self.flusher.done():
            self.flusher = asyncio.create_task(self._flush())

    async def _flush(self):
        await asyncio.sleep(0.2)
        async with self.send_lock:
            data, self.out = bytes(self.out), bytearray()
            if data and self.sock is not None:
                try:
                    await self.sock.send(mqtt_publish(self.down, seal(self.key, "down", data)))
                except Exception as e:
                    ble._log(f"relay send failed: {type(e).__name__}")
        if self.out:
            self.flusher = asyncio.create_task(self._flush())

    async def _handle(self, msg: dict):
        if msg.get("t") == "ping":
            if self.authed:
                await self.send({"t": "pong"})
            else:                                   # we restarted: sign in again
                await self.send({"t": "auth", "ok": False})
            return
        await super()._handle(msg)

    def on_packet(self, body: bytes):
        n = struct.unpack(">H", body[:2])[0]
        if body[2:2 + n].decode("utf-8", "replace") != self.up:
            return
        try:
            lines = self.opener.open(body[2 + n:])
        except Exception:
            lines = None
        if lines:
            self.heard = time.monotonic()
            asyncio.create_task(self.feed(lines))

    async def run(self):
        import websockets
        wait = 2
        while True:
            try:
                async with websockets.connect(self.url, subprotocols=["mqtt"],
                                              max_size=2 ** 22, ping_interval=None) as sock:
                    await sock.send(mqtt_connect())
                    buf, pinged = bytearray(), time.monotonic()
                    told = 0.0
                    while True:
                        if time.monotonic() - pinged > 30:
                            await sock.send(b"\xc0\x00")
                            pinged = answered = time.monotonic()
                        if self.sock is not None and time.monotonic() - told > 30:
                            told = time.monotonic()
                            await self.announce()
                        if self.authed and time.monotonic() - self.heard > 90:
                            await self._reset()     # the phone left: stop sending to it
                        try:
                            buf += await asyncio.wait_for(sock.recv(), 10)
                        except asyncio.TimeoutError:
                            continue
                        for kind, body in mqtt_take(buf):
                            if kind == 0x20:
                                if body[1:2] != b"\x00":
                                    raise OSError("relay refused us")
                                await sock.send(mqtt_subscribe(self.up))
                                self.sock, wait = sock, 2
                                ble._log(f"relay ready: {self.url.split('/')[2]}")
                            elif kind >> 4 == 3:
                                self.on_packet(body)
            except Exception as e:
                if self.sock is not None:
                    ble._log(f"relay lost ({type(e).__name__}); reconnecting")
            self.sock = None
            await asyncio.sleep(wait)
            wait = min(wait * 2, 60)


def start(token: str) -> None:
    """Listen on the relays in a background thread. Never raises."""
    if os.getenv("JARVIS_REMOTE", "1") == "0":
        return

    async def main():
        key = load_key()
        relays = [Relay(token, key, url) for url in BROKERS]
        loop = asyncio.get_running_loop()

        def power(state: str):
            ble._log(f"laptop is {state}")
            async def tell():
                await asyncio.gather(*(x.announce(state) for x in relays))
            # Windows gives only a moment before sleeping: wait for it to be sent.
            asyncio.run_coroutine_threadsafe(tell(), loop).result(2)

        power_state.watch(power)
        await asyncio.gather(*(x.run() for x in relays))

    def run():
        try:
            asyncio.run(main())
        except Exception as e:
            ble._log(f"relay could not start: {type(e).__name__}: {e}"[:200])

    threading.Thread(target=run, daemon=True, name="jarvis-remote").start()
