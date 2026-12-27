# tests/test_app_single.py
# Opening the laptop app twice must focus the first copy, not start another. Every Windows
# and pywebview call is faked: no window is opened, focused or closed here.
import ctypes
import importlib.util
import os
import sys
import types
from unittest.mock import MagicMock

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ME, OTHER, CLAUDE = os.getpid(), 900001, 900002
EXE = r"d:\jarvis\jarvis.exe"


@pytest.fixture
def app(monkeypatch):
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


def _mutex(app, handle, error):
    def create(*_):
        ctypes.set_last_error(error)
        return handle
    app.kernel32.CreateMutexW.side_effect = create


@pytest.mark.parametrize("handle, error, first", [
    (1, 0, True),          # nobody has it
    (1, 183, False),       # already exists
    (None, 5, False),      # held by a copy running as administrator
    (None, 8, True),       # some other failure: still open Jarvis
])
def test_first_copy(app, handle, error, first):
    _mutex(app, handle, error)
    assert app.first_copy() is first


def test_real_mutex_is_seen_the_second_time(app):
    app.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    app.kernel32.CreateMutexW.restype = ctypes.c_void_p
    app.MUTEX = f"Local\\JarvisTest{ME}"                 # never the real app's name
    assert app.first_copy() is True
    assert app.first_copy() is False


def test_finds_main_window_not_orb_or_other_programs(app):
    app.visible_windows = lambda: [(1, CLAUDE, "Jarvis"), (2, OTHER, "Jarvis Mini"),
                                   (3, ME, "Jarvis"), (4, OTHER, "Jarvis")]
    assert app.running_window() == 4


def test_no_match_without_the_same_program(app):
    app.visible_windows = lambda: [(1, CLAUDE, "Jarvis"), (2, OTHER, "Jarvis Mini")]
    assert app.running_window() is None
    # Two unreadable paths are both "", which must not count as the same program.
    app.program_of = lambda pid: ""
    app.visible_windows = lambda: [(1, OTHER, "Jarvis")]
    assert app.running_window() is None


@pytest.mark.parametrize("minimised", [True, False])
def test_bring_forward_restores_only_when_minimised(app, minimised):
    app.user32.IsIconic.return_value = minimised
    app.bring_forward(4)
    assert app.user32.ShowWindow.called is minimised
    app.user32.SetForegroundWindow.assert_called_once_with(4)


@pytest.mark.parametrize("hwnd", [4, None])
def test_second_launch_never_opens_a_window(app, hwnd):
    app.first_copy = lambda: False
    app.running_window = lambda: hwnd
    app.bring_forward = MagicMock()
    app.main()
    assert app.bring_forward.called is bool(hwnd)
    app.start_server.assert_not_called()
    app.webview.create_window.assert_not_called()
    app.webview.start.assert_not_called()


def test_first_launch_opens_and_closing_main_closes_the_orb(app):
    main_win, mini = types.SimpleNamespace(events=types.SimpleNamespace(closed=[])), MagicMock()

    class Closed(list):
        def __iadd__(self, func):                        # pywebview's "event += handler"
            self.append(func)
            return self

    main_win.events.closed = Closed()
    app.first_copy = lambda: True
    app.webview.create_window.side_effect = [main_win, mini]
    app.main()
    app.webview.start.assert_called_once()
    mini.destroy.assert_not_called()
    for func in main_win.events.closed:
        func()
    mini.destroy.assert_called_once()


def test_small_jarvis_does_not_flicker_when_chrome_opens(app):
    """"it used to close and reopen, close and reopen multiple times when it opens the web"."""
    who, seen, t = app.Presence(), [], 0.0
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


def test_small_jarvis_leaves_when_sir_comes_back_and_shows_over_a_jarvis_search(app):
    who = app.Presence()
    assert who.update(1, "jarvis - google search - chrome", "speaking")      # a web page about Jarvis
    assert who.update(2, "jarvis", "speaking") and not who.update(2.6, "jarvis", "speaking")


def test_small_jarvis_is_made_see_through_every_time_he_appears(app):
    """a grey box came back behind him, because Windows' backdrop had been put back."""
    app.dwmapi, app.gdi32 = MagicMock(), MagicMock()
    app.gdi32.CreateRectRgn.return_value = 1
    app.user32.FindWindowW.return_value = 7
    for _ in range(2):
        app.dwmapi.reset_mock()
        app.show_mini()
        asked = {c.args[1]: c.args[2]._obj.value for c in app.dwmapi.DwmSetWindowAttribute.call_args_list}
        assert asked[38] == 1 and asked[20] == 0
        assert app.dwmapi.DwmEnableBlurBehindWindow.called


def test_the_window_opens_wholly_on_the_screen(app):
    screen = (0, 0, 1920, 1032)
    assert app.fit((400, 300, 2200, 1440), screen) == (60, 0, 1800, 1032)
    left = (-2880, 0, 0, 1548)                                                # sir's second screen
    assert app.fit((-2000, 900, -200, 2040), left) == (-2340, 204, 1800, 1140)
    assert app.fit((100, 50, 1300, 810), screen) == (100, 50, 1200, 760)       # already fine: left alone
