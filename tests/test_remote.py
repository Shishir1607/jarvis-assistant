"""Control from anywhere: the seal, the relay packets, and the power states."""
import asyncio
import json
import time

from interfaces import power_state, remote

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
