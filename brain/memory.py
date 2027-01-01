import sqlite3
from datetime import datetime
from config import DB_PATH, MAX_HISTORY


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn, conn.cursor()


def init_db():
    """Create tables if they don't exist. Call once at startup."""
    conn, cur = _connect()
    cur.executescript("""
        CREATE TABLE IF NOT EXISTS messages (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            role      TEXT    NOT NULL,
            content   TEXT    NOT NULL,
            timestamp TEXT    NOT NULL,
            session   TEXT    NOT NULL
        );

        CREATE TABLE IF NOT EXISTS reminders (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            text      TEXT    NOT NULL,
            due_at    TEXT    NOT NULL,
            done      INTEGER DEFAULT 0
        );
    """)
    conn.commit()
    conn.close()


def save_message(role: str, content: str, session: str):
    """Save one message to DB, without card numbers or keys."""
    from brain.guard import mask
    content = mask(content)
    conn, cur = _connect()
    cur.execute(
        "INSERT INTO messages (role, content, timestamp, session) VALUES (?, ?, ?, ?)",
        (role, content, datetime.now().isoformat(), session)
    )
    conn.commit()
    conn.close()


def load_history(session: str, limit: int = MAX_HISTORY) -> list[dict]:
    """Each new day starts a clean conversation: only messages whose timestamp
    is on today's local date are returned. Older messages stay in the DB (so
    sir can search them later) but don't bloat every prompt — sending a whole
    day of context to the model was pushing per-minute token limits and made
    late-afternoon replies take 30-60 seconds."""
    today = datetime.now().strftime("%Y-%m-%d")
    conn, cur = _connect()
    cur.execute(
        "SELECT role, content FROM messages "
        "WHERE session = ? AND substr(timestamp,1,10) = ? "
        "ORDER BY id DESC LIMIT ?",
        (session, today, limit),
    )
    rows = cur.fetchall()
    conn.close()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


def adopt_latest_session(into: str) -> None:
    """The web app used a new random session on every server start, so a restart
    showed an empty conversation. It now uses one fixed session; the first time,
    the most recent conversation is carried over into it."""
    conn, cur = _connect()
    if not cur.execute("SELECT 1 FROM messages WHERE session = ? LIMIT 1", (into,)).fetchone():
        last = cur.execute("SELECT session FROM messages WHERE session NOT LIKE ? "
                           "ORDER BY id DESC LIMIT 1", (ARCHIVE_PREFIX + "%",)).fetchone()
        if last:
            cur.execute("UPDATE messages SET session = ? WHERE session = ?", (into, last["session"]))
            conn.commit()
    conn.close()


ARCHIVE_PREFIX = "archived-"


def clear_history(session: str):
    """Empty a session's conversation without deleting a single row.

    The messages table is append-only (CLAUDE.md, BUGFIX_PROCESS.md): rows are
    moved to an archived session, so the chat looks empty and the history stays
    searchable. (It used to DELETE them.)"""
    conn, cur = _connect()
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    cur.execute("UPDATE messages SET session = ? || ? || '-' || session WHERE session = ?",
                (ARCHIVE_PREFIX, stamp, session))
    conn.commit()
    conn.close()