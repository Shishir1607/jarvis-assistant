# interfaces/power_state.py — tell the phone when the laptop sleeps, restarts or shuts down.
#
# Windows says so to every top-level window just before it happens, so a hidden
# one is enough. Which of restart and shutdown it is comes from the System log
# (event 1074), written before programs are told to close.
import ctypes
import subprocess
import threading
import uuid
from ctypes import wintypes

WM_QUERYENDSESSION, WM_ENDSESSION, WM_POWERBROADCAST = 0x11, 0x16, 0x218
SUSPEND, RESUME_SUSPEND, RESUME_AUTO, SETTING = 0x4, 0x7, 0x12, 0x8013
LID = "{BA3E0F4D-B817-4094-A2D1-D56379E6A0F3}"
_lid = {"sleeps": False, "shut": False}


def stay_awake() -> None:
    """The phone is using the laptop: start Windows' idle clock again, as a key press would. Nothing is
    held on: left alone, it sleeps."""
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(0x1)     # ES_SYSTEM_REQUIRED, once
    except Exception:
        pass


def lid_sleeps() -> bool:
    """Does closing the lid put it to sleep, plugged in and on battery? If not, a shut lid means nothing."""
    try:
        out = subprocess.run(["powercfg", "/qh", "SCHEME_CURRENT", "4f971e89-eebd-4455-a8de-9e59040e7347",
                              "5ca83367-6e45-459f-a27b-476b1d01c936"], capture_output=True, text=True, timeout=5,
                             creationflags=0x08000000).stdout
        now = [int(line.rsplit("0x", 1)[1], 16) for line in out.splitlines() if "Current" in line and "0x" in line]
        return len(now) == 2 and all(now)
    except Exception:
        return False


def lid(is_open: bool) -> str | None:
    was, _lid["shut"] = _lid["shut"], not is_open
    if not _lid["sleeps"]:
        return None
    return "sleeping" if not is_open else "awake" if was else None


def ending() -> str:
    """"restarting" or "shutting down", from the shutdown request just logged."""
    try:
        out = subprocess.run(
            ["wevtutil", "qe", "System", "/c:1", "/rd:true", "/f:text",
             "/q:*[System[(EventID=1074) and TimeCreated[timediff(@SystemTime) <= 120000]]]"],
            capture_output=True, text=True, timeout=3, creationflags=0x08000000).stdout
        return "restarting" if "restart" in out.lower() else "shutting down"
    except Exception:
        return "shutting down"


def state_for(message: int, wparam: int) -> str | None:
    if message == WM_POWERBROADCAST:
        if wparam == SUSPEND:
            return "sleeping"
        if wparam == RESUME_SUSPEND or wparam == RESUME_AUTO and not (_lid["shut"] and _lid["sleeps"]):
            return "awake"                          # with the lid shut it only stirs, and sleeps again
    if message == WM_QUERYENDSESSION:
        return ending()
    if message == WM_ENDSESSION and not wparam:       # the shutdown was called off
        return "awake"
    return None


def watch(announce) -> None:
    """Call [announce](state) from a background thread. Never raises."""
    def run():
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            LRESULT = ctypes.c_ssize_t
            WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                                         wintypes.WPARAM, wintypes.LPARAM)
            user32.DefWindowProcW.restype = LRESULT
            user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT,
                                              wintypes.WPARAM, wintypes.LPARAM]

            class GUID(ctypes.Structure):
                _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

            class Setting(ctypes.Structure):
                _fields_ = [("which", GUID), ("length", wintypes.DWORD), ("data", wintypes.DWORD)]

            lid_id = GUID.from_buffer_copy(uuid.UUID(LID).bytes_le)
            _lid["sleeps"] = lid_sleeps()

            def proc(hwnd, message, wparam, lparam):
                if message == WM_POWERBROADCAST and wparam == SETTING and lparam:
                    got = ctypes.cast(lparam, ctypes.POINTER(Setting)).contents
                    state = lid(bool(got.data)) if bytes(got.which) == bytes(lid_id) else None
                else:
                    state = state_for(message, wparam)
                if state:
                    try:
                        announce(state)
                    except Exception:
                        pass
                return user32.DefWindowProcW(hwnd, message, wparam, lparam)

            class WNDCLASS(ctypes.Structure):
                _fields_ = [("style", wintypes.UINT), ("proc", WNDPROC), ("a", ctypes.c_int),
                            ("b", ctypes.c_int), ("instance", wintypes.HINSTANCE),
                            ("icon", wintypes.HANDLE), ("cursor", wintypes.HANDLE),
                            ("brush", wintypes.HANDLE), ("menu", wintypes.LPCWSTR),
                            ("name", wintypes.LPCWSTR)]

            kernel32 = ctypes.WinDLL("kernel32")
            kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
            wc = WNDCLASS(proc=WNDPROC(proc), instance=kernel32.GetModuleHandleW(None),
                          name="JarvisPowerWatch")
            user32.RegisterClassW(ctypes.byref(wc))
            user32.CreateWindowExW.restype = wintypes.HWND
            user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                               wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                               ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                               wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
            hwnd = user32.CreateWindowExW(0, wc.name, wc.name, 0, 0, 0, 0, 0, None, None, wc.instance, None)
            user32.RegisterPowerSettingNotification.argtypes = [wintypes.HANDLE, ctypes.POINTER(GUID), wintypes.DWORD]
            user32.RegisterPowerSettingNotification.restype = wintypes.HANDLE
            user32.RegisterSuspendResumeNotification.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            user32.RegisterSuspendResumeNotification.restype = wintypes.HANDLE
            watching = [bool(user32.RegisterPowerSettingNotification(hwnd, ctypes.byref(lid_id), 0)),
                        bool(user32.RegisterSuspendResumeNotification(hwnd, 0))]
            print(f"[power] watching lid and sleep: {watching}, lid sleeps: {_lid['sleeps']}", flush=True)
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as e:
            print(f"[power] not watching: {type(e).__name__}: {e}"[:200], flush=True)

    threading.Thread(target=run, daemon=True, name="jarvis-power").start()
