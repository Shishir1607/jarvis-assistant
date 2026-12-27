# brain/cards.py
# Two channels: a spoken line, and a card on screen. Never the same text.
#
# The reference build is strict about this and it is the single thing that makes
# it feel like an assistant rather than a chat box: "Every tool returns TWO
# things — a short spoken line (one or two sentences, said out loud) and a
# structured card (the detail, on screen). Never the same text in both."
#
# The reason is practical. A ledger table read aloud is unbearable, and a
# one-line summary on screen throws away everything the tool actually found.
# Markdown in a chat bubble is the worst of both: too long to hear, too
# unstructured to scan.
#
# HOW IT WORKS
# A tool still returns its text to the model — that is what the model reasons
# over and must not change. Alongside it, the tool emits a card here. The agent
# loop drains them after each tool call and forwards them to the interface,
# which renders them directly WITHOUT passing them through the model: a table of
# real figures should never be re-typed by a language model on its way to the
# screen, because that is exactly where numbers get quietly altered.
#
# The model is told a card is already on screen and to keep its reply short, so
# the two channels stay complementary instead of duplicating each other.
import threading

# Per-thread, because the web backend serves turns on worker threads and two
# turns must never pick up each other's cards.
_local = threading.local()

SPOKEN_HINT = (
    "\n\n[A card showing this in full is ALREADY ON SCREEN for sir. Your reply "
    "must be one or two spoken sentences giving only the headline — the number "
    "that matters, or what changed. Do NOT repeat the table, the list or the "
    "figures; he can see them.]"
)


def _pending() -> list:
    if not hasattr(_local, "cards"):
        _local.cards = []
    return _local.cards


def emit(kind: str, title: str, *, subtitle: str = "", stats: list = None,
         columns: list = None, rows: list = None, lines: list = None,
         chips: list = None, tone: str = "") -> None:
    """
    Queue a card for the screen.

    kind     machine name, for styling ("search", "claims"...)
    stats    [{"label": "Revenue", "value": "₹0.00"}] — the headline numbers
    columns  table header, with `rows` as a list of lists
    lines    plain lines, for things that are not tabular
    chips    source references — the files or records this came from
    tone     "" | "warn" | "good", for a card that needs to stand out
    """
    _pending().append({
        "kind": kind, "title": title, "subtitle": subtitle,
        "stats": stats or [], "columns": columns or [], "rows": rows or [],
        "lines": lines or [], "chips": chips or [], "tone": tone,
    })


def drain() -> list:
    """Take the cards queued since the last call. Always leaves the queue empty."""
    out = _pending()[:]
    _pending().clear()
    return out


def clear() -> None:
    _pending().clear()
