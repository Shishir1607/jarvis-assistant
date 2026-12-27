# tools/screen.py — "I'm stuck in Cloudflare, can you help?"
#
# A tool call grabs the laptop's current screen, hands it to tools/vision.py,
# and returns Jarvis a description that explains exactly what is on sir's
# screen. The screenshot is a one-off: it is never saved, nothing is streamed,
# and only the resulting text goes into the conversation.
from io import BytesIO

from tools.vision import see


def private_on_screen() -> bool:
    """Whether sir's password list is open in a window that is not minimised. A picture of the
    screen goes to an online model, so then none is taken. A web page about passwords is fine."""
    import re
    from config import PRIVATE_NAMES
    from tools import windows as w
    try:
        return any(re.search(PRIVATE_NAMES, x["title"], re.I) and not w._user32.IsIconic(x["hwnd"])
                   and (x["proc"] not in w._BROWSERS or re.search(r"\.(?:xls|csv|ods|doc|txt|pdf)|excel|sheets", x["title"], re.I))
                   for x in w._windows())
    except Exception:
        return True         # cannot tell: take no picture


def _grab_screen() -> bytes | None:
    """A PNG of the current screen (all monitors). Returns None if unavailable."""
    if private_on_screen():
        return None
    try:
        from PIL import ImageGrab
    except ImportError:
        return None
    try:
        img = ImageGrab.grab(all_screens=True)
    except OSError:
        return None     # no desktop session (e.g. server mode)
    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def analyse_screen(question: str = "") -> str:
    """Look at sir's screen and answer his question about it."""
    if private_on_screen():
        return ("NOT LOOKED: your password list is open on the screen, sir, so I took no picture. "
                "Close or minimise it and ask again.")
    png = _grab_screen()
    if not png:
        return ("I can't see your screen from here, sir. Open the Jarvis window on the laptop "
                "and ask again.")
    prompt = (f"Sir is at his laptop and says: \"{question}\". The image is his current screen. "
              "Say which app or page he is on, point out any error or warning you can see, and "
              "give the next step he should take in one short paragraph. Do not describe pixels "
              "or layout — only what matters for solving his problem.") if question else ""
    return see(png, "image/png", prompt)


def read_screen(prompt: str) -> str:
    """The exact prompt with his screen, for code that needs one fact back, not a chat reply."""
    png = _grab_screen()
    if not png:
        return ""
    from tools.vision import see
    return see(png, "image/png", prompt)
