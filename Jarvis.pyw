# Jarvis.pyw — what the desktop shortcut runs: make sure the server is up,
# then show the Jarvis window (or bring it forward if it is already open).
import os
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

from config import WEB_PORT  # noqa: E402


def up() -> bool:
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{WEB_PORT}/", timeout=1)
        return True
    except Exception:
        return False


if not up():
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    subprocess.Popen([pythonw, os.path.join(ROOT, "jarvis_server.pyw")],
                     cwd=ROOT, close_fds=True, creationflags=subprocess.DETACHED_PROCESS)
    for _ in range(60):
        time.sleep(0.5)
        if up():
            break

from interfaces.desktop import bring_up  # noqa: E402
bring_up()
