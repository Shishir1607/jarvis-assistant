# tools/laptop.py — the laptop itself: battery, memory, space, startup apps, and what he used.
#
# These are read from Windows, with no model. App use is counted from now on: only the app's name
# and its seconds, never a window title, only while he is at the laptop, and only in
# data/app_use.json. "Stop counting my app use" ends it.
import ctypes
import json
import re
import shutil
import threading
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import psutil

_FILE = Path(__file__).resolve().parent.parent / "data" / "app_use.json"
EVERY_S, AWAY_S, KEEP_DAYS = 5, 120, 30
_lock = threading.Lock()
_LEAD = r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:please )?(?:(?:can|could) you )?(?:please )?(?:tell me |check |show me )?"
_END = r"(?: (?:right )?now| currently| please| left| jarvis| sir)*\W*$"
_MY = r"(?:the |my |this |your )?(?:laptop'?s? |computer'?s? |pc'?s? |system'?s? )?"
_RX = [
    ("battery", re.compile(_LEAD + r"(?:(?:what(?:'s|s| is)|how(?:'s|s| is)|how much) )?" + _MY + r"(?:battery|charge)(?: (?:level|percentage|percent|status|life))?(?: (?:do i have|is left|is there|(?:on|in|of|for) (?:my|the|this) (?:laptop|computer|pc)|have i got|is remaining|remaining))*" + _END, re.I)),
    ("battery", re.compile(_LEAD + r"is " + _MY + r"(?:laptop |battery )?(?:charging|plugged in)" + _END, re.I)),
    ("memory", re.compile(_LEAD + r"(?:(?:what(?:'s|s| is)|how much|which (?:app|program)s?(?: is| are)?) )(?:using )?" + _MY + r"(?:most (?:of )?(?:my |the )?)?(?:memory|memories|ram)\b.{0,70}$", re.I)),
    ("status", re.compile(_LEAD + r"(?:(?:what(?:'s|s| is)|how(?:'s|s| is)) )?" + _MY + r"(?:(?:laptop|computer|pc|system) (?:status|health|stats|doing)|(?:cpu|processor)(?: usage| use| load)?|(?:laptop|computer|pc|system) check)" + _END, re.I)),
    ("status", re.compile(_LEAD + r"why is (?:my |the |this )?(?:laptop|computer|pc) (?:so )?(?:slow|hot|lagging)" + _END, re.I)),
    ("space", re.compile(_LEAD + r"how much (?:free )?(?:disk |storage |hard disk )?(?:space|storage)\b(?: do i have| is| left| free| on (?:my|the|this) (?:laptop|computer|pc|disk|drive))*" + _END, re.I)),
    ("startup", re.compile(_LEAD + r"(?:which|what) (?:apps?|programs?|applications?) (?:start|run|open|launch)s?(?: up)?(?: automatically)? (?:when|at|on|with) .{0,40}(?:start|boot|turn|startup|login|windows)\w*.{0,12}$", re.I)),
    ("startup", re.compile(_LEAD + r"(?:what are )?(?:my |the )?(?:startup|start-up) (?:apps?|programs?)" + _END, re.I)),
    ("used", re.compile(_LEAD + r"(?:which|what) (?:apps?|programs?|applications?) (?:have i|did i|do i|i have|i) (?:been )?(?:us\w+)(?: the)?(?: most)?(?: (?P<day>today|yesterday))?" + _END, re.I)),
    ("used", re.compile(_LEAD + r"(?:what(?:'s|s| is) )?my (?:screen time|app usage|most used apps?)(?: (?:for )?(?P<day>today|yesterday))?" + _END, re.I)),
    ("stop", re.compile(_LEAD + r"(?:stop|don'?t) (?:counting|tracking|count|track)(?: my)? (?:app|apps|screen)(?: (?:use|usage|time))?" + _END, re.I)),
    ("start", re.compile(_LEAD + r"(?:start|resume) (?:counting|tracking)(?: my)? (?:app|apps|screen)(?: (?:use|usage|time))?" + _END, re.I)),
]
_NAMES = {"msedge": "Edge", "code": "VS Code", "explorer": "File Explorer", "winword": "Word", "powerpnt": "PowerPoint",
          "windowsterminal": "Terminal", "applicationframehost": "", "lockapp": "", "searchhost": "", "shellexperiencehost": "",
          "startmenuexperiencehost": "", "memcompression": "Windows (compressed memory)", "msedgewebview2": "Edge web views",
          "calculatorapp": "Calculator", "time": "Clock", "kicad": "KiCad", "whatsapp.root": "WhatsApp", "ollama": "Ollama", "pythonw": "Python (Jarvis and others)", "python": "Python"}


def wanted(text: str):
    text = (text or "").strip()
    if len(text) > 120:
        return None
    if re.match(r"^\W*(?:jarvis\W+)?what(?:'s|s| is) (?:the |a )?(?:memory|ram|battery|cpu|processor|storage|space)\W*$", text, re.I):
        return None                                 # what it is, not how his is doing
    for what, rx in _RX:
        m = rx.match(text)
        if m:
            return what, (m.groupdict().get("day") or "today").lower()
    return None


def _name(exe: str) -> str:
    stem = re.sub(r"\.exe$", "", exe or "", flags=re.I)
    return _NAMES.get(stem.lower(), stem[:1].upper() + stem[1:])


def _list(items) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def _for(seconds: float) -> str:
    m = int(seconds // 60)
    if m < 1:
        return "under a minute"
    h, m = divmod(m, 60)
    parts = ([f"{h} hour{'s' if h > 1 else ''}"] if h else []) + ([f"{m} minute{'s' if m > 1 else ''}"] if m else [])
    return " ".join(parts)


def battery() -> str:
    b = psutil.sensors_battery()
    if b is None:
        return "I can't see a battery on this laptop, sir."
    pct = f"{round(b.percent)} percent"
    if b.power_plugged:
        return f"{pct}, sir, and it's plugged in."
    left = f", about {_for(b.secsleft)} left" if 0 < (b.secsleft or -1) < 86400 else ""
    return f"{pct}{left}, sir. It isn't plugged in."


def _hogs(n: int = 3) -> list:
    use = Counter()
    for p in psutil.process_iter(["name", "memory_info"]):
        if p.info["memory_info"]:
            use[_name(p.info["name"]) or "Windows"] += p.info["memory_info"].rss
    return [(name, b) for name, b in use.most_common(n)]


def _gb(b: float) -> str:
    return f"{b / 2**30:.1f} GB" if b >= 2**30 else f"{round(b / 2**20, -1):.0f} MB"


def memory() -> str:
    m = psutil.virtual_memory()
    return (f"{round(m.percent)} percent of the memory is in use, sir: {_gb(m.total - m.available)} of {_gb(m.total)}. "
            f"The most goes to {_list(f'{n} with {_gb(b)}' for n, b in _hogs())}.")


def space() -> str:
    parts = []
    for d in ("C:\\", "D:\\"):
        try:
            u = shutil.disk_usage(d)
            parts.append(f"{u.free / 2**30:.0f} GB free of {u.total / 2**30:.0f} on {d[0]}")
        except OSError:
            continue
    return f"There is {_list(parts)}, sir." if parts else "I couldn't read the disks, sir."


def status() -> str:
    cpu, m = psutil.cpu_percent(interval=0.6), psutil.virtual_memory()
    busy = "It's working hard" if cpu > 80 else "Memory is nearly full" if m.percent > 85 else "It's doing fine"
    b = psutil.sensors_battery()
    top = _hogs(1)[0]
    return (f"{busy}, sir. The processor is at {round(cpu)} percent and memory at {round(m.percent)} percent, mostly {top[0]} with {_gb(top[1])}."
            + (f" The battery is at {round(b.percent)} percent{', plugged in' if b.power_plugged else ''}." if b else ""))


_RUN = r"Software\Microsoft\Windows\CurrentVersion"


def startup_rows() -> list:
    """[{id, name, on, all}]: what starts with Windows, its switch in Task Manager, and whether it is for all users."""
    import winreg as r
    out = []
    for hive in (r.HKEY_CURRENT_USER, r.HKEY_LOCAL_MACHINE):
        try:
            with r.OpenKey(hive, _RUN + r"\Run") as k:
                names = [r.EnumValue(k, i)[0] for i in range(r.QueryInfoKey(k)[1])]
        except OSError:
            continue
        for raw in names:
            ok = True
            try:                                    # Task Manager's switch: an odd first byte is off
                with r.OpenKey(hive, _RUN + r"\Explorer\StartupApproved\Run") as a:
                    ok = r.QueryValueEx(a, raw)[0][0] % 2 == 0
            except OSError:
                pass
            n = {"rtkauduservice": "Realtek Audio", "securityhealth": "Windows Security", "wavessvc": "Waves Audio"}.get(raw.lower(), raw)
            n = re.sub(r"_[0-9A-F]{16,}$|\.exe$", "", n, flags=re.I)
            n = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", n).strip()
            out.append({"id": raw, "name": n, "on": ok, "all": hive == r.HKEY_LOCAL_MACHINE})
    return out


def set_startup(ident: str, on: bool) -> bool:
    """Task Manager's own switch for one of his startup apps; True once it reads back as asked."""
    import winreg as r
    try:
        with r.CreateKeyEx(r.HKEY_CURRENT_USER, _RUN + r"\Explorer\StartupApproved\Run", 0, r.KEY_SET_VALUE) as k:
            r.SetValueEx(k, ident, 0, r.REG_BINARY, (b"\x02" if on else b"\x03") + b"\x00" * 11)
    except OSError:
        return False
    return any(x["id"] == ident and not x["all"] and x["on"] == on for x in startup_rows())


def startup() -> str:
    rows = startup_rows()
    on, off = [x["name"] for x in rows if x["on"]], [x["name"] for x in rows if not x["on"]]
    if not on:
        return "Nothing in the usual startup list is switched on, sir."
    on = sorted(set(on), key=str.lower)
    return (f"{len(on)} start with Windows, sir: {_list(on)}." + (f" {len(set(off))} more are switched off." if off else "")
            + " Store apps have their own list in Settings, under Startup.")


# ── what he used ──────────────────────────────────────────────────────────────
def _load() -> dict:
    try:
        got = json.loads(_FILE.read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d: dict) -> None:
    keep = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
    d["days"] = {k: v for k, v in d.get("days", {}).items() if k >= keep}
    _FILE.parent.mkdir(exist_ok=True)
    tmp = _FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d), encoding="utf-8")
    tmp.replace(_FILE)


class _Last(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint), ("tick", ctypes.c_uint)]


def _away() -> float:
    x = _Last(8, 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(x))
    return ((ctypes.windll.kernel32.GetTickCount() - x.tick) & 0xFFFFFFFF) / 1000


def _front() -> str:
    u = ctypes.windll.user32
    h = u.GetForegroundWindow()
    pid = ctypes.c_ulong()
    u.GetWindowThreadProcessId(h, ctypes.byref(pid))
    try:
        exe = psutil.Process(pid.value).name()
    except psutil.Error:
        return ""
    if exe.lower() == "applicationframehost.exe":       # a Store app: its window is named after the app
        t = ctypes.create_unicode_buffer(60)
        u.GetWindowTextW(h, t, 60)
        return t.value if t.value in ("Calculator", "Clock", "Settings", "Photos", "Camera", "Microsoft Store") else "Store app"
    return _name(exe)


def watch() -> None:
    """Count, quietly, from now on. Saved once a minute."""
    def run():
        new, saved = Counter(), time.time()
        while True:
            time.sleep(EVERY_S)
            try:
                app = _front() if _away() < AWAY_S else ""
                if app:
                    new[app] += EVERY_S
                if new and time.time() - saved >= 60:
                    with _lock:
                        d = _load()
                        if not d.get("off"):
                            day = d.setdefault("days", {}).setdefault(date.today().isoformat(), {})
                            for a, s in new.items():
                                day[a] = day.get(a, 0) + s
                            d.setdefault("since", time.strftime("%Y-%m-%d %H:%M"))
                            _save(d)
                    new.clear()
                    saved = time.time()
            except Exception:
                continue
    threading.Thread(target=run, daemon=True, name="app-use").start()


def used(day: str = "today") -> str:
    d = _load()
    if d.get("off"):
        return "I'm not counting your app use, sir. Say \"start counting my app use\" if you want it."
    when = date.today() - timedelta(days=1 if day == "yesterday" else 0)
    got = Counter(d.get("days", {}).get(when.isoformat(), {}))
    since = d.get("since", "")
    if not got:
        return "I have only just started counting, sir. Ask me again in a while." if day == "today" else "I have nothing counted for yesterday, sir."
    said = f"{_list(f'{a} for {_for(s)}' for a, s in got.most_common(4))}, sir."
    return f"{day.capitalize()}, mostly " + said + (f" I began counting at {since[11:]}." if since.startswith(when.isoformat()) else "")


def reply(want) -> str:
    what, day = want
    if what in ("stop", "start"):
        with _lock:
            d = _load()
            d["off"] = what == "stop"
            if what == "stop":
                d["days"] = {}
            _save(d)
        return "Stopped, sir, and I've cleared what I had counted." if what == "stop" else "I'm counting again, sir."
    if what == "used":
        return used(day)
    return {"battery": battery, "memory": memory, "space": space, "status": status, "startup": startup}[what]()
