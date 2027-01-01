# interfaces/sync.py — one memory for the phone and the laptop.
#
# When the laptop is away the phone answers by itself (phone/lib/solo.dart) and
# keeps what was said. On the next connection it hands that over here: the turns
# join the one conversation, its reminders are set and its facts remembered.
# Each item carries an id, so a hand-over whose answer was lost is not doubled.
# Append-only, like all of memory.db.
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

_lock = threading.Lock()


def _path() -> str:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "data", "synced.json")


def take(items: list, session: str, path: str | None = None) -> list[str]:
    """Record the phone's [items]; returns the ids that are now safely here."""
    from brain.memory import save_message
    from brain.profile import remember
    from tools.reminders import set_at

    path = path or _path()
    with _lock:
        try:
            with open(path, encoding="utf-8") as f:
                done = json.load(f)
        except (OSError, ValueError):
            done = []
        seen, taken = set(done), []
        for item in items[:500]:
            try:
                ident, kind = str(item["id"]), item["kind"]
                if ident not in seen:
                    if kind == "turn" and item["role"] in ("user", "assistant"):
                        save_message(item["role"], str(item["text"])[:32000], session)
                    elif kind == "fact":
                        remember(str(item["key"]), str(item["value"]), source="sir, on his phone")
                    elif kind == "reminder":
                        due = datetime.fromisoformat(str(item["at"]))
                        if due > datetime.now():       # one that already rang on the phone is over
                            set_at(str(item["text"]), due)
                    done.append(ident)
                    seen.add(ident)
                taken.append(ident)
            except (KeyError, TypeError, ValueError):
                continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(done[-5000:], f)
    return taken


# ── what the phone needs for a brief of its own (phone/lib/brief.dart) ────────
AHEAD = 7                   # days of calendar left with the phone
WAIT = 3                    # seconds: the phone is waiting


def _plans() -> dict:
    """Titles and times only. The calendar's private link never leaves the laptop."""
    from tools import calendar_google as cal
    if not cal._link():
        return {"plans": {}}
    start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=AHEAD)
    got = cal._events(start, end)
    if isinstance(got, str):
        return {}
    return {"plans": {"until": end.isoformat(), "events": [
        {"at": at.isoformat(), "whole": whole, "title": title[:80]} for at, whole, title in got[:40]]}}


def _home() -> dict:
    from tools import weather
    p = weather._place(weather.home()) if weather.home() else None
    return {"place": {"name": p["name"], "lat": p["latitude"], "lon": p["longitude"]}} if p else {}


def for_brief() -> dict:
    """{"plans": ..., "place": ...}; a part that did not answer in time is left out, and the phone keeps its old one."""
    pool, out = ThreadPoolExecutor(max_workers=2), {}
    until = time.monotonic() + WAIT
    for job in [pool.submit(_plans), pool.submit(_home)]:
        try:
            out.update(job.result(timeout=max(0.05, until - time.monotonic())))
        except Exception as e:
            print(f"[Jarvis] for the phone's brief: {type(e).__name__}")
    pool.shutdown(wait=False)
    return out
