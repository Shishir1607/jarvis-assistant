"""The light strip, against a pretend one that speaks WLED's own JSON over real HTTP."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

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
                    "/json/effects": ["Solid", "Blink", "Breathe", "Rainbow", "Colorwaves", "Aurora", "Plasma"]}[self.path])

    def do_POST(self):
        new = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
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
    srv.asked = []
    srv.brand, srv.uptime, srv.live, srv.count, srv.lose = "WLED", 30, False, 0, 0
    srv.state = {"on": True, "bri": 100, "seg": [{"id": 0, "col": [[1, 2, 3], [0, 0, 0], [0, 0, 0]], "fx": 1}]}
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(wled, "_ask_network", lambda wait=0: [f"127.0.0.1:{srv.server_port}"])
    monkeypatch.setattr(wled.ipaddress, "ip_address", lambda ip: type("A", (), {"is_private": True}))
    yield srv
    srv.shutdown()


def test_coming_into_range_takes_his_colours_once(strip):
    assert wled.look()
    seg = strip.state["seg"][0]
    assert (seg["sx"], seg["ix"], seg["pal"]) == (128, 128, 0)
    assert seg["col"] == wled.DEFAULT["col"] and seg["fx"] == 4                    # moving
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
    assert "default look" in wled.reply("effect", "normal") and strip.state["seg"][0]["fx"] == 4
    talk = [{"role": "user", "content": "x"}, {"role": "assistant", "content": wled.WHICH}]
    assert wled.wanted("Play the default effect.", talk) == ("default", "")
    assert wled.wanted("Play the next song", talk) is None and wled.wanted("Play the default effect.") is None


def test_an_effect_he_picked_stays_when_his_app_opens_or_closes(strip, monkeypatch):
    monkeypatch.setattr(wled, "_open", False)
    wled.look()
    assert wled.reply("effect", "rainbow") == "The lights are running Rainbow, sir."
    assert strip.state["seg"][0]["pal"] == 0          # its own colours, not Jarvis's gold
    for is_open in (True, False):
        wled.app_open(is_open)
        wled.look()
        assert strip.state["seg"][0]["fx"] == 3
    wled.reply("default")
    strip.state["seg"][0]["pal"] = 9                          # a palette picked in the WLED app
    wled.app_open(True)
    wled.look()
    assert strip.state["seg"][0]["pal"] == 9


def test_default_does_not_ask_for_the_long_list_again(strip):
    wled.look()
    strip.asked.clear()
    assert wled.reply("default") == "The lights are back on their default look, sir."
    assert strip.state["seg"][0]["fx"] == 4
    assert strip.asked == ["/json/info", "/json/state", "/json/state"]     # here? how was it? how is it now?


def test_the_default_is_the_same_with_his_app_open_or_closed(strip, monkeypatch):
    monkeypatch.setattr(wled, "_open", False)
    for is_open in (False, True, False):
        wled.app_open(is_open)
        wled.look()
        assert (strip.state["seg"][0]["col"], strip.state["seg"][0]["fx"]) == (wled.DEFAULT["col"], 4)
    assert wled.reply("jarvis") and strip.state["seg"][0]["col"] == wled.JARVIS["col"]
    wled.look()
    assert strip.state["seg"][0]["col"] == wled.JARVIS["col"]                       # asked for, so it stays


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


@pytest.mark.parametrize("said, want", [
    ("Is the WLED in range?", ("status", "")), ("Jarvis, are the lights on?", ("status", "")),
    ("Turn off the lights", ("off", "")), ("Hey Jarvis, turn the LED strip on please", ("on", "")),
    ("Set the lights to blue", ("colour", "blue")), ("Change the strip colour to warm white", ("colour", "warm white")),
    ("Set the WLED to 40 percent", ("brightness", "40")), ("Dim the lights", ("brightness", "down")),
    ("Set the brightness of the lights to 50 percent", ("brightness", "50")),
    ("Set the lights to your colours", ("jarvis", "")), ("Put the lights back to normal", ("restore", "")),
    ("Set the lights to rainbow effect", ("effect", "rainbow")), ("Keep the lights on", ("stay", "")),
    ("Don't turn off the lights", ("stay", "")),
    ("Play the default effect on the lights", ("default", "")), ("Start lights default effect", ("default", "")), ("Set the lights to normal mode", ("effect", "normal")), ("Lights to default", ("default", "")), ("Default lights", ("default", "")), ("Change the effect of the light.", ("effect", "")), ("Change the lights effect", ("effect", "")),
    ("Turn off the music", None), ("What is an LED strip?", None), ("How do traffic lights work", None),
    ("Explain the WLED firmware", None), ("Turn on the light theme in VS Code", None),
])
def test_his_words(said, want):
    assert wled.wanted(said) == want


LAST = "I couldn't find a colour named \u201cchandeliers\u201d. If you have a hex code or another name, let me know."


@pytest.mark.parametrize("said, last, want", [
    ("Change it to default color.", LAST, ("default", "")), ("Change it to default color.", "The lights are blue, sir.", ("default", "")),
    ("Set the lights to the default colour", "", ("default", "")), ("Change the lights back to default", "", ("default", "")),
    ("Make it red", "The lights are blue, sir.", ("colour", "red")), ("Turn it off", "The lights are blue, sir.", ("off", "")),
    ("Change the colour to teal", "The lights are blue, sir.", ("colour", "teal")),
    ("Set it to 40 percent", "Brightness is 50%, sir.", ("brightness", "40")),
    ("Turn it off", "Playing your song again, sir.", None), ("Change it to default color.", "", None),
    ("Is that true?", "The lights are blue, sir.", None), ("Stop it", "The lights are blue, sir.", None),
])
def test_it_means_the_lights_only_right_after_them(said, last, want):
    assert wled.wanted(said, [{"role": "user", "content": "x"}, {"role": "assistant", "content": last}]) == want


def test_one_exchange_later_a_colour_is_still_theirs_but_off_may_be_the_song():
    talk = [{"role": r, "content": c} for r, c in (
        ("user", "Set the lights to teal"), ("assistant", "Done, sir."),
        ("user", "Something warmer please"), ("assistant", "A warm amber, sir."))]
    assert wled.wanted("Change it to default", talk) == ("default", "")
    assert wled.wanted("Turn it off", talk) is None
    assert wled.wanted("Turn it off", talk[:2]) == ("off", "")


@pytest.mark.parametrize("reply, claim", [
    ("The lights are on the default colour now, sir.", True), ("The lights are back to default, sir.", True),
    ("I've set them to a warm golden amber instead, hex #FFB369.", True),
    ("Which colour would you like for the lights, sir?", False), ("I couldn't find a colour named chandeliers.", False),
])
def test_a_claim_is_recognised(reply, claim):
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
