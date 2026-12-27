# tools/startapps.py — the installed apps, as the Start menu lists them.
# Kept apart from tools/files.py, which never starts a process: this runs one
# fixed PowerShell command with no input from sir in it.
import json
import re
import subprocess
import threading
import time

_START_TTL = 600
_start_cache = {"at": 0.0, "apps": []}
_START_JUNK = re.compile(r"uninstall|release notes|readme|\bfaq\b|\bhelp\b|documentation|"
                         r"command prompt|tcl shell|install drivers|website|manual", re.I)


def start_apps() -> list:
    """[(name, launch id)] for every app in the Start menu; kept, and refreshed every ten minutes."""
    if _start_cache["apps"]:
        if time.time() - _start_cache["at"] >= _START_TTL:      # old: use it, and look again behind it
            _start_cache["at"] = time.time()
            threading.Thread(target=_list, daemon=True).start()
        return _start_cache["apps"]
    return _list()


def _list() -> list:
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                            "Get-StartApps | ConvertTo-Json -Compress"],
                           capture_output=True, text=True, timeout=20)
        rows = json.loads(r.stdout or "[]")
        rows = [rows] if isinstance(rows, dict) else rows
        apps = [(x["Name"], x["AppID"]) for x in rows
                if x.get("Name") and x.get("AppID") and not _START_JUNK.search(x["Name"])]
    except Exception:
        apps = []
    if apps:
        _start_cache.update(at=time.time(), apps=apps)
    return apps


