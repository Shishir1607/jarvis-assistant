import asyncio
import socket
import sys
import time

import pytest

from tools import controls, laptop, player, power, routines, windows


@pytest.fixture(autouse=True)
def _no_real_power(monkeypatch):
    done = []
    monkeypatch.setattr(power, "_do", lambda what: done.append(what))
    power._asked.update(what="", at=0.0)
    power._held["at"] = 0.0
    yield done
    power.halt()
    power._held["at"] = 0.0


@pytest.mark.parametrize("heard", ["Ganson.", "dancing", "cancel", "turn on the lights", "yes", "x" * 200])
def test_anything_he_says_stops_a_shutdown(_no_real_power, monkeypatch, heard):
    from brain import llm
    monkeypatch.setattr(power, "WAIT", 0.3)
    power.reply(power.wanted("Shut down the laptop."))
    assert "20 seconds" in power.reply(power.wanted("Yes?")) or power._going["timer"]
    assert "Cancelled" in llm.run_agent(heard, [])
    time.sleep(0.5)
    assert _no_real_power == []


def test_it_stops_as_soon_as_he_starts_to_speak(_no_real_power, monkeypatch):
    monkeypatch.setattr(power, "WAIT", 0.3)
    power.reply(("ask", "shut down")); power.reply(("go", "shut down"))
    power.hold()                                                 # the recording arrives; it is not understood yet
    time.sleep(0.5)
    assert _no_real_power == [] and power.wanted("Ganson.")[0] == "cancel"
    assert power.wanted("Ganson.") is None                       # and only once


@pytest.mark.skipif(sys.platform != "win32", reason="the fault is in the Windows event loop")
def test_the_phones_door_stays_open_after_a_failed_connection():
    """One failed accept as the laptop woke must not close the port."""
    from interfaces.loop import _patient_loop
    loop = _patient_loop()
    real, fails = loop._proactor.accept, [2]

    def accept(sock):
        if fails[0]:
            fails[0] -= 1
            f = loop.create_future()
            f.set_exception(OSError(22, "The specified network name is no longer available", None, 64))
            return f
        return real(sock)
    loop._proactor.accept = accept

    async def go():
        async def hello(r, w):
            w.write(b"here"); await w.drain(); w.close()
        server = await asyncio.start_server(hello, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        await asyncio.sleep(0.1)
        r, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 5)
        got = await asyncio.wait_for(r.read(), 5)
        w.close(); server.close()
        return got
    try:
        assert loop.run_until_complete(go()) == b"here" and fails[0] == 0
    finally:
        loop.close()


def test_measured_or_done_never_guessed():
    assert laptop.wanted("How much memories being used?")[0] == "memory"
    assert controls.wanted("Set the brightness to sixty.") == ("brightness", "set", 60)
    assert controls.wanted("Set the volume to thirty five") == ("volume", "set", 35)


def test_a_brightness_never_set_is_never_claimed(providers):
    from brain import llm
    providers[0].reset("The screen brightness is now set to 60 percent, sir.")
    assert "haven't managed" in llm.run_agent("make my brightness nice for the evening", [])


def test_anti_gravity_is_antigravity(monkeypatch):
    closed = []
    win = {"title": "ATLAS - Antigravity", "proc": "Antigravity.exe", "hwnd": 1, "pid": 9, "cmd": "", "cls": ""}
    monkeypatch.setattr(windows, "_windows", lambda: [win])
    monkeypatch.setattr(windows, "_close", lambda ws: closed.extend(ws) or ws)
    assert "Closed" in windows.close_target("anti gravity in my laptop") and closed == [win]
    assert "NOT FOUND" in windows.close_target("anti virus")


def test_the_root_of_11432_and_then_25():
    from tools.pilot import _root
    assert _root("tell me the root of 11432 and then add it with 25") == ("11432", "+", "25")
    assert _root("find the root cause") is None


def test_seven_artists_are_not_read_out(monkeypatch):
    row = {"title": "Long Song", "artist": "Singer One, Singer Two, Singer Three, Singer Four, & Singer Five"}
    assert player._name(row) == "Long Song by Singer One"


def test_a_routine_tells_each_step_as_it_happens(monkeypatch):
    monkeypatch.setattr(routines, "_do", lambda s: f"Did {s}, sir.")
    assert list(routines.live(["a", "b"])) == ["Did a. ", "Did b, sir."]
