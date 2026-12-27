"""Jarvis for the laptop: a real application window, not a browser page.

Jarvis.exe starts the Jarvis server if it is not running, then shows the interface in its
own window (WebView2, no address bar, no tabs). A small always-on-top orb in the same
process mirrors the main window and appears whenever sir is in another program, so Jarvis
stays visible and a tap stops him. Build: app\\build.ps1  (needs pywebview, pyinstaller).
"""
import ctypes
import os
import subprocess
import sys
import time
import urllib.request
from ctypes import wintypes

import webview

ROOT = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) \
    else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
                      "--autoplay-policy=no-user-gesture-required")


def _env(key: str, default: str = "") -> str:
    try:
        for line in open(os.path.join(ROOT, ".env"), encoding="utf-8"):
            if line.strip().startswith(key + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return default


PORT = int(_env("JARVIS_WEB_PORT", "8000"))
BASE = f"http://127.0.0.1:{PORT}/"
TITLE = "Jarvis"
MINI_W, MINI_H = 250, 300        # the small Jarvis; the same numbers are in App.css (.mini)
MINI_TITLE = "Jarvis Mini"
MUTEX = "Local\\JarvisLaptopApp"
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
# Handles are pointer sized; ctypes would cut them to 32 bits by default.
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
for _f in (gdi32.CreateEllipticRgn, gdi32.CreateRoundRectRgn, gdi32.CreateRectRgn):
    _f.restype = wintypes.HANDLE
gdi32.CombineRgn.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE, ctypes.c_int]
gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
user32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HANDLE, wintypes.BOOL]
EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def first_copy() -> bool:
    """Take the app's mutex. The handle is never closed: Windows frees it when we exit."""
    ctypes.set_last_error(0)
    handle = kernel32.CreateMutexW(None, False, MUTEX)
    # 183 already exists; 5 access denied, which is a copy running as administrator.
    # Any other failure must not stop Jarvis from opening.
    return ctypes.get_last_error() not in ((183,) if handle else (5,))


def program_of(pid: int) -> str:
    """Full path of the program a process runs, or "" if Windows will not say."""
    handle = kernel32.OpenProcess(0x1000, False, pid)     # QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(32768)
        buf = ctypes.create_unicode_buffer(size.value)
        ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        return os.path.normcase(buf.value) if ok else ""
    finally:
        kernel32.CloseHandle(handle)


def visible_windows() -> list:
    """(hwnd, pid, title) of every visible top-level window; a minimised one counts."""
    found = []

    def visit(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            found.append((hwnd, pid.value, buf.value))
        return True

    user32.EnumWindows(EnumProc(visit), 0)
    return found


def running_window():
    """The other copy's main window. The title alone is not enough, other programs have a
    "Jarvis" window too; the program alone is not either, the orb belongs to it as well."""
    mine = program_of(os.getpid())
    for hwnd, pid, title in visible_windows():
        if title == TITLE and pid != os.getpid() and mine and program_of(pid) == mine:
            return hwnd
    return None


def bring_forward(hwnd) -> None:
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)                        # SW_RESTORE
    # Windows refuses the foreground to a background process. Sharing the current
    # foreground thread's input for a moment allows it, without pressing any key.
    fg = user32.GetForegroundWindow()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    me = kernel32.GetCurrentThreadId()
    attached = bool(fg_tid and fg_tid != me and user32.AttachThreadInput(me, fg_tid, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(me, fg_tid, False)


def server_up() -> bool:
    try:
        urllib.request.urlopen(BASE, timeout=1)
        return True
    except Exception:
        return False


def start_server() -> None:
    if server_up():
        return
    py = next((p for p in (os.path.join(os.path.dirname(sys.executable), "pythonw.exe"),
                           r"C:\Python312\pythonw.exe") if os.path.isfile(p)), "pythonw")
    subprocess.Popen([py, os.path.join(ROOT, "jarvis_server.pyw")], cwd=ROOT, close_fds=True,
                     creationflags=0x00000008 | 0x08000000)
    for _ in range(80):
        time.sleep(0.5)
        if server_up():
            return


def foreground_title() -> str:
    hwnd = user32.GetForegroundWindow()
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value.lower()


class Presence:
    """Whether the small Jarvis should be on screen. He appears while Jarvis works and sir is in
    another program, and leaves when sir comes back to Jarvis or Jarvis has been quiet a while.

    Showing him took the focus, which looked like sir being back in Jarvis, so he was hidden, and so on;
    a window with no title (a browser starting) and the gap between two sentences hid him too."""
    QUIET = 3.0            # seconds without work before he leaves
    BACK = 0.5             # seconds sir must have been back in Jarvis's own window

    def __init__(self):
        self.shown, self._busy_at, self._back_since = False, -1e9, None

    def update(self, now: float, title: str, state) -> bool:
        title = (title or "").strip().lower()
        if state in ("thinking", "speaking"):
            self._busy_at = now
        if title == TITLE.lower():
            self._back_since = now if self._back_since is None else self._back_since
        elif title:
            self._back_since = None
        if self.shown:
            back = self._back_since is not None and now - self._back_since >= self.BACK
            self.shown = not back and now - self._busy_at < self.QUIET
        else:
            self.shown = now == self._busy_at and bool(title) and title not in (TITLE.lower(), MINI_TITLE.lower())
        return self.shown


def watch(main, mini) -> None:
    who, on = Presence(), False
    while True:
        time.sleep(0.4 if on else 0.7)
        try:
            title = foreground_title()
            state = None
            if on or (title and title != TITLE.lower()):      # asking wakes his page: only when needed
                try:
                    state = mini.evaluate_js("window.__jarvisState")
                except Exception:
                    state = None
            want = who.update(time.monotonic(), title, state)
            if want and on:
                glass(mini_hwnd())
            if want != on:
                show_mini() if want else hide_mini()
                on = want
        except Exception:
            time.sleep(1)


class _Blur(ctypes.Structure):
    _fields_ = [("flags", wintypes.DWORD), ("enable", wintypes.BOOL),
                ("region", wintypes.HANDLE), ("max", wintypes.BOOL)]


def mini_hwnd():
    return user32.FindWindowW(None, MINI_TITLE)


def glass(hwnd) -> None:
    """Truly see-through: no backdrop, no dark glass, no frame, and the page's own transparency
    respected. Done again on every showing, because Windows or a library may undo it."""
    for what, value in ((38, 1), (20, 0), (2, 1)):
        dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), what, ctypes.byref(ctypes.c_int(value)), 4)
    dwmapi.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), ctypes.byref((ctypes.c_int * 4)()))
    region = gdi32.CreateRectRgn(0, 0, -1, -1)
    blur = _Blur(3, True, region, False)
    dwmapi.DwmEnableBlurBehindWindow(wintypes.HWND(hwnd), ctypes.byref(blur))
    gdi32.DeleteObject(region)


def dress(mini) -> None:
    """Once, after his page has loaded: make the window truly see-through, so the light fades
    into whatever is behind it; keep it off the taskbar; never let it take the keyboard."""
    hwnd = mini_hwnd()
    try:
        from System import Action
        from System.Drawing import Color
        form = mini.native

        def black():                       # black with no opacity is what Windows lets through
            form.BackColor = Color.Black
            form.browser.webview.BackColor = Color.Black
            form.browser.webview.DefaultBackgroundColor = Color.Transparent
        form.Invoke(Action(black))
        # This window never wants a title bar theme.
        form.update_title_bar_theme = lambda *_: None
    except Exception:
        pass
    glass(hwnd)
    hide_mini()
    style = user32.GetWindowLongW(hwnd, -20)
    user32.SetWindowLongW(hwnd, -20, (style & ~0x40000) | 0x80 | 0x08000000)   # tool window, no activate
    k = (user32.GetDpiForWindow(hwnd) or 96) / 96
    w, h = int(round(MINI_W * k)), int(round(MINI_H * k))
    area = wintypes.RECT()
    user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(area), 0)             # screen minus taskbar
    user32.SetWindowPos(hwnd, 0, area.right - w - 20, area.bottom - h - 14, w, h, 0x0004 | 0x0010)
    # Clicks beside the light and under the words reach the program behind.
    px = lambda v: int(round(v * k))
    light = gdi32.CreateEllipticRgn(px(2), px(2), px(248), px(248))
    line = gdi32.CreateRoundRectRgn(0, px(246), w, h, px(28), px(28))
    gdi32.CombineRgn(light, light, line, 2)               # RGN_OR
    gdi32.DeleteObject(line)
    user32.SetWindowRgn(hwnd, light, True)                # Windows owns the region from here


def show_mini() -> None:
    """On top, where sir last left him, without touching what sir is typing in."""
    hwnd = mini_hwnd()
    glass(hwnd)
    user32.SetWindowPos(hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)


def hide_mini() -> None:
    user32.ShowWindow(mini_hwnd(), 0)


def fit(rect, area) -> tuple:
    """(x, y, w, h): the window wholly inside the screen, centred if it had to move. At 150 %
    scaling the usual size is taller than the screen, and the typing box was below its edge."""
    w, h = min(rect[2] - rect[0], area[2] - area[0]), min(rect[3] - rect[1], area[3] - area[1])
    inside = (rect[0] >= area[0] and rect[1] >= area[1] and rect[2] <= area[2] and rect[3] <= area[3])
    if inside:
        return rect[0], rect[1], w, h
    return area[0] + (area[2] - area[0] - w) // 2, area[1] + (area[3] - area[1] - h) // 2, w, h


class _Monitor(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("all", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


def fit_main() -> None:
    hwnd = user32.FindWindowW(None, TITLE)
    if not hwnd or user32.IsZoomed(hwnd) or user32.IsIconic(hwnd):
        return
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    user32.MonitorFromWindow.restype = wintypes.HANDLE
    info = _Monitor(size=ctypes.sizeof(_Monitor))
    if not user32.GetMonitorInfoW(wintypes.HANDLE(user32.MonitorFromWindow(hwnd, 2)), ctypes.byref(info)):
        return
    a = info.work
    x, y, w, h = fit((r.left, r.top, r.right, r.bottom), (a.left, a.top, a.right, a.bottom))
    user32.SetWindowPos(hwnd, 0, x, y, w, h, 0x0004 | 0x0010)


def main() -> None:
    if not first_copy():
        hwnd = running_window()
        if hwnd:
            bring_forward(hwnd)
        return                            # no window found: still never a second copy
    start_server()
    token = _env("JARVIS_ACCESS_TOKEN")
    main_win = webview.create_window(TITLE, f"{BASE}#token={token}", width=1200, height=760,
                                     min_size=(900, 600), background_color="#0a0502")
    # Made off the screen: a see-through window shows itself once while its page loads.
    mini = webview.create_window(MINI_TITLE, f"{BASE}#mini", width=MINI_W, height=MINI_H, x=-4000, y=0,
                                 frameless=True, on_top=True, easy_drag=True, resizable=False,
                                 transparent=True, focus=False, background_color="#000000")
    # pywebview runs until its last window closes. The hidden orb would keep a windowless
    # process alive, holding the mutex, and Jarvis could then never be opened again.
    main_win.events.closed += lambda: mini.destroy()
    import threading
    always = "--orb" in sys.argv          # test switch: keep the orb on screen
    def go():
        main_win.events.shown.wait(20)        # before this there is no window to measure
        fit_main()
        mini.events.loaded.wait(20)
        time.sleep(0.5)
        dress(mini)
        if foreground_title() in ("", MINI_TITLE.lower()):
            bring_forward(user32.FindWindowW(None, TITLE))
        if always:
            show_mini()
        else:
            threading.Thread(target=watch, args=(main_win, mini), daemon=True).start()
    webview.start(go,
                  storage_path=os.path.join(ROOT, "data", "app_profile"), private_mode=False,
                  icon=os.path.join(ROOT, "jarvis.ico"))


if __name__ == "__main__":
    main()
