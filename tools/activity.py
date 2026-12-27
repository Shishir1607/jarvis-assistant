# tools/activity.py
# What Jarvis actually did: every tool it ran, with the time and the outcome.
#
# Both "Jarvis" builds in sir's videos had an activity log, so you can
# see what the assistant did instead of trusting what it says it did. Every
# tool call is appended here by execute_tool; "what did you do today?" reads it
# back. Long text (file contents, email bodies) is never stored, only its length.
import json
import os
from datetime import date, datetime, timedelta

LOG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "data", "logs", "activity.jsonl")
_LONG = {"content", "body", "new", "old", "job_description"}
_SKIP = {"activity_log"}          # reading the log is not news


def _short_args(args: dict) -> str:
    bits = []
    for k, v in (args or {}).items():
        v = str(v)
        if k in _LONG:
            bits.append(f"{k}=<{len(v)} chars>")
        else:
            bits.append(f"{k}={v[:60]}" + ("..." if len(v) > 60 else ""))
    return ", ".join(bits)


def record(name: str, args: dict, result: str) -> None:
    if name in _SKIP or ("PYTEST_CURRENT_TEST" in os.environ and LOG.endswith(
            os.path.join("data", "logs", "activity.jsonl"))):
        return                      # tests never write into the real log
    first = " ".join(str(result or "").split())[:160]
    row = {"at": datetime.now().isoformat(timespec="seconds"), "tool": name,
           "args": _short_args(args), "result": first}
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass                        # a log failure must never break the tool


def read_log(day: str = "today") -> str:
    """Tools run on a day ('today', 'yesterday' or YYYY-MM-DD), oldest first."""
    day = (day or "today").strip().lower()
    if day == "today":
        want = date.today()
    elif day == "yesterday":
        want = date.today() - timedelta(days=1)
    else:
        try:
            want = date.fromisoformat(day)
        except ValueError:
            return f"I could not read '{day}' as a day; say today, yesterday or a date."
    rows = []
    try:
        with open(LOG, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("at", "")[:10] == want.isoformat():
                    rows.append(r)
    except OSError:
        pass
    label = "today" if want == date.today() else want.strftime("%d %b %Y")
    if not rows:
        return f"No actions logged for {label}."
    out = [f"{len(rows)} action(s) logged for {label} (newest last; only the last 25 shown):"]
    for r in rows[-25:]:
        out.append(f"- {r['at'][11:16]} {r['tool']}({r['args']}) -> {r['result']}")
    return "\n".join(out)
