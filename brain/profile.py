# brain/profile.py
# Everything Jarvis knows about sir: one source of truth, every fact traceable.
#
# 1. Every fact records where it came from, and /profile shows it.
# 2. Identity lives here and nowhere else; the system prompt holds no facts about him.
# 3. When the store is full the oldest-UPDATED facts go first, but never who he is.
import re
import sqlite3
from datetime import datetime

from config import DB_PATH, PROFILE_MAX_FACTS, PROFILE_MAX_CHARS

_SCHEMA = """
CREATE TABLE IF NOT EXISTS profile (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    source     TEXT NOT NULL DEFAULT 'unknown',
    pinned     INTEGER NOT NULL DEFAULT 0,
    category   TEXT NOT NULL DEFAULT 'fact'
);
"""
# category orders the prompt: who he is, how he wants to be worked with, then
# everything else learned along the way.
CATEGORIES = ("identity", "preference", "goal", "fact")


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute(_SCHEMA)
    # Migrate a store created before source/pinned/category existed.
    cols = {r[1] for r in cur.execute("PRAGMA table_info(profile)")}
    for col, ddl in (("source", "TEXT NOT NULL DEFAULT 'unknown'"),
                     ("pinned", "INTEGER NOT NULL DEFAULT 0"),
                     ("category", "TEXT NOT NULL DEFAULT 'fact'")):
        if col not in cols:
            cur.execute(f"ALTER TABLE profile ADD COLUMN {col} {ddl}")
    conn.commit()
    return conn, cur


def _slug(key: str) -> str:
    """Normalise a key so 'CGPA', 'cgpa ' and 'C.G.P.A' address the same fact."""
    cleaned = "".join(c if c.isalnum() else "_" for c in (key or "").lower())
    return "_".join(p for p in cleaned.split("_") if p)[:48]


_SECRET_KEY = re.compile(r"pass ?w(?:or)?d|passcode|passphrase|\botp\b|\bcvv\b|\bcvc\b|\bpin\b(?! ?code)|"
                         r"(?:card|account|aadhaa?r) (?:number|no)\b|(?:api|secret|private|access) (?:key|token)", re.I)
_SECRET_SAID = re.compile(r"\b(?:pass ?w(?:or)?d|passcode|otp|cvv|pin)\b(?! ?code)\s*(?:is|:|=)\s*\S*\d", re.I)


def secret(key: str, value: str) -> bool:
    """Whether this fact is a password, a PIN, a card number or a key. Facts go into every prompt,
    so those are never kept. A postal PIN code and "password manager: Bitwarden" are fine."""
    from tools.filesystem import redact_secrets
    key, value = (key or "").replace("_", " "), value or ""
    if re.search(r"manager|app\b|hint", key, re.I) and not re.search(r"\d", value):
        return False
    for m in re.finditer(r"\b\d(?:[ -]?\d){12,18}\b", value):
        d = [int(c) for c in m[0] if c.isdigit()][::-1]
        if (sum(d[::2]) + sum(sum(divmod(2 * x, 10)) for x in d[1::2])) % 10 == 0:
            return True                              # a real card number adds up (Luhn)
    return bool(_SECRET_KEY.search(key) or _SECRET_SAID.search(value) or redact_secrets(value) != value)


def remember(key: str, value: str, source: str = "sir, in conversation",
             category: str = "fact", pinned: bool = False) -> str:
    """Write or overwrite one fact. Returns a line suitable for the model."""
    key, value = _slug(key), (value or "").strip()
    if not key or not value:
        return "That fact was incomplete, so nothing was recorded."
    if secret(key, value):
        return "NOT KEPT: that is a password, code or card number, and I never store those. Tell sir so."
    category = category if category in CATEGORIES else "fact"

    conn, cur = _connect()
    row = cur.execute("SELECT value, pinned, category FROM profile WHERE key = ?",
                      (key,)).fetchone()
    previous = row["value"] if row else None
    # An update in conversation must not silently unpin a core fact.
    pinned = bool(pinned or (row and row["pinned"]))
    if row and category == "fact":
        category = row["category"]

    if previous == value:
        conn.close()
        return f"Already recorded: {key} = {value}."

    cur.execute(
        "INSERT INTO profile (key, value, updated_at, source, pinned, category) "
        "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET "
        "value=excluded.value, updated_at=excluded.updated_at, source=excluded.source, "
        "pinned=excluded.pinned, category=excluded.category",
        (key, value, datetime.now().isoformat(), source, int(pinned), category),
    )
    # Bound the prompt budget — but never by evicting a pinned fact.
    cur.execute(
        "DELETE FROM profile WHERE pinned = 0 AND key NOT IN "
        "(SELECT key FROM profile WHERE pinned = 0 ORDER BY updated_at DESC LIMIT ?)",
        (PROFILE_MAX_FACTS,),
    )
    conn.commit()
    conn.close()
    if previous:
        return f"Updated: {key} was '{previous}', now '{value}'."
    return f"Noted: {key} = {value}."


def forget(key: str) -> str:
    conn, cur = _connect()
    cur.execute("DELETE FROM profile WHERE key = ?", (_slug(key),))
    deleted = cur.rowcount
    conn.commit()
    conn.close()
    return f"Forgotten: {key}." if deleted else f"Nothing was recorded under '{key}'."


def all_facts() -> list:
    conn, cur = _connect()
    rows = [dict(r) for r in cur.execute(
        "SELECT key, value, updated_at, source, pinned, category FROM profile "
        "ORDER BY CASE category WHEN 'identity' THEN 0 WHEN 'preference' THEN 1 "
        "WHEN 'goal' THEN 2 ELSE 3 END, updated_at DESC")]
    conn.close()
    return rows


_HEADINGS = {"identity": "Who he is", "preference": "How he wants to be worked with",
             "goal": "What he is working towards", "fact": "Learned along the way"}


def render() -> str:
    """The profile as it enters the system prompt, grouped and budgeted."""
    rows = all_facts()
    if not rows:
        return ""
    out, budget, current = [], PROFILE_MAX_CHARS, None
    for r in rows:
        line = f"- {r['key'].replace('_', ' ')}: {r['value']}"
        # Flag anything not from sir directly, so it is treated as softer.
        if not r["source"].startswith("sir"):
            line += f"  [{r['source']}]"
        if r["category"] != current:
            heading = f"{_HEADINGS.get(r['category'], 'Other')}:"
            if budget - len(heading) < 0:
                break
            out.append(heading)
            budget -= len(heading)
            current = r["category"]
        if budget - len(line) < 0 and not r["pinned"]:
            continue
        budget -= len(line)
        out.append(line)
    return "\n".join(out)


def summary() -> str:
    """Human-readable dump for `/profile`, with where each fact came from."""
    rows = all_facts()
    if not rows:
        return "I know nothing about you yet, sir."
    out, current = [f"What I know about you, sir ({len(rows)} facts):"], None
    for r in rows:
        if r["category"] != current:
            out.append(f"\n  {_HEADINGS.get(r['category'], 'Other')}")
            current = r["category"]
        pin = " [pinned]" if r["pinned"] else ""
        out.append(f"    {r['key'].replace('_', ' ')}: {r['value']}"
                   f"   — {r['source']}, {r['updated_at'][:10]}{pin}")
    out.append("\n  Anything wrong? Tell me, or /forget <key>.")
    return "\n".join(out)
