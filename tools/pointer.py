# tools/pointer.py — Jarvis's glowing cursor for the things he does directly.
#
# "Why don't you use the cursor symbol for everything? Those are done by asking Windows or Chrome,
# which is quicker and surer than pressing buttons, so there was nothing to see. This shows where it
# happens. It is only a picture: it presses nothing, holds nothing up for more than a moment, and
# any trouble here is ignored.
import ctypes
import os
import threading
import time
from ctypes import wintypes

_user32 = ctypes.windll.user32


def _on() -> bool:
    if os.getenv("JARVIS_POINTER", "1") == "0":
        return False
    from tools import pilot
    return not pilot._run.locked()                  # he is already using it inside an app


def at(x: int, y: int, label: str) -> None:
    from tools import pilot_cursor as cursor
    cursor.fly(int(x), int(y), label[:38], 320)
    cursor.hide(1.3)


class _Pixels:
    """Real pixels while positions are read, then this thread as it was."""
    def __enter__(self):
        f = _user32.SetThreadDpiAwarenessContext
        f.restype, f.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        self.was = f(ctypes.c_void_p(-4))

    def __exit__(self, *_):
        if self.was:
            _user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(self.was))


def element(e, label: str) -> None:
    """Glide to a control: a tab, its X, a search box."""
    try:
        if _on():
            with _Pixels():
                r = e.CurrentBoundingRectangle
                if r.right > r.left and r.bottom > r.top:
                    at((r.left + r.right) // 2, (r.top + r.bottom) // 2, label)
    except Exception:
        pass


def closing(hwnd: int, title: str = "") -> None:
    """Glide to a window's own X, just before it is asked to close."""
    try:
        if not _on() or _user32.IsIconic(hwnd):
            return
        with _Pixels():
            r = wintypes.RECT()
            ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r))
            k = (_user32.GetDpiForWindow(wintypes.HWND(hwnd)) or 96) / 96
            if r.right - r.left > 60:
                at(r.right - 23 * k, r.top + 17 * k, f"Closing {title}".strip())
    except Exception:
        pass


def windows_now() -> set | None:
    """The windows open just before an app is started."""
    try:
        if not _on():
            return None
        from tools import windows
        return {w["hwnd"] for w in windows._windows()}
    except Exception:
        return None


def opened(before: set | None, name: str) -> None:
    """When the app's window appears, glide to it. Watched from the side; nobody waits for this."""
    if before is None:
        return

    def look():
        from tools import windows
        for _ in range(25):
            time.sleep(0.3)
            try:
                new = [w for w in windows._windows() if w["hwnd"] not in before and not windows._is_jarvis(w)]
                if new:
                    time.sleep(0.4)
                    with _Pixels():
                        r = wintypes.RECT()
                        _user32.GetWindowRect(wintypes.HWND(new[0]["hwnd"]), ctypes.byref(r))
                        if r.right - r.left > 60 and _on():
                            at((r.left + r.right) // 2, r.top + min(120, (r.bottom - r.top) // 2), f"Opened {name}")
                    return
            except Exception:
                return
    threading.Thread(target=look, daemon=True).start()


def searched(query: str) -> None:
    """Glide to Google's search box in the browser in front."""
    try:
        if not _on():
            return
        from tools import windows
        from tools.google_answer import _uia
        auto, U = _uia()
        hwnd = _user32.GetForegroundWindow()
        if not any(w["hwnd"] == hwnd and w["proc"] in windows._BROWSERS for w in windows._windows()):
            return
        root = auto.ElementFromHandle(hwnd)
        for kind in (U.UIA_ComboBoxControlTypeId, U.UIA_EditControlTypeId):
            box = root.FindFirst(U.TreeScope_Descendants, auto.CreateAndCondition(
                auto.CreatePropertyCondition(U.UIA_ControlTypePropertyId, kind),
                auto.CreatePropertyCondition(U.UIA_NamePropertyId, "Search")))
            if box:
                return element(box, f"Searching: {query}")
    except Exception:
        pass


# Things done with no button to point at: (what the label says, where he goes).
_DOING = {
    "controls": ("Setting the laptop", "tray"), "power": ("Laptop power", "tray"), "laptop": ("Checking the laptop", "tray"),
    "music_control": ("Controlling the music", "music"), "clipboard": ("Reading what you copied", "front"),
    "reminder": ("Your reminders", "tray"), "set_reminder": ("Setting a reminder", "tray"), "cancel_reminder": ("Cancelling a reminder", "tray"),
    "calendar": ("Your calendar", "front"), "run_command": ("Running a command", "front"), "analyse_screen": ("Looking at the screen", "front"),
    "list_open_windows": ("Checking what is open", "front"), "create_document": ("Making a document", "front"),
    "create_presentation": ("Making a presentation", "front"), "open_slide_maker": ("Opening a slide maker", "front"),
    "read_file": ("Reading a file", "front"), "write_file": ("Writing a file", "front"), "edit_file": ("Editing a file", "front"),
    "delete_file": ("Deleting a file", "front"), "move_file": ("Moving a file", "front"), "undo_file_change": ("Undoing a change", "front"),
    "list_dir": ("Looking in a folder", "front"), "find_on_laptop": ("Finding a file", "front"), "summarize_folder": ("Reading a folder", "front"),
    "search_brain": ("Searching your notes", "front"), "web_search": ("Searching the web", "front"), "news_search": ("Getting the news", "front"),
    "check_inbox": ("Checking your inbox", "front"), "draft_email": ("Writing a draft", "front"), "ask_claude": ("Asking Claude", "front"),
    "routine": ("Running your routine", "front"),
}


def _place(where: str) -> tuple:
    if where == "tray":                                 # volume, battery and the clock live there
        area = wintypes.RECT()
        _user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)
        return area.right - 150, area.bottom - 12
    if where == "music":
        from tools import my_tabs
        tab = next((t[1].tab for t in my_tabs._open_tabs() if "audio playing" in t[0].lower()), None) \
            or next((t[1].tab for t in my_tabs._open_tabs() if "youtube" in t[0].lower()), None)
        if tab is not None:
            r = tab.CurrentBoundingRectangle
            if r.right > r.left:
                return (r.left + r.right) // 2, (r.top + r.bottom) // 2
    r = wintypes.RECT()                                 # the window he is looking at
    hwnd = _user32.GetForegroundWindow()
    if hwnd and _user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r)) and r.right - r.left > 200:
        return (r.left + r.right) // 2, r.top + (r.bottom - r.top) * 2 // 5
    return _user32.GetSystemMetrics(0) // 2, _user32.GetSystemMetrics(1) * 2 // 5


def doing(tool: str) -> None:
    """"if any operation in the laptop is going on, I want the cursor to move and be seen"). Never waited
    for."""
    what = _DOING.get(tool)
    if not what:
        return

    def go():
        try:
            if _on():
                with _Pixels():
                    at(*_place(what[1]), what[0])
        except Exception:
            pass
    threading.Thread(target=go, daemon=True).start()
