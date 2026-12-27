"""The lights following the music (LedFx) and the screen (HyperHDR), without starting either."""
import json
import sqlite3
import time

import pytest

from tests.test_wled import strip  # noqa: F401  (the pretend strip)
from tools import lightapps, wled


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


def test_his_own_look_never_covers_the_video(strip, monkeypatch):  # noqa: F811
    monkeypatch.setattr(wled, "_open", False)
    wled.look()
    before = json.dumps(strip.state)
    strip.live = True
    monkeypatch.setattr(wled, "_open", True)                  # his window opens while a film is on
    wled.look()
    wled.look(time.time() + 3600)                             # nor when it has been away
    assert json.dumps(strip.state) == before


@pytest.mark.parametrize("said, want", [
    ("Make the lights follow the music", "music"), ("Sync the lights with the video", "video"),
    ("Jarvis, let the strip dance to the beat", "music"), ("Make the lights match my screen", "video"),
    ("Stop following the music", "unfollow"), ("Stop syncing the lights", "unfollow"),
    ("Stop the music", None), ("Play the song", None),
    ("Start following the music.", "music"), ("Start following the video.", "video"), ("Follow the video.", "video"),
    ("stop following the video start following the music", "music"), ("Let the lights start following the screen", "video"),
    ("Stop following the screen and switch off.", "off"), ("Are you following the screen?", "following"),
    ("Start the video", None), ("Follow the news", None), ("Are you following me?", None),
])
def test_his_words(said, want):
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
