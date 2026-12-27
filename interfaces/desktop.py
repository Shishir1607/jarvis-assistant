# interfaces/desktop.py
# The laptop's Jarvis window is the Jarvis app (Jarvis.exe, built from app/jarvis_app.py):
# its own window, with its own busy-only orb. This module starts it, brings it forward
# and closes the orb.
#
# Used by the desktop shortcut (Jarvis.pyw) and by the phone's "Open on laptop"
# button, which reaches it through POST /api/desktop/open.
import ctypes
import os
import subprocess
import time
from ctypes import wintypes

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TITLE = "Jarvis"


def open_window() -> str:
    """Start the Jarvis app."""
    app = os.path.join(_ROOT, "Jarvis.exe")
    if not os.path.isfile(app):
        return "Jarvis.exe is missing: build it with app\\build.ps1."
    subprocess.Popen([app], cwd=_ROOT, close_fds=True, creationflags=subprocess.DETACHED_PROCESS)
    return "Jarvis is opening on the laptop."


# ── bringing an existing window forward ──────────────────────────────────────
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _find_window(title: str = "jarvis") -> int | None:
    found = []

    def visit(hwnd, _):
        if not _user32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(256)
        _user32.GetWindowTextW(hwnd, buf, 256)
        if buf.value.strip().lower() == title:
            found.append(hwnd)
            return False
        return True

    _user32.EnumWindows(_EnumProc(visit), 0)
    return found[0] if found else None


def focus_window() -> bool:
    hwnd = _find_window()
    if not hwnd:
        return False
    _user32.ShowWindow(hwnd, 9)                          # SW_RESTORE
    # Windows only lets the foreground app hand over focus. A synthetic Alt
    # press is the documented-in-practice way for a background process to be
    # allowed to raise a window it was asked to show.
    _user32.keybd_event(0x12, 0, 0, 0)
    _user32.keybd_event(0x12, 0, 2, 0)
    _user32.SetForegroundWindow(hwnd)
    return True


# It is the page "#mini" (frontend/src/Mini.jsx) in its own tiny Edge app window, pinned on top and
# stripped of its title bar here. It mirrors the main window over a BroadcastChannel, so it only
# opens while the main window exists.
MINI_TITLE = "jarvis mini"


def open_mini() -> str:
    """The app shows its own orb while Jarvis is busy; nothing to open from here."""
    return "The Jarvis app manages its own icon."


def close_mini() -> str:
    """Hide the orb (its x button). The app shows it again the next time Jarvis is busy."""
    hwnd = _find_window(MINI_TITLE)
    if not hwnd:
        return "The Jarvis icon is not open."
    _user32.ShowWindow(hwnd, 0)                           # SW_HIDE
    return "Hid the Jarvis icon."


def bring_up() -> str:
    """Show the Jarvis window, opening one only if none is open."""
    if focus_window():
        return "Jarvis is on screen on the laptop."
    msg = open_window()
    time.sleep(0.2)
    return msg
