"""The light strip: his words, his looks, following music and film, against a pretend strip that speaks WLED."""
import json
import sqlite3
import threading
import time
import pytest
from http.server import BaseHTTPRequestHandler, HTTPServer
from tools import lightapps, wled
from tools import wled


class Strip(BaseHTTPRequestHandler):
    def _send(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _lost(self):
        """Weak Wi-Fi: this many of every three messages get no answer."""
        s = self.server
        s.count += 1
        return s.lose == 3 or s.count % 3 in range(1, s.lose + 1)

    def do_GET(self):
        s = self.server
        s.asked.append(self.path)
        if self._lost():
            return
        self._send({"/json/info": {"brand": s.brand, "name": "Desk", "mac": "aa", "uptime": s.uptime, "leds": {"count": 104}, "live": s.live},
                    "/json/state": s.state,
                    "/json/si": {"state": s.state, "info": {"live": s.live}},
                    "/edit?list=/": [{"name": k, "size": len(v)} for k, v in s.files.items()],
                    "/json/effects": ["Solid", "Blink", "Breathe", "Rainbow", "Colorwaves", "Aurora", "Plasma", "Image"]}[self.path])

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/upload":
            head, _, rest = raw.partition(b"\r\n\r\n")
            self.server.files[head.split(b'filename="/')[1].split(b'"')[0].decode()] = rest.rpartition(b"\r\n--")[0]
            return self._send({"ok": True})
        new = json.loads(raw)
        s = self.server.state
        seg = new.pop("seg", {})
        for part in seg if isinstance(seg, list) else [seg]:
            assert part.get("id", 0) == 0, "a second layer froze the real strip"
            col = part.pop("col", [])
            s["seg"][0]["col"][:len(col)] = col
            s["seg"][0].update(part)
        s.update(new)
        if not self._lost():                    # it did it, but the answer got lost
            self._send({"success": True})

    def log_message(self, *a):
        pass


@pytest.fixture
def strip(monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), Strip)
    srv.asked, srv.files = [], {}
    srv.brand, srv.uptime, srv.live, srv.count, srv.lose = "WLED", 30, False, 0, 0
    srv.state = {"on": True, "bri": 100, "seg": [{"id": 0, "col": [[1, 2, 3], [0, 0, 0], [0, 0, 0]], "fx": 1}]}
    threading.Thread(target=srv.serve_forever, args=(0.01,), daemon=True).start()
    monkeypatch.setattr(wled, "_ask_network", lambda wait=0: [f"127.0.0.1:{srv.server_port}"])
    monkeypatch.setattr(wled.ipaddress, "ip_address", lambda ip: type("A", (), {"is_private": True}))
    monkeypatch.setattr(wled, "_open", True)
    # its pauses are for the real strip: 12 s of one test was waiting
    monkeypatch.setattr(wled, "time", type("T", (), {**{n: staticmethod(getattr(time, n)) for n in ("time", "monotonic", "strftime", "localtime")},
                                                     "sleep": staticmethod(lambda s: None)}))
    yield srv
    srv.shutdown()


def test_coming_into_range_takes_his_colours_once(strip):
    assert wled.look()
    seg = strip.state["seg"][0]
    assert (seg["fx"], seg["n"]) == (7, "jv2-idle.gif")                             # Jarvis's own light, filmed
    assert sorted(strip.files) == sorted(f"jv2-{m}.gif" for m in wled.MOODS)       # and the pictures are on it
    assert all(v.startswith(b"GIF89a") and v.endswith(b";") for v in strip.files.values())
    assert wled.reply("colour", "teal") == "The lights are teal, sir."
    wled.look()
    assert strip.state["seg"][0]["col"][0] == wled.COLOURS["teal"]
    wled.look(time.time() + 3600)                             # an hour away and back
    assert strip.state["seg"][0]["col"][0] == wled.DEFAULT["col"][0]


def test_weak_wifi_is_tried_again(strip):
    strip.lose = 2                                            # only every third message is answered
    assert wled.reply("colour", "teal") == "The lights are teal, sir."
    assert wled.reply("brightness", "up") == "Brightness is 59%, sir."             # one step, not three
    strip.lose = 3
    assert "isn't in range" in wled.reply("on")               # and gone is still gone


def test_an_effect_he_did_not_name_is_asked_for_and_default_is_no_effect(strip):
    wled.look()
    wled.reply("colour", "teal")
    assert wled.reply("effect", "") == wled.WHICH
    assert strip.state["seg"][0]["fx"] == 0                   # nothing changed
    assert wled.reply("effect", "Default") == "The lights are back on their default look, sir."
    wled.reply("colour", "teal")
    assert "default look" in wled.reply("effect", "normal") and strip.state["seg"][0]["fx"] == 7
    talk = [{"role": "user", "content": "x"}, {"role": "assistant", "content": wled.WHICH}]
    assert wled.wanted("Play the default effect.", talk) == ("default", "")
    assert wled.wanted("Play the next song", talk) is None and wled.wanted("Play the default effect.") is None


def test_an_effect_he_picked_stays_when_his_app_opens_or_closes(strip):
    wled.look()
    assert wled.reply("effect", "rainbow") == "The lights are running Rainbow, sir."
    assert strip.state["seg"][0]["pal"] == 0          # its own colours, not Jarvis's gold
    for is_open in (False, True, False, True):
        wled.app_open(is_open)
        wled.look()
        assert strip.state["seg"][0]["fx"] == 3
    wled.reply("default")
    strip.state["seg"][0].update(fx=5, pal=9)                 # picked in the WLED app
    wled.app_open(True)
    wled.look()
    assert strip.state["seg"][0]["pal"] == 9


def test_default_does_not_ask_for_the_long_list_again(strip):
    wled.look()
    strip.asked.clear()
    assert wled.reply("default") == "The lights are back on their default look, sir."
    assert strip.state["seg"][0]["fx"] == 7
    assert strip.asked == ["/json/info", "/json/state", "/json/state"]     # here? how was it? how is it now?


def test_closed_everywhere_the_strip_goes_back_to_his_aurora(strip):
    """When I close the Jarvis app both on my laptop and phone, the LED strip is in same Jarvis color"."""
    wled.look()
    seg = strip.state["seg"][0]
    for _ in range(2):
        assert seg["fx"] == 7
        strip.state["nl"] = {"on": False}                     # "keep the lights on"
        wled.app_open(False)
        wled.look()
        assert seg["col"] == wled.AURORA["col"] and (seg["fx"], seg["sx"], seg["pal"], seg["n"]) == (5, 24, 50, "")
        assert strip.state["nl"] == {"on": False} and strip.state["on"]
        wled.app_open(True)                                   # and Jarvis again when he is
        wled.look()
    wled.app_open(False)
    strip.live = True                                         # a film goes on without him
    wled.look()
    assert seg["fx"] == 7
    strip.live, strip.state["on"] = False, False              # dark stays dark
    wled.look()
    assert seg["fx"] == 7 and not strip.state["on"]
    wled.app_open(True)
    strip.state["on"] = True
    wled.look()
    assert "Jarvis's colours" in wled.reply("jarvis") and strip.state["seg"][0]["fx"] == 7


def test_a_phone_in_his_pocket_is_not_an_open_app(monkeypatch):
    from fastapi.testclient import TestClient
    from interfaces import web
    said = []
    monkeypatch.setattr(wled, "app_open", said.append)
    monkeypatch.setattr(web, "_clients", set())
    with TestClient(web.app).websocket_connect(f"/ws/chat?token={web.ACCESS_TOKEN}") as ws:
        ws.send_json({"on_screen": False})
        ws.send_json({"on_screen": True})
    assert said == [True, False, True, False]


def test_a_strip_he_switched_off_stays_off(strip):
    strip.state["on"] = False
    assert wled.look() and strip.state["on"] is False
    assert wled.status() == {"in_range": True, "on": False, "name": "Desk"}


def test_the_look_before_jarvis_comes_back(strip):
    wled.look()
    assert "back as they were" in wled.reply("restore")
    assert strip.state["seg"][0]["col"][0] == [1, 2, 3] and strip.state["bri"] == 100


def test_it_reports_what_the_strip_says(strip):
    assert wled.reply("brightness", "50") == "Brightness is 50%, sir."
    assert wled.reply("effect", "rainbow") == "The lights are running Rainbow, sir."
    assert wled.reply("effect", "disco lava").startswith("I couldn't do that")
    assert wled.reply("off") == "The lights are off, sir."
    assert "in range, sir; it is off" in wled.reply("status")


def test_left_alone_it_goes_dark_by_itself(strip):
    wled.look()
    assert strip.state["nl"] == {"on": True, "dur": wled.IDLE, "mode": 0, "tbri": 0}     # on the strip: no laptop needed
    assert "stay on" in wled.reply("stay") and strip.state["nl"] == {"on": False}
    wled.reply("colour", "red")                               # a change starts it again
    assert strip.state["nl"]["on"] is True


def test_out_of_range_is_said_and_nothing_is_claimed(strip, monkeypatch):
    wled.look()
    strip.brand = "Printer"                                   # another device now has the address
    monkeypatch.setattr(wled, "_ask_network", lambda wait=0: [])
    assert wled.reply("on").startswith("The WLED isn't in range, sir. It last answered on")
    assert not wled.status()["in_range"]


def test_his_words():
    for said, want in [
        ("Is the WLED in range?", ("status", "")), ("Jarvis, are the lights on?", ("status", "")),
        ("Turn off the lights", ("off", "")), ("Hey Jarvis, turn the LED strip on please", ("on", "")),
        ("Set the lights to blue", ("colour", "blue")), ("Change the strip colour to warm white", ("colour", "warm white")),
        ("Set the WLED to 40 percent", ("brightness", "40")), ("Dim the lights", ("brightness", "down")),
        ("Set the brightness of the lights to 50 percent", ("brightness", "50")),
        ("Set the lights to your colours", ("jarvis", "")), ("Put the lights back to normal", ("restore", "")),
        ("Change our light colors to rainbow.", ("effect", "rainbow")), ("Make the lights plasma", ("effect", "plasma")), ("Rainbow lights", ("effect", "rainbow")), ("Set my light colours to blue", ("colour", "blue")),
        ("Set the lights to rainbow effect", ("effect", "rainbow")), ("Keep the lights on", ("stay", "")),
        ("Don't turn off the lights", ("stay", "")),
        ("Play the default effect on the lights", ("default", "")), ("Start lights default effect", ("default", "")), ("Set the lights to normal mode", ("effect", "normal")), ("Lights to default", ("default", "")), ("Default lights", ("default", "")), ("Change the effect of the light.", ("effect", "")), ("Change the lights effect", ("effect", "")),
        ("Turn off the music", None), ("What is an LED strip?", None), ("How do traffic lights work", None),
        ("Explain the WLED firmware", None), ("Turn on the light theme in VS Code", None),
    ]:
        assert wled.wanted(said) == want


LAST = "I couldn't find a colour named \u201cchandeliers\u201d. If you have a hex code or another name, let me know."


def test_it_means_the_lights_only_right_after_them():
    for said, last, want in [
        ("Change it to default color.", LAST, ("default", "")), ("Change it to default color.", "The lights are blue, sir.", ("default", "")),
        ("Set the lights to the default colour", "", ("default", "")), ("Change the lights back to default", "", ("default", "")),
        ("Make it red", "The lights are blue, sir.", ("colour", "red")), ("Turn it off", "The lights are blue, sir.", ("off", "")),
        ("Change the colour to teal", "The lights are blue, sir.", ("colour", "teal")),
        ("Set it to 40 percent", "Brightness is 50%, sir.", ("brightness", "40")),
        ("Turn it off", "Playing your song again, sir.", None), ("Change it to default color.", "", None),
        ("Is that true?", "The lights are blue, sir.", None), ("Stop it", "The lights are blue, sir.", None),
    ]:
        assert wled.wanted(said, [{"role": "user", "content": "x"}, {"role": "assistant", "content": last}]) == want


def test_one_exchange_later_a_colour_is_still_theirs_but_off_may_be_the_song():
    talk = [{"role": r, "content": c} for r, c in (
        ("user", "Set the lights to teal"), ("assistant", "Done, sir."),
        ("user", "Something warmer please"), ("assistant", "A warm amber, sir."))]
    assert wled.wanted("Change it to default", talk) == ("default", "")
    assert wled.wanted("Turn it off", talk) is None
    assert wled.wanted("Turn it off", talk[:2]) == ("off", "")


def test_a_claim_is_recognised():
    for reply, claim in [
        ("The lights are on the default colour now, sir.", True), ("The lights are back to default, sir.", True),
        ("I've set them to a warm golden amber instead, hex #FFB369.", True),
        ("Which colour would you like for the lights, sir?", False), ("I couldn't find a colour named chandeliers.", False),
    ]:
        assert wled.claims(reply) is claim


def test_a_false_claim_is_never_spoken(providers, strip):
    from brain import llm
    best, _ = providers
    best.reset("I've set the lights to a warm amber, sir.")          # and no tool was called
    talk = [{"role": "user", "content": "Set the lights to teal"}, {"role": "assistant", "content": "The lights are teal, sir."}]
    said = "".join(p for k, p in llm.stream_final("Something warmer please", talk, None, "text") if k == "token")
    assert said.startswith("I haven't managed to change the lights, sir.")


def test_he_can_reach_the_lights_right_after_talking_of_them():
    from brain import toolsets
    said = [{"role": "assistant", "content": LAST}]
    assert "light_strip" in toolsets.select("something warmer please", said)
    assert "light_strip" not in toolsets.select("something warmer please", [])


def test_default_is_the_look_they_wear_by_themselves(strip, monkeypatch):
    monkeypatch.setattr(wled, "_open", False)
    wled.reply("colour", "blue")
    assert wled.reply("default") == "The lights are back on their default look, sir."
    assert strip.state["seg"][0]["col"] == wled.DEFAULT["col"]


def test_the_question_to_the_network_is_well_formed():
    q = wled.query()
    assert q[4:6] == b"\0\1" and b"\x05_wled\x04_tcp\x05local\0" in q and q[-4:] == b"\0\x0c\x80\x01"


def test_open_wled_on_the_laptop_opens_the_strips_own_page(strip, monkeypatch):
    from tools import files
    opened = []
    monkeypatch.setattr(files, "open_url", lambda u: opened.append(u) or f"Opening {u} in Chrome.")
    wled.look()
    for said in ("open w LED in my laptop", "Open WLED", "open the WLED page"):
        assert wled.wanted(said) == ("page", ""), said
    assert wled.reply("page") == "The WLED page is opening on the laptop, sir." and opened == [f"http://{wled._now['ip']}"]
    assert wled.wanted("What is WLED?") is None


def test_the_lights_being_done_does_not_prove_the_rest():
    from brain.llm import _lights_and_no_more as only
    lit = [("light_strip", "DONE: the lights are following the middle of your screen.")]
    said = "I have set the volume to 50%, opened YouTube, and the lights are now following your screen, sir."
    assert only(said, lit) == "The lights are following the middle of your screen, sir. I haven't done the rest of it, sir."
    assert only("The lights are following your screen now, sir.", lit) == ""
    assert only(said, lit + [("open_app_or_folder", "Opening youtube"), ("run_command", "ok")]) == ""


def test_the_strips_own_start_gives_way_to_jarvis_when_his_app_opens(strip):
    """When I open Jarvis, the default colour is still that Aurora"."""
    wled.app_open(False)
    wled.look()
    strip.state["seg"][0].update(wled.AURORA, fx=5)           # as it starts by itself
    wled.look()
    assert strip.state["seg"][0]["fx"] == 5                   # nobody has opened anything
    strip.state["on"] = False
    wled.app_open(True)
    wled.look()
    strip.state["on"] = True                                  # switched on later, in the WLED app
    wled.look()
    assert strip.state["seg"][0]["n"] == "jv2-idle.gif" and strip.state["seg"][0]["fx"] == 7
    strip.state["seg"][0].update(wled.AURORA, fx=5)
    assert wled.reply("on") == "The lights are on, sir." and strip.state["seg"][0]["fx"] == 7
    assert wled.reply("effect", "Aurora") == "The lights are running Aurora, sir."
    wled.app_open(False), wled.app_open(True), wled.look()
    assert strip.state["seg"][0]["fx"] == 5                   # asked for by name, so it stays


def test_the_lights_show_what_he_is_doing(strip):
    wled.look()
    seg = strip.state["seg"][0]
    for doing in ("listening", "thinking", "speaking", "idle"):
        assert wled.show(doing) and seg["n"] == f"jv2-{doing}.gif"
    assert strip.state["nl"]["on"] is True                    # still goes dark if left alone
    wled.reply("stay")
    assert wled.show("thinking") and strip.state["nl"]["on"] is False
    strip.live = True                                         # a film is driving them
    assert not wled.show("speaking") and seg["n"] == "jv2-thinking.gif"
    strip.live = False
    wled.reply("colour", "teal")                              # his choice
    assert not wled.show("speaking") and seg["fx"] == 0
    wled.reply("default"), wled.reply("off")
    assert not wled.show("speaking") and strip.state["on"] is False


def test_a_mood_lost_on_weak_wifi_is_put_right(strip, monkeypatch):
    """the strip went unheard for half a minute and stayed in "thinking"."""
    wled.look()
    monkeypatch.setattr(wled, "_shown", "idle")
    wled._changed.clear()
    wled.look()
    assert not wled._changed.is_set()                         # right already
    strip.state["seg"][0]["n"] = "jv2-thinking.gif"
    wled.look()
    assert wled._changed.is_set() and wled._shown == ""


def test_what_he_is_doing_on_any_device(monkeypatch):
    monkeypatch.setattr(wled, "_doing", {})
    wled.mood("phone", "thinking"), wled.mood("laptop", "idle")
    assert wled._mood_now() == "thinking"
    wled.mood("laptop", "listening")
    assert wled._mood_now() == "listening"
    wled.mood("laptop", None), wled.mood("phone", "offline")
    assert wled._mood_now() == "idle"


def test_the_pictures_are_the_strips_size_and_gentle_on_its_power():
    from PIL import Image
    for m in wled.MOODS:
        im = Image.open(f"{wled.PICTURES}/{wled.PICTURE.format(m)}")
        assert im.size == (104, 1) and im.n_frames >= 80
        for i in range(0, im.n_frames, 4):
            im.seek(i)
            raw = im.convert("RGB").tobytes()
            assert sum((v / 255) ** 2.2 for v in raw) * 20 * .5 < 750, (m, i)      # mA at half brightness; its limit is 1,000


@pytest.fixture
def apps(monkeypatch):
    """What was asked of each program, with both pretending to be there."""
    asked = []
    up = {"ledfx": False, "hyper": False}
    monkeypatch.setattr(lightapps, "_ledfx_up", lambda: up["ledfx"])
    monkeypatch.setattr(lightapps, "_hyper_up", lambda: up["hyper"])
    monkeypatch.setattr(lightapps, "_start", lambda exe, args, check, wait=30: up.update({"ledfx" if exe == lightapps.LEDFX else "hyper": True}) or True)
    monkeypatch.setattr(lightapps, "_hyper_settings", lambda ip: asked.append(("settings", ip)))
    monkeypatch.setattr(lightapps.subprocess, "run", lambda *a, **k: up.update(hyper=False))

    def ledfx(method, path, body=None):
        asked.append((method, path, body))
        if path == "/power":
            up["ledfx"] = False
        return {"devices": {"jarvis-strip": {"config": {"ip_address": "10.0.0.9"}}}, "jarvis-strip": {"effect": {}}}
    monkeypatch.setattr(lightapps, "_ledfx", ledfx)
    monkeypatch.setattr(lightapps, "_hyper", lambda **b: asked.append(b) or {})
    return asked, up


def test_only_one_of_them_runs_and_the_new_address_is_used(apps):
    asked, up = apps
    assert lightapps.start("music", "192.168.1.5") == ""
    assert ("PUT", "/devices/jarvis-strip", {"config": {"ip_address": "192.168.1.5"}}) in asked
    assert any(a[1].endswith("/effects") and a[2]["type"] == "wavelength" for a in asked if isinstance(a, tuple) and len(a) == 3)
    assert lightapps.start("video", "192.168.1.5") == ""
    assert up == {"ledfx": False, "hyper": True} and ("settings", "192.168.1.5") in asked
    assert lightapps.stop() is True and up == {"ledfx": False, "hyper": False}
    assert lightapps.stop() is False


def test_the_camera_is_switched_off(apps, monkeypatch, tmp_path):
    asked, _ = apps
    lightapps.start("video", "192.168.1.5")
    parts = [a["componentstate"] for a in asked if isinstance(a, dict)]
    assert parts[0] == {"component": "VIDEOGRABBER", "state": False}
    monkeypatch.undo()
    db = tmp_path / "h.db"
    with sqlite3.connect(db) as d:
        d.execute("create table settings (type text, config text)")
        d.executemany("insert into settings values (?,?)", [("device", '{"type":"wled","host":"old"}'), ("videoGrabber", '{"device":"auto","fps":0}'),
                                                                   ("leds", '[{"hmin":0.0,"hmax":0.5,"vmin":0,"vmax":0.12},{"hmin":0.5,"hmax":1.0,"vmin":0,"vmax":0.12}]'),
                                                                   ("systemGrabber", '{"device":"auto","fps":25}'),
                                                                   ("blackborderdetector", '{"enable":true,"mode":"letterbox","threshold":5}'),
                                                                   ("color", '{"channelAdjustment":[{"gamma":1.5,"backlightThreshold":0.0039,"red":[255,0,0]}]}')])
    monkeypatch.setattr(lightapps, "HYPER_DB", str(db))
    monkeypatch.setattr(lightapps, "_screen", lambda: "screen 2|card")
    lightapps._hyper_settings("192.168.1.5")
    got = {k: json.loads(v) for k, v in sqlite3.connect(db).execute("select type, config from settings")}
    assert got["device"] == {"type": "wled", "host": "192.168.1.5", "brightnessMaxLevel": 85}
    dark = got["color"]["channelAdjustment"][0]               # black is off, not a faint white
    assert dark["backlightThreshold"] == 0 and dark["gamma"] > 2 and dark["red"] == [255, 0, 0]
    assert [(d["hmin"], d["vmin"], d["vmax"]) for d in got["leds"]] == [(0.0, 0.35, 0.65), (0.5, 0.35, 0.65)]   # the middle
    assert got["systemGrabber"] == {"device": "screen 2|card", "fps": 25}         # one screen, never all joined
    bars = got["blackborderdetector"]                         # bars of any shape are skipped, dark scenes too
    assert bars["mode"] == "default" and bars["threshold"] == 1 and bars["borderFrameCnt"] > 75
    assert got["videoGrabber"]["device"] not in ("auto", "") and got["videoGrabber"]["fps"] == 0


def test_a_lost_hello_is_said_again(monkeypatch):
    sent, parts = [], [{"name": "LEDDEVICE", "enabled": False}]
    monkeypatch.setattr(lightapps, "_hyper", lambda **b: sent.append(b) or {"info": {"components": parts}})
    lightapps.again()
    assert sent[-1]["componentstate"] == {"component": "LEDDEVICE", "state": True}
    parts[0]["enabled"] = True
    lightapps.again()
    assert sent[-1] == {"command": "serverinfo"}              # it is on: left alone


def test_following_starts_stops_and_is_never_just_claimed(strip, monkeypatch):  # noqa: F811
    on = []
    monkeypatch.setattr(lightapps, "start", lambda mode, ip, effect="": on.append(mode) or "")
    monkeypatch.setattr(lightapps, "stop", lambda: bool(on) and bool(on.pop()))
    clock = iter(range(0, 1000, 4))
    monkeypatch.setattr(wled.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(wled.time, "sleep", lambda s: None)
    assert "no colours reached the strip" in wled.reply("music") and not on
    strip.live = True
    assert wled.reply("video") == "The lights are following the middle of your screen, sir."
    assert on == ["video"] and strip.state["nl"] == {"on": False}            # no going dark mid-film
    strip.live, strip.state["bri"] = False, 85                               # as HyperHDR leaves it
    assert wled.reply("unfollow") == "The lights have stopped following, sir."
    assert strip.state["nl"]["on"] is True and strip.state["bri"] == 100
    assert "not following" in wled.reply("unfollow")


def test_following_ends_even_when_the_strip_does_not_answer(strip, monkeypatch):  # noqa: F811
    """"End party time" left LedFx sending black to the strip, and the lights could not be switched on."""
    on, real, answers = ["music"], wled.look, []
    monkeypatch.setattr(lightapps, "stop", lambda: bool(on) and bool(on.pop()))
    monkeypatch.setattr(lightapps, "running", lambda: on[0] if on else "")
    monkeypatch.setattr(wled, "look", lambda *a: answers.pop(0) and real())
    monkeypatch.setattr(wled.time, "sleep", lambda s: None)
    answers[:] = [False, False]
    said = wled.reply("unfollow")
    assert not on and said.startswith("The lights have stopped following, sir. The strip isn't answering just now")
    on[:], answers[:] = ["music"], [False, True]              # it answers once nothing is sent to it
    assert wled.reply("unfollow") == "The lights have stopped following, sir." and not on
    on[:], answers[:] = ["music"], [False, True]
    assert wled.reply("on") == "The lights are on, sir." and not on
    on[:], answers[:] = ["music"], [False]                    # only asking how they are stops nothing
    assert "set to follow the music" in wled.reply("status") and on == ["music"]
    answers[:] = [True]
    assert "dark while no music plays" in wled.reply("status")


def test_what_the_strip_missed_after_following_is_told_to_it_later(strip, monkeypatch):  # noqa: F811
    """"End film time" stopped it, but he said "I couldn't do that": only the last message was lost."""
    on, real, down = ["video"], wled._set, [True]
    monkeypatch.setattr(lightapps, "stop", lambda: bool(on) and bool(on.pop()))
    monkeypatch.setattr(wled, "_load", lambda d=wled._load(): {**d, "bright": 100})

    def set_(body):
        if down[0]:
            raise TimeoutError
        return real(body)
    monkeypatch.setattr(wled, "_set", set_)
    strip.state["bri"] = 85
    assert wled.reply("unfollow").startswith("The lights have stopped following, sir.") and not on
    down[0], strip.live = False, True
    wled.settle()
    assert strip.state["bri"] == 85                           # something else drives it now: hands off
    strip.live = False
    wled.settle()
    assert strip.state["bri"] == 100 and strip.state["nl"]["on"] and not wled._owed
    wled._owed.update(on=True, bri=100)
    wled.reply("off")                                         # his newer wish wins
    wled.settle()
    assert strip.state["on"] is False


def test_music_asked_for_twice_is_not_started_twice(strip, monkeypatch):  # noqa: F811
    on = []
    monkeypatch.setattr(lightapps, "start", lambda mode, ip, effect="": on.append(mode) or "")
    monkeypatch.setattr(lightapps, "running", lambda: "music")
    strip.live = True
    assert wled.reply("music") == "The lights are following the music, sir." and on == []
    wled.reply("music", "energy")                             # another effect is a new request
    assert on == ["music"]


def test_ledfx_is_opened_once_when_asked_for_twice_at_once(monkeypatch):
    import threading
    opened = []
    monkeypatch.setattr(lightapps.os.path, "isfile", lambda p: True)
    monkeypatch.setattr(lightapps.subprocess, "Popen", lambda *a, **k: opened.append(1))
    two = [threading.Thread(target=lightapps._start, args=("x.exe", [], lambda: bool(opened))) for _ in range(2)]
    [t.start() for t in two], [t.join(5) for t in two]
    assert len(opened) == 1


def test_his_own_look_never_covers_the_video(strip, monkeypatch):  # noqa: F811
    monkeypatch.setattr(wled, "_open", False)
    wled.look()
    before = json.dumps(strip.state)
    strip.live = True
    monkeypatch.setattr(wled, "_open", True)                  # his window opens while a film is on
    wled.look()
    wled.look(time.time() + 3600)                             # nor when it has been away
    assert json.dumps(strip.state) == before


def test_his_words_for_following():
    for said, want in [
        ("Make the lights follow the music", "music"), ("Sync the lights with the video", "video"),
        ("Jarvis, let the strip dance to the beat", "music"), ("Make the lights match my screen", "video"),
        ("Stop following the music", "unfollow"), ("Stop syncing the lights", "unfollow"),
        ("Stop the music", None), ("Play the song", None),
        # two of these opened a web page, one was claimed with nothing done
        ("Start following the music.", "music"), ("Start following the video.", "video"), ("Follow the video.", "video"),
        ("stop following the video start following the music", "music"), ("Let the lights start following the screen", "video"),
        ("Stop following the screen and switch off.", "off"), ("Are you following the screen?", "following"),
        ("Start the video", None), ("Follow the news", None), ("Are you following me?", None),
    ]:
        assert (wled.wanted(said) or (None,))[0] == want


def test_bare_words_work_right_after_the_lights_and_open_no_page():
    from brain import fastpath
    talk = [{"role": "user", "content": "Switch on the lights."}, {"role": "assistant", "content": "The lights are on, sir."}]
    assert wled.wanted("Stop following the screen.", talk) == ("unfollow", "")
    assert wled.wanted("Follow the video.", talk) == ("video", "")
    assert fastpath.handle("Start following the music.") is None


def test_following_is_a_claim_that_must_be_true():
    assert wled.claims("The lights are following the middle of your screen, sir.")
    assert wled.claims("The lights have stopped following, sir.")
    assert wled.spoken("DONE: the lights are following the music.") == "The lights are following the music, sir."


def test_a_lost_answer_mid_film_is_not_out_of_range(strip, monkeypatch):  # noqa: F811
    monkeypatch.setattr(lightapps, "running", lambda: "video")
    strip.live = True
    assert wled.reply("following") == "The lights are following the middle of your screen, sir."
    strip.live = False
    assert "not following anything" in wled.reply("following")
    monkeypatch.setattr(wled, "look", lambda now=None: False)
    said = wled.reply("status")
    assert "set to follow the video" in said and "range" not in said
    monkeypatch.setattr(lightapps, "running", lambda: "")
    assert "isn't in range" in wled.reply("status")


def test_his_ledfx_settings_are_never_reset(apps, monkeypatch):
    asked, _ = apps
    mine = {"mirror": True, "flip": True}
    strip_now = {"effect": {"type": "wavelength", "config": mine}, "last_effect": "wavelength"}

    def ledfx(method, path, body=None):
        asked.append((method, path, body))
        return {"devices": {"jarvis-strip": {"config": {"ip_address": "192.168.1.5"}}}, "jarvis-strip": strip_now}
    monkeypatch.setattr(lightapps, "_ledfx", ledfx)
    posts = lambda: [a[2] for a in asked if isinstance(a, tuple) and a[0] == "POST"]
    assert lightapps.start("music", "192.168.1.5", "wavelength") == "" and posts() == []     # already on
    assert lightapps.start("music", "192.168.1.5") == "" and posts() == []
    lightapps.start("music", "192.168.1.5", "energy")
    assert posts() == [{"type": "energy"}]              # no config sent, so LedFx keeps his own


def test_ledfx_that_will_not_close_is_closed(monkeypatch):
    up, ran = [True], []
    clock = iter(range(0, 1000, 4))
    monkeypatch.setattr(lightapps, "_ledfx_up", lambda: up[0])
    monkeypatch.setattr(lightapps, "_ledfx", lambda *a: {})
    monkeypatch.setattr(lightapps.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(lightapps.time, "sleep", lambda s: None)
    monkeypatch.setattr(lightapps.subprocess, "run", lambda cmd, **k: ran.append(cmd))
    assert lightapps._close_ledfx() and ran == [["taskkill", "/IM", "LedFx.exe", "/F"]]     # never both at once
    monkeypatch.setattr(lightapps, "_ledfx", lambda m, p, b=None: up.__setitem__(0, p != "/power") or {})
    ran.clear()
    assert lightapps._close_ledfx() and ran == []                                           # it went by itself


def test_video_time_has_its_own_settings_wherever_jarvis_was_started(monkeypatch, tmp_path):
    """HyperHDR with no settings has no strip to send to, and says so."""
    assert lightapps.HYPER_DB.startswith(lightapps.HYPER_DATA)
    ran = []
    monkeypatch.setattr(lightapps, "_close_ledfx", lambda: False)
    monkeypatch.setattr(lightapps, "_close_hyper", lambda: False)
    monkeypatch.setattr(lightapps, "_start", lambda exe, args, up, wait=30: ran.append(args) or True)
    monkeypatch.setattr(lightapps, "_hyper", lambda **b: {})
    monkeypatch.setattr(lightapps, "HYPER_DB", str(tmp_path / "none.db"))
    assert lightapps.start("video", "192.168.1.5") == "HyperHDR has lost its settings" and not ran    # said at once, not after 25 s
    monkeypatch.setattr(lightapps, "_hyper_settings", lambda ip: None)
    assert lightapps.start("video", "192.168.1.5") == ""
    assert ran == [["--service", "--userdata", lightapps.HYPER_DATA]]


def test_try_again_means_the_lights_that_failed():
    """"Try again" after this was answered "It is 11:20 AM, sir"."""
    say = lambda *t: [{"role": "user" if i % 2 == 0 else "assistant", "content": x} for i, x in enumerate(t)]
    lost = "The laptop's volume is at 50 percent. Opening youtube. I couldn't do that, sir: the lights are not following the video: no colours reached the strip."
    assert wled.wanted("Try again", say("Film time.", lost)) == ("video", "")
    away = "The WLED isn't in range, sir. It last answered at 06:20 PM."
    assert wled.wanted("Try again.", say("turn off the lights", away)) == ("off", "")
    assert wled.wanted("Try again.", say("turn off the lights", away, "try again", away)) == ("off", "")
    assert wled.wanted("Try again", say("turn off the lights", "The lights are off, sir.")) is None
    assert wled.wanted("Try again", say("Open Notepad", "I couldn't do that, sir.")) is None


def test_what_the_lights_follow_is_looked_up_never_guessed():
    """"Yes, they are following your screen", with nothing running."""
    for said in ("Are the lights following anything?", "What are the lights following?", "Is the strip following anything", "Are the lights still following?"):
        assert wled.wanted(said) == ("following", ""), said
