# tools/alarm.py
# Laptop alarms that survive sleep. Each reminder gets a Windows Scheduled Task
# set to WAKE THE COMPUTER, run even on battery, and run at the next opportunity
# if the laptop was off at the time (so a reminder missed while shut down rings
# when it is switched on). The task fires 20 seconds AFTER the due time: when
# the server is up it delivers the reminder first and removes the task, so sir is
# not alerted twice.
#
# A laptop that is fully shut down cannot ring - that case is covered by the
# phone, which rings from its own clock (phone/lib/alarms.dart).
import os
import subprocess
import sys
from datetime import datetime, timedelta

from config import DB_PATH

TASK_PATH = "\\Jarvis\\"
GRACE = timedelta(seconds=20)
_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alarm.ps1")


def enabled() -> bool:
    return sys.platform == "win32" and os.getenv("JARVIS_DEVICE_ALARMS", "1") != "0"


def _dir(create: bool = False) -> str:
    d = os.path.join(os.path.dirname(DB_PATH), "alarms")
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def _ps(script: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, timeout=30)


def _q(s: str) -> str:
    return s.replace("'", "''")


def register(reminder_id: int, text: str, due: datetime) -> str:
    """Create or replace the wake-from-sleep task. Returns a status for sir."""
    if not enabled():
        return "laptop alarm off"
    rid = int(reminder_id)
    with open(os.path.join(_dir(create=True), f"{rid}.txt"), "w", encoding="utf-8") as f:
        f.write(text)
    when = (due + GRACE).strftime("%Y-%m-%dT%H:%M:%S")
    script = (
        f"$a = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "
        f"'-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File \"{_q(_SCRIPT)}\" -Id {rid}'; "
        f"$t = New-ScheduledTaskTrigger -Once -At '{when}'; "
        f"$s = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable "
        f"-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        f"-ExecutionTimeLimit (New-TimeSpan -Minutes 10); "
        f"Register-ScheduledTask -TaskName 'reminder-{rid}' -TaskPath '{TASK_PATH}' "
        f"-Action $a -Trigger $t -Settings $s -Force | Out-Null"
    )
    try:
        r = _ps(script)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"laptop alarm NOT set ({type(e).__name__})"
    if r.returncode != 0:
        return "laptop alarm NOT set (Task Scheduler refused)"
    return "laptop wake alarm set"


def unregister(reminder_id: int) -> None:
    """Remove the task and its files once the reminder is handled."""
    if not enabled():
        return
    rid = int(reminder_id)
    try:
        _ps(f"Unregister-ScheduledTask -TaskName 'reminder-{rid}' -TaskPath '{TASK_PATH}' "
            f"-Confirm:$false -ErrorAction SilentlyContinue")
    except (OSError, subprocess.TimeoutExpired):
        pass
    for ext in ("txt", "rung"):
        try:
            os.remove(os.path.join(_dir(), f"{rid}.{ext}"))
        except OSError:
            pass


def was_rung(reminder_id: int) -> bool:
    """True if the laptop already rang this reminder (the .rung marker exists)."""
    return os.path.exists(os.path.join(_dir(), f"{int(reminder_id)}.rung"))
