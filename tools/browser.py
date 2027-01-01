# tools/browser.py — "scroll down", "next tab", "go back", "refresh": the browser page he is looking at, by voice.
#
# Adapted from Open Ultron's instant commands (Apache 2.0, github.com/codeWithNitish01/OpenUltron). Only these few
# fixed keys are pressed, only in a browser window that is really in front, and never anything he dictates:
# Pilot still stays out of browsers. A tab is checked by the title that appears.
import ctypes
import re
import time

_LEAD = r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:please )?(?:(?:can|could|will) you )?(?:please )?"
_END = r"(?: (?:in|on|of) (?:the |my |this )?(?:chrome|browser|page|website|web page|laptop|screen))?(?: please| now| for me| jarvis| sir)*\W*$"
_MORE = r"(?P<much>(?: a (?:bit|little)(?: more)?| more| again| further| a lot)*)"
_RX = [
    ("bottom", re.compile(_LEAD + r"(?:scroll|go|jump) (?:all the way )?(?:down )?to (?:the )?(?:very )?(?:bottom|end)(?: of (?:the |this )?(?:page|website))?" + _END, re.I)),
    ("top", re.compile(_LEAD + r"(?:scroll|go|jump) (?:all the way )?(?:back )?(?:up )?to (?:the )?(?:very )?top(?: of (?:the |this )?(?:page|website))?" + _END, re.I)),
    ("down", re.compile(_LEAD + r"(?:keep )?scroll(?:ing)?(?: (?:the |this )?page)?(?: down)?" + _MORE + _END, re.I)),
    ("up", re.compile(_LEAD + r"(?:keep )?scroll(?:ing)?(?: (?:the |this )?page)? (?:back )?up" + _MORE + _END, re.I)),
    ("next", re.compile(_LEAD + r"(?:(?:go|switch|move|change) to |show(?: me)? )?(?:the )?next tab" + _END, re.I)),
    ("previous", re.compile(_LEAD + r"(?:(?:go|switch|move|change)(?: back)? to |show(?: me)? )?(?:the )?(?:previous|last|other) tab" + _END, re.I)),
    ("back", re.compile(_LEAD + r"(?:go back(?: (?:a|one|to the (?:previous|last)) page)?|(?:go to )?(?:the )?previous page)" + _END, re.I)),
    ("forward", re.compile(_LEAD + r"go forward(?: (?:a|one) page)?" + _END, re.I)),
    ("refresh", re.compile(_LEAD + r"(?:refresh|reload)(?: (?:the |this |that )?(?:page|tab|website|site))?" + _END, re.I)),
    ("reopen", re.compile(_LEAD + r"(?:re-?open|bring back|open again) (?:the |that |my )?(?:last |closed |last closed )?tab(?: (?:i|you) (?:just )?closed)?" + _END, re.I)),
]
_KEYS = {"bottom": (0x23,), "top": (0x24,), "next": (0x11, 0x09), "previous": (0x11, 0x10, 0x09), "back": (0x12, 0x25), "forward": (0x12, 0x27),
         "refresh": (0x74,), "reopen": (0x11, 0x10, 0x54)}
_user32 = ctypes.windll.user32


def wanted(text: str):
    text = (text or "").strip()
    if len(text) > 80:
        return None
    for what, rx in _RX:
        m = rx.match(text)
        if m:
            return what, bool(re.search(r"\blittle|\bbit", m.groupdict().get("much") or ""))
    return None


def _page():
    """The browser window he sees: the one in front, else the topmost that is not minimised."""
    from tools import windows
    seen = [w for w in windows._windows() if w["proc"] in windows._BROWSERS and not windows._is_jarvis(w) and not _user32.IsIconic(w["hwnd"])]
    return seen[0] if seen else None


def _press(keys) -> None:
    for k in keys:
        _user32.keybd_event(k, 0, 0, 0)
    for k in reversed(keys):
        _user32.keybd_event(k, 0, 2, 0)


def _wheel(hwnd: int, clicks: int) -> None:
    """Turn the wheel over the page itself: it scrolls whatever has the keyboard, and his mouse is not moved."""
    from ctypes import wintypes as w
    r = w.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(r))
    where = ((r.top + r.bottom) // 2 & 0xFFFF) << 16 | ((r.left + r.right) // 2 & 0xFFFF)
    for _ in range(abs(clicks)):
        _user32.PostMessageW(w.HWND(hwnd), 0x020A, w.WPARAM(((120 if clicks > 0 else -120) & 0xFFFF) << 16), w.LPARAM(where))
        time.sleep(0.03)


def _title(hwnd: int) -> str:
    from tools import windows
    from tools.my_tabs import shown
    return shown(windows._title(hwnd))


def reply(want) -> str:
    what, little = want
    page = _page()
    if not page:
        return "I don't see a web page open on the laptop, sir."
    hwnd = page["hwnd"]
    if what in ("down", "up"):
        _wheel(hwnd, (2 if little else 6) * (-1 if what == "down" else 1))
        return f"Scrolled {what}, sir."
    from tools import pilot
    was = _title(hwnd)
    if not pilot._focus(hwnd):
        return "The browser wouldn't come to the front, sir, so I pressed nothing."
    _press(_KEYS[what])
    if what in ("bottom", "top"):
        return f"That's the {what} of the page, sir."
    if what == "refresh":
        return "Refreshed, sir."
    for _ in range(12):
        time.sleep(0.2)
        now = _title(hwnd)
        if now and now != was:
            short = re.split(r"\s+[|–—]\s+| - (?=[^-]+$)", now)[0][:70]
            return f"{'Back on' if what == 'reopen' else 'This is'} {short}, sir."
    return {"next": "There is no other tab to go to, sir.", "previous": "There is no other tab to go to, sir.", "back": "There is no page to go back to, sir.",
            "forward": "There is no page to go forward to, sir.", "reopen": "There is no closed tab to bring back, sir."}[what]
