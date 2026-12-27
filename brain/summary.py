# brain/summary.py — earlier in today's conversation, in a few lines.
#
# To stay inside Groq's 8k-tokens-a-minute ceiling, only the most recent part
# of today's chat is sent to the model (brain/llm.py HISTORY_CHARS). Cut off
# bluntly, Jarvis forgot what was settled an hour ago. Borrowed from pocketpaw's
# "smart compaction": the older part is condensed into a short summary that
# rides along instead. It is made in the background after a turn, on Gemini
# Flash-Lite, so it costs the Groq budget nothing and never delays a reply.
import hashlib
from config import OWNER
import os
import threading

_cache = {"key": "", "text": ""}
_busy = threading.Lock()
MIN_OLDER = 6            # summarise once at least this many messages fall outside


def _key(older: list) -> str:
    return hashlib.sha1("\n".join(f"{m['role']}:{m['content']}" for m in older)
                        .encode("utf-8", "ignore")).hexdigest()


def current(older: list) -> str:
    """The summary for exactly these older messages, if it has been made."""
    # The newest summary made today, even if a turn or two older than `older`:
    # slightly stale beats absent, and a fresh one is already being made.
    from datetime import date
    if len(older) < MIN_OLDER or _cache.get("day") != date.today().isoformat():
        return ""
    return _cache["text"]


def refresh(older: list) -> None:
    """Make the summary for `older` in the background (no-op if fresh or busy)."""
    if len(older) < MIN_OLDER or _cache["key"] == _key(older) or _busy.locked():
        return
    if os.getenv("PYTEST_CURRENT_TEST"):
        return                    # tests never reach a real model
    threading.Thread(target=_make, args=(list(older),), daemon=True).start()


def _make(older: list) -> None:
    if not _busy.acquire(blocking=False):
        return
    try:
        from brain.llm import Brain, call_specific
        brain = Brain("gemini", "gemini-flash-lite-latest")
        if not brain.usable:
            return
        talk = "\n".join(f"{'Sir' if m['role'] == 'user' else 'Jarvis'}: {m['content'][:600]}"
                         for m in older)[-9000:]
        text, err = call_specific(brain, [
            {"role": "system", "content": "Summarise this earlier part of a conversation "
             f"between {OWNER} (sir) and his assistant Jarvis in at most 90 words: facts "
             "learnt, decisions made, and anything still pending. Plain sentences, no "
             "preamble."},
            {"role": "user", "content": talk}], max_tokens=300)
        if text and not err:
            from datetime import date
            _cache.update(key=_key(older), text=text.strip(), day=date.today().isoformat())
    finally:
        _busy.release()
