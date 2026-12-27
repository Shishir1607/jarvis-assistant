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
from datetime import datetime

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
