# tools/lightapps.py: the light strip follows the music through LedFx, or the screen through HyperHDR.
#
# Both are started when he asks and closed when he stops, and only one runs at a time, or both would
# send colours to the strip at once. LedFx keeps his own settings folder; the strip in it is
# "jarvis-strip". HyperHDR must never open a camera: its camera is set to one that does not exist,
# and is switched off again here.
import ctypes
import json
import os
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
from ctypes import wintypes

LEDFX = os.getenv("JARVIS_LEDFX", r"D:\LedFX\LedFx.exe")
HYPER = os.getenv("JARVIS_HYPERHDR", r"D:\HyperHDR\bin\hyperhdr.exe")
LEDFX_API, HYPER_API = "http://127.0.0.1:8888/api", "http://127.0.0.1:8090/json-rpc"
# How far down the screen the strip looks. The top edge keeps landing on black bars.
MIDDLE = (0.35, 0.65)
STRIP, FIRST_EFFECT = "jarvis-strip", "wavelength"
# HyperHDR's settings. If it was set up from inside another app (the Claude app, say), they may be in that app's
# own copy of AppData, and there is no strip to send to: copy them to a folder and name it in JARVIS_HYPERHDR_DATA.
HYPER_DATA = os.getenv("JARVIS_HYPERHDR_DATA") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "HyperHDR")
HYPER_DB = os.path.join(HYPER_DATA, "db", "hyperhdr.db")
_quiet = {"creationflags": 0x08000000, "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}


def _call(url: str, body=None, method: str | None = None, timeout: float = 6) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _ledfx(method: str, path: str, body=None) -> dict:
    return _call(LEDFX_API + path, body, method)


def _hyper(**body) -> dict:
    return _call(HYPER_API, body)


def _up(check) -> bool:
    try:
        check()
        return True
    except (OSError, ValueError):
        return False


def _ledfx_up() -> bool:
    return _up(lambda: _call(LEDFX_API + "/info", timeout=1.5))


def _hyper_up() -> bool:
    return _up(lambda: _call(HYPER_API, {"command": "serverinfo"}, timeout=1.5))


_starting = threading.Lock()         # opened ahead by warm() and asked for at the same moment: still only one copy


def _start(exe: str, args: list[str], up, wait: int = 30) -> bool:
    with _starting:
        return _start_one(exe, args, up, wait)


def _start_one(exe: str, args: list[str], up, wait: int) -> bool:
    if up():
        return True
    if not os.path.isfile(exe):
        raise RuntimeError(f"{os.path.basename(exe)} is not at {exe}")
    subprocess.Popen([exe, *args], cwd=os.path.dirname(exe), close_fds=True, **_quiet)
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if up():
            return True
        time.sleep(0.4)
    return False


def _screen() -> str:
    """HyperHDR's name for the screen with the full-screen video on it, or the main one. Left to itself it
    joins all screens side by side, and half the strip followed the other one."""
    user, screens = ctypes.windll.user32, []

    class Info(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("all", wintypes.RECT), ("work", wintypes.RECT),
                    ("flags", wintypes.DWORD), ("name", wintypes.WCHAR * 32)]

    class Card(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("name", wintypes.WCHAR * 32), ("card", wintypes.WCHAR * 128),
                    ("flags", wintypes.DWORD), ("id", wintypes.WCHAR * 128), ("key", wintypes.WCHAR * 128)]

    def box(r):
        return r.left, r.top, r.right, r.bottom

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    def a_screen(handle, _dc, _rect, _x):
        i = Info(size=ctypes.sizeof(Info))
        if user.GetMonitorInfoW(wintypes.HMONITOR(handle), ctypes.byref(i)):
            screens.append((box(i.all), i.name, bool(i.flags & 1)))
        return True

    full = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def a_window(handle, _x):                                   # front to back
        h, r, hidden, kind = wintypes.HWND(handle), wintypes.RECT(), wintypes.DWORD(), ctypes.create_unicode_buffer(64)
        user.GetWindowRect(h, ctypes.byref(r))
        user.GetClassNameW(h, kind, 64)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(hidden), 4)
        # not the desktop, nor a see-through overlay (0x20 lets clicks through, 0x80 is a tool window)
        if (user.IsWindowVisible(h) and not hidden.value and kind.value not in ("Progman", "WorkerW")
                and not user.GetWindowLongW(h, -20) & 0xA0):
            full.extend(name for area, name, _ in screens if area == box(r))
        return True

    user.EnumDisplayMonitors(None, None, a_screen, 0)
    user.EnumWindows(a_window, 0)
    name = full[0] if full else next((n for _, n, main in screens if main), "")
    k, card = 0, Card(size=ctypes.sizeof(Card))
    while name and user.EnumDisplayDevicesW(None, k, ctypes.byref(card), 0):
        if card.name == name:
            return f"{name}|{card.card}"
        k += 1
    return "auto"


def _hyper_settings(ip: str) -> None:
    """The strip's address (it changes with the Wi-Fi) and no camera. Only while HyperHDR is closed."""
    if not os.path.isfile(HYPER_DB):
        raise RuntimeError("HyperHDR has lost its settings")
    db = sqlite3.connect(HYPER_DB)
    try:
        row = db.execute("select config from settings where type='device'").fetchone()
        if not row or json.loads(row[0]).get("type") != "wled":
            raise RuntimeError("HyperHDR has lost the strip")
        for kind, new in (("device", {"host": ip, "brightnessMaxLevel": 85}),      # at 128 a bright scene drew 1,048 mA
                           ("videoGrabber", {"device": "none, the screen only"}),
                           ("systemGrabber", {"device": _screen()}),
                           # Bars at the sides (a tall video) are skipped; those above and below never reach MIDDLE.
                           # At 5% a dark scene looked like more bar, so its edge never held still; and
                           # 90 frames, 3.6 s, outlasts the player's buttons, which cover the bottom bar for 3.
                           ("blackborderdetector", {"enable": True, "mode": "default", "threshold": 1, "borderFrameCnt": 90})):
            row = db.execute("select config from settings where type=?", (kind,)).fetchone()
            if row:
                db.execute("update settings set config=? where type=?", (json.dumps({**json.loads(row[0]), **new}), kind))
        # Black must be off: its "backlight" kept every LED at a faint white, and at gamma 1.5 dark grey glowed.
        row = db.execute("select config from settings where type='color'").fetchone()
        if row:
            colour = json.loads(row[0])
            for c in colour.get("channelAdjustment", []):
                c.update(backlightThreshold=0, backlightColored=False, gamma=2.5)
            db.execute("update settings set config=? where type='color'", (json.dumps(colour),))
        row = db.execute("select config from settings where type='leds'").fetchone()
        if row:                                              # left to right stays as it is
            leds = [{**led, "vmin": MIDDLE[0], "vmax": MIDDLE[1]} for led in json.loads(row[0])]
            db.execute("update settings set config=? where type='leds'", (json.dumps(leds),))
        db.commit()
    finally:
        db.close()


def start(mode: str, ip: str, effect: str = "") -> str:
    """Follow "music" or "video". '' when it is going, else what went wrong."""
    try:
        if mode == "music":
            _close_hyper()
            if not _start(LEDFX, ["--host", "127.0.0.1", "-p", "8888", "--no-tray", "--offline"], _ledfx_up):
                return "LedFx did not start"
            device = _ledfx("GET", "/devices")["devices"].get(STRIP)
            if not device:
                return "LedFx has lost the strip"
            if device["config"]["ip_address"] != ip:
                _ledfx("PUT", f"/devices/{STRIP}", {"config": {"ip_address": ip}})
            now = _ledfx("GET", f"/virtuals/{STRIP}")[STRIP]
            on = (now.get("effect") or {}).get("type")
            want = (effect or on or FIRST_EFFECT).lower().strip().replace(" ", "_")
            if want != on:                       # sent again with "config": {}, it lost his settings
                try:
                    _ledfx("POST", f"/virtuals/{STRIP}/effects", {"type": want})       # no config: LedFx uses his last one
                except urllib.error.HTTPError:
                    return f"LedFx has no effect called {effect}"
            _ledfx("PUT", f"/virtuals/{STRIP}", {"active": True})
        else:
            _close_ledfx()
            _close_hyper()                                   # asked again: the video may be on the other screen now
            _hyper_settings(ip)
            if not _start(HYPER, ["--service", "--userdata", HYPER_DATA], _hyper_up):
                return "HyperHDR did not start"
            for part, on in (("VIDEOGRABBER", False), ("SYSTEMGRABBER", True)):
                _hyper(command="componentstate", componentstate={"component": part, "state": on})
        return ""
    except RuntimeError as e:
        return str(e)[:140]
    except (OSError, ValueError, KeyError, sqlite3.Error) as e:
        return f"{type(e).__name__}: {e}"[:140]


def running() -> str:
    """What the lights were last told to follow: "music", "video" or ""."""
    return "video" if _hyper_up() else "music" if _ledfx_up() else ""


def warm() -> None:
    """Open LedFx ahead of being asked, so guests do not wait 20 s for the lights to join the song."""
    try:
        if not _hyper_up():
            _start(LEDFX, ["--host", "127.0.0.1", "-p", "8888", "--no-tray", "--offline"], _ledfx_up)
    except Exception as e:
        print(f"[Lights] {type(e).__name__}", flush=True)


def again() -> None:
    """HyperHDR says hello to the strip once, and when weak Wi-Fi loses that it switches its lights part off
    and sends nothing. Switch it back on, so that it says hello again."""
    try:
        parts = {c["name"]: c["enabled"] for c in _hyper(command="serverinfo")["info"]["components"]}
        if not parts.get("LEDDEVICE", True):
            _hyper(command="componentstate", componentstate={"component": "LEDDEVICE", "state": True})
    except (OSError, ValueError, KeyError):
        pass


def _close_ledfx() -> bool:
    if not _ledfx_up():
        return False
    try:
        _ledfx("PUT", f"/virtuals/{STRIP}", {"active": False})
        _ledfx("POST", "/power", {"action": "shutdown", "timeout": 0})     # its own way out: settings are saved
    except (OSError, ValueError):
        pass
    end = time.monotonic() + 6
    while time.monotonic() < end and _ledfx_up():
        time.sleep(0.4)
    if _ledfx_up():
        # Its settings were saved when it was asked.
        subprocess.run(["taskkill", "/IM", "LedFx.exe", "/F"], **_quiet)
    return True


def _close_hyper() -> bool:
    if not _hyper_up():
        return False
    try:
        _hyper(command="componentstate", componentstate={"component": "SYSTEMGRABBER", "state": False})
        time.sleep(0.3)
    except (OSError, ValueError):
        pass
    subprocess.run(["taskkill", "/IM", "hyperhdr.exe", "/F"], **_quiet)     # it has no way out of its own
    return True


def stop() -> bool:
    """Close whichever is running. True if one was."""
    music, video = _close_ledfx(), _close_hyper()
    return music or video
