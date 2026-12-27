#
# "The information Jarvis is giving and the summary do not match at all." Google's summary comes
# from Google's AI; Jarvis read other pages, found through another search engine, and never saw it.
# Now he reads it from the Chrome window he opened, through Windows' own accessibility interface
# (the one screen readers use): no model, no quota, nothing is sent.
import re
import threading
import time

WAIT = 7.0                 # the summary is written over a few seconds; never wait longer
MAX_CHARS = 1500

_START = re.compile(r"(?:^|\n)\s*AI Overview\s*\n", re.I)
_END = re.compile(r"\n\s*(?:AI responses may include mistakes|AI can make mistakes|Show more|Show less|Dive deeper|About this result"
                  r"|People also ask|People also search|Search Results|Web results|Top stories|Videos|Discussions and forums"
                  r"|Learn more|Was this helpful|Feedback|Sponsored)\b", re.I)
_BUSY = re.compile(r"^\W*(?:Searching|Generating|Thinking|Loading)\b[\s.…]*$", re.I)
_NONE = re.compile(r"An AI Overview is not available|Can't generate an AI overview", re.I)


def extract(page: str) -> str:
    """The summary's words out of the page's text, or ''."""
    text = (page or "").replace("\r", "\n").replace("\ufffc", "\n").replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    if _NONE.search(text):
        return ""
    m = _START.search(text)
    if not m:
        return ""
    body = re.sub(r"\[Highlight (?:start|end)\]", " ", text[m.end():])
    body = re.sub(r"\n\s*(?=[.,;:])", "", body)          # a full stop left alone on its line
    end = _END.search("\n" + body)
    body = body[:max(0, end.start() - 1)] if end else body[:MAX_CHARS * 2]
    lines = [l.strip() for l in body.split("\n")]
    lines = [l for l in lines if len(l) > 2 and l.lower() != "play audio" and not _BUSY.match(l) and not re.fullmatch(r"\+\d+|https?://\S+", l)]
    out = "\n".join(lines).strip()
    return out[:MAX_CHARS] if len(out) >= 40 else ""


def _uia():
    import comtypes
    import comtypes.client
    comtypes.CoInitialize()
    comtypes.client.GetModule("UIAutomationCore.dll")
    from comtypes.gen import UIAutomationClient as U
    return comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation), U


def page_text(hwnd: int) -> str:
    """All the text of the page in front in this browser window."""
    auto, U = _uia()
    root = auto.ElementFromHandle(hwnd)
    is_doc = auto.CreatePropertyCondition(U.UIA_ControlTypePropertyId, U.UIA_DocumentControlTypeId)
    docs = root.FindAll(U.TreeScope_Descendants, is_doc)
    best = ""
    for i in range(docs.Length):
        try:
            pat = docs.GetElement(i).GetCurrentPattern(U.UIA_TextPatternId)
            text = pat.QueryInterface(U.IUIAutomationTextPattern).DocumentRange.GetText(60000)
        except Exception:
            continue
        if len(text) > len(best):
            best = text
    return best


def _windows_showing(query: str) -> list:
    from tools import windows
    want = re.sub(r"\W+", " ", query).strip().lower()
    return [w["hwnd"] for w in windows._windows() if w["proc"] in windows._BROWSERS
            and "google search" in w["title"].lower()
            and re.sub(r"\W+", " ", w["title"]).strip().lower().startswith(want[:40])]


def read(query: str, wait: float = WAIT) -> str:
    """The summary for this search, once it has stopped growing; '' if there is none."""
    end, last, seen = time.monotonic() + wait, "", None
    while time.monotonic() < end:
        time.sleep(0.5)
        try:
            for hwnd in _windows_showing(query)[:1]:
                seen = seen or time.monotonic()
                now = extract(page_text(hwnd))
                if now and now == last:
                    return now
                last = now
        except Exception:
            return last
        if not last and seen and time.monotonic() - seen > 3.5:
            return ""                       # the page is up and has no summary
    return last


class Reader:
    """Reads in the background while Jarvis reads the other pages."""
    def __init__(self, query: str):
        self.text, self._start = "", time.monotonic()
        self._t = threading.Thread(target=self._run, args=(query,), daemon=True)
        self._t.start()

    def _run(self, query):
        self.text = read(query)

    def result(self) -> str:
        self._t.join(max(0.0, WAIT + 0.5 - (time.monotonic() - self._start)))
        return self.text
