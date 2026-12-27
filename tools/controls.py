# tools/controls.py — the laptop's volume, screen brightness and lock, set by Windows and read back.
#
# What is said afterwards is what Windows reports, never what was asked for.
import ctypes
import re
import subprocess

_LEAD = r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:please )?(?:(?:can|could|will) you )?(?:please )?"
_END = r"(?: (?:on|of) (?:the |my )?(?:laptop|computer|pc|screen))?(?: a (?:bit|little))?(?: please| now| jarvis| sir)*\W*$"
_LAP = r"(?:the |my )?(?:laptop'?s? |computer'?s? |pc'?s? |system'?s? )?"
_VOL = _LAP + r"(?:volume|sound)"
_BRI = _LAP + r"(?:screen |display )?(?:brightness|screen)"
_N = r"(?P<n>\d{1,3}) ?(?:%|percent)?"
_RX = [
    ("volume", "set", re.compile(_LEAD + r"(?:(?:set|put|turn|change|make|bring|keep|increase|reduce|decrease|lower|raise) )?" + _VOL + r"(?: (?:up|down))?(?: (?:to|at))? " + _N + _END, re.I)),
    ("volume", "up", re.compile(_LEAD + r"(?:(?:turn|bring) (?:up )?" + _VOL + r"(?: up)?|(?:increase|raise) " + _VOL + r"|" + _VOL + r" up|louder)" + _END, re.I)),
    ("volume", "down", re.compile(_LEAD + r"(?:(?:turn|bring) (?:down )" + _VOL + r"|(?:turn|bring) " + _VOL + r" down|(?:decrease|reduce|lower) " + _VOL + r"|" + _VOL + r" down|quieter)" + _END, re.I)),
    ("volume", "mute", re.compile(_LEAD + r"mute " + _LAP + r"(?:laptop|computer|pc|volume|sound)" + _END, re.I)),
    ("volume", "unmute", re.compile(_LEAD + r"unmute(?: " + _LAP + r"(?:laptop|computer|pc|volume|sound))?" + _END, re.I)),
    ("volume", "ask", re.compile(_LEAD + r"(?:what(?:'s|s| is)|how (?:loud|high) is) " + _VOL + r"(?: (?:at|level|set to))*" + _END, re.I)),
    ("brightness", "set", re.compile(_LEAD + r"(?:(?:set|put|turn|change|make|bring|keep|increase|reduce|decrease|lower|raise) )?" + _BRI + r"(?: (?:up|down))?(?: brightness)?(?: (?:to|at))? " + _N + _END, re.I)),
    ("brightness", "up", re.compile(_LEAD + r"(?:(?:increase|raise|turn up) " + _BRI + r"|turn " + _BRI + r" up|(?:make )?(?:the |my )?screen brighter)" + _END, re.I)),
    ("brightness", "down", re.compile(_LEAD + r"(?:(?:decrease|reduce|lower|turn down|dim) " + _BRI + r"|turn " + _BRI + r" down|(?:make )?(?:the |my )?screen dimmer)" + _END, re.I)),
    ("lock", "", re.compile(_LEAD + r"lock (?:the |my |this )?(?:laptop|computer|pc|screen)" + _END, re.I)),
]


_TENS = {"ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
         "hundred": 100, "a hundred": 100, "one hundred": 100, "full": 100, "maximum": 100, "half": 50, "zero": 0}
_ONES = {w: i + 1 for i, w in enumerate("one two three four five six seven eight nine".split())}
_WORDS = re.compile(r"\b(?:to|at|volume|brightness) (" + "|".join(sorted(_TENS, key=len, reverse=True)) + r")(?:[ -](" + "|".join(_ONES) + r"))?\b", re.I)


def wanted(text: str):
    text = (text or "").strip()
    text = _WORDS.sub(lambda m: m[0][: m.start(1) - m.start()] + str(_TENS[m[1].lower()] + _ONES.get((m[2] or "").lower(), 0)), text)
    if len(text) > 90:
        return None
    for what, how, rx in _RX:
        m = rx.match(text)
        if m:
            n = m.groupdict().get("n")
            return None if n and int(n) > 100 else (what, how, int(n) if n else None)
    return None


def _speaker():
    """Windows' own master volume (Core Audio)."""
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
    from ctypes import POINTER, c_float, c_int, c_void_p, cast
    from ctypes.wintypes import DWORD
    many = lambda *names: [COMMETHOD([], HRESULT, n) for n in names]

    class Volume(IUnknown):
        _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        _methods_ = (many("a", "b", "c") + [COMMETHOD([], HRESULT, "d", (["in"], c_float), (["in"], c_void_p)),
                     COMMETHOD([], HRESULT, "Set", (["in"], c_float), (["in"], c_void_p)),
                     COMMETHOD([], HRESULT, "e", (["out"], POINTER(c_float))),
                     COMMETHOD([], HRESULT, "Get", (["out"], POINTER(c_float)))] + many("f", "g", "h", "i")
                     + [COMMETHOD([], HRESULT, "SetMute", (["in"], c_int), (["in"], c_void_p)),
                        COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(c_int)))])

    class Device(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID)), (["in"], DWORD), (["in"], c_void_p), (["out"], POINTER(c_void_p)))]

    class Devices(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = many("a") + [COMMETHOD([], HRESULT, "Default", (["in"], DWORD), (["in"], DWORD), (["out"], POINTER(POINTER(Device))))]
    comtypes.CoInitialize()
    all_ = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), Devices, comtypes.CLSCTX_ALL)
    return cast(all_.Default(0, 1).Activate(Volume._iid_, comtypes.CLSCTX_ALL, None), POINTER(Volume))


def _wmi(script: str) -> str:
    p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True,
                       timeout=12, creationflags=subprocess.CREATE_NO_WINDOW)
    return p.stdout.strip()


def _brightness(n: int | None) -> int:
    """Set it when [n] is given (a number this file made, never his words), and read it back."""
    ask = "(Get-CimInstance -Namespace root/wmi WmiMonitorBrightness | Select-Object -First 1).CurrentBrightness"
    if n is None:
        return int(_wmi(ask))
    return int(_wmi("Get-CimInstance -Namespace root/wmi WmiMonitorBrightnessMethods | Select-Object -First 1 | "
                    f"Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=[uint32]0;Brightness=[byte]{int(n)}}} | Out-Null; "
                    f"Start-Sleep -Milliseconds 250; {ask}"))


def reply(want) -> str:
    what, how, n = want
    try:
        if what == "lock":
            return "Locking it, sir." if ctypes.windll.user32.LockWorkStation() else "Windows wouldn't lock, sir."
        if what == "volume":
            v = _speaker()
            now = round(v.Get() * 100)
            if how == "mute" or how == "unmute":
                v.SetMute(1 if how == "mute" else 0, None)
                return "Muted, sir." if v.GetMute() else f"The sound is on, sir, at {round(v.Get() * 100)} percent."
            if how != "ask":
                to = n if how == "set" else min(100, now + 10) if how == "up" else max(0, now - 10)
                v.Set(to / 100, None)
                if to and how != "down":
                    v.SetMute(0, None)
            return f"The laptop's volume is at {round(v.Get() * 100)} percent, sir." + (" It is muted." if v.GetMute() else "")
        if how != "set":
            n = _brightness(None) + (15 if how == "up" else -15)
        got = _brightness(max(5, min(100, n)))          # never quite black: he could not see to undo it
        return f"The screen is at {got} percent, sir."
    except Exception as e:
        print(f"[Jarvis] controls: {what} {type(e).__name__}: {e}")
        return f"Windows wouldn't let me change the {what}, sir."
