# jarvis_server.pyw — the Jarvis server with no console window.
#
# Started at Windows sign-in (a shortcut in the Startup folder), so the phone can always reach
# Jarvis and its "Open on laptop" button has something to talk to.
import asyncio
import os
import socket
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

LOG_DIR = os.path.join(ROOT, "data", "logs")
os.makedirs(LOG_DIR, exist_ok=True)
# pythonw has no console; without this, any print() would raise.
sys.stdout = sys.stderr = open(os.path.join(LOG_DIR, "server.log"), "a",
                               encoding="utf-8", buffering=1)

from config import WEB_HOST, WEB_PORT  # noqa: E402


def already_running() -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", WEB_PORT)) == 0


async def serve() -> None:
    """Two listeners on ONE event loop, sharing one app and one conversation:
    plain HTTP on 127.0.0.1 for the laptop's own window, and HTTPS on every
    network the laptop joins, for the phone (interfaces/lan.py). Then discovery
    so the phone can find this laptop, and Bluetooth for when it cannot."""
    import uvicorn
    from interfaces import ble, lan
    from interfaces.web import app, ACCESS_TOKEN

    cert, key = lan.ensure_cert()
    # Idle connections are kept 75 s. uvicorn's default is 5 s, but the phone's HTTP client reuses
    # an idle connection for up to 15 s, so a question asked 5-15 s after the last reply went out on
    # a socket the laptop had already closed: The phone must always be the side that closes first.
    keep = 75
    local = uvicorn.Server(uvicorn.Config(app, host=WEB_HOST, port=WEB_PORT,
                                          log_level="warning", timeout_keep_alive=keep))
    remote = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=lan.LAN_PORT,
                                           ssl_certfile=cert, ssl_keyfile=key,
                                           log_level="warning", lifespan="off",
                                           timeout_keep_alive=keep))
    lan.start_discovery()
    ble.start(ACCESS_TOKEN)
    from interfaces import remote as relay
    relay.start(ACCESS_TOKEN)
    from tools import wled
    wled.watch()                      # the light strip: seen when it is on this network
    # Every reminder still to come is armed the moment the server starts, and anything that
    # came due while the laptop slept is handed over when it wakes (tools/reminders.py).
    from tools.reminders import restore_pending, watch_for_late
    restore_pending()
    watch_for_late()
    from brain.comedy import refill_later
    refill_later()                    # a few jokes kept ready, so one is never waited for
    import threading
    from tools.startapps import start_apps
    threading.Thread(target=start_apps, daemon=True).start()   # 2 s to list; not while he waits
    from tools import laptop, voice_pocket
    laptop.watch()                    # which apps he uses, by name and time only
    voice_pocket.warm()               # Jarvis's own voice; edge-tts until it loads
    print(f"[Jarvis] laptop http://127.0.0.1:{WEB_PORT}  phone https://<this laptop>:"
          f"{lan.LAN_PORT}  certificate {lan.fingerprint()[:16]}…")
    await asyncio.gather(local.serve(), remote.serve())


if __name__ == "__main__" and not already_running():
    from interfaces.loop import run
    run(serve())
