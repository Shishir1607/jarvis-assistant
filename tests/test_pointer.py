"""His cursor shows for everything done on the laptop, and can never get in the way."""
import time

import pytest

from tools import pointer


def test_it_is_off_in_tests_and_when_told():
    assert not pointer._on() and pointer.windows_now() is None


def test_every_laptop_tool_moves_it(monkeypatch):
    went = []
    monkeypatch.setattr(pointer, "_on", lambda: True)
    monkeypatch.setattr(pointer, "_place", lambda where: (10, 20))
    monkeypatch.setattr(pointer, "at", lambda x, y, label: went.append(label))
    for tool in ("controls", "music_control", "write_file", "create_document", "run_command", "clipboard"):
        pointer.doing(tool)
    pointer.doing("light_strip")                       # not on the laptop
    time.sleep(0.3)
    assert len(went) == 6


def test_the_ones_with_a_real_place_point_there_instead():
    """Tabs, apps and Calculator are pointed at where they are, not in the middle of the window."""
    for tool in ("open_app_or_folder", "close_app_or_window", "pilot", "play_music"):
        assert tool not in pointer._DOING


def test_trouble_with_the_cursor_is_never_his_problem(monkeypatch):
    monkeypatch.setattr(pointer, "_on", lambda: True)
    monkeypatch.setattr(pointer, "at", lambda *a: 1 / 0)

    class E:
        class CurrentBoundingRectangle:
            left, top, right, bottom = 0, 0, 10, 10
    pointer.element(E, "x")
    pointer.doing("controls")
    pointer.closing(0, "x")
