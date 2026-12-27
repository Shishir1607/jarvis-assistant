# tools/my_tabs.py: the browser tabs Jarvis himself opened, and closing exactly those.
#
# The list is now a small file, and tabs are found through Windows' accessibility interface and
# closed with their own X: no keys are pressed, so another tab can never be hit by mistake.
import json
import os
import re
import threading
import time

STORE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "opened_pages.json")
KEEP, MAX_AGE = 40, 2 * 86400
STUCK = []        # the tab that would not close, if any, the last time


def load() -> list:
    try:
        with open(STORE, encoding="utf-8") as f:
            rows = json.load(f)
        return [r for r in rows if r.get("title") and time.time() - r.get("at", 0) < MAX_AGE]
    except (OSError, ValueError, AttributeError):
        return []


def _save(rows: list) -> None:
    try:
        tmp = STORE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rows[-KEEP:], f, ensure_ascii=False)
        os.replace(tmp, STORE)
    except OSError:
        pass


def remember(url: str, title: str) -> None:
    _save(load() + [{"url": url, "title": title, "at": time.time()}])


def real_title(url: str, title: str) -> None:
    """The title Chrome really gave the page, once it is known."""
    rows = load()
    for r in reversed(rows):
        if r.get("url") == url:
            r["title"] = title
            _save(rows)
            return


def shown(name: str) -> str:
    """A tab's or window's name without what the browser adds to it."""
    name = re.sub(r"\s+[-–—]\s+(?:Google Chrome|Microsoft\W* Edge|Brave|Mozilla Firefox)$", "", name or "")
    name = re.sub(r"\s+[-–—]\s+(?:Inactive tab|Memory usage|High memory usage|Audio playing|Muted|Part of group|"
                  r"Pinned|Crashed)\b.*$", "", name, flags=re.I)
    return " ".join(name.split())


def plain(name: str) -> str:
    return shown(name).lower()


def _gone(tab_id, wait: float = 8.0) -> bool:
    """Is that tab really closed? A page can take a moment, or ask "Leave site?" first."""
    until = time.time() + wait
    while True:
        try:
            if all(t[2] != tab_id for t in _open_tabs() if len(t) > 2):
                return True
        except Exception:
            pass
        if time.time() > until:
            return False
        time.sleep(0.25)


def _open_tabs() -> list:
    """[(name, close, id, in front)] for every tab of every browser window; close() is True once
    pressed. The id is Windows' own for that tab: it stays the same when the page's title changes."""
    from tools import windows
    from tools.google_answer import _uia
    auto, U = _uia()
    kind = lambda k: auto.CreatePropertyCondition(U.UIA_ControlTypePropertyId, k)
    out = []

    def closer(tab):
        def close() -> bool:
            for attempt in range(2):
                buttons = tab.FindAll(U.TreeScope_Descendants, kind(U.UIA_ButtonControlTypeId))
                for i in range(buttons.Length):
                    b = buttons.GetElement(i)
                    if re.match(r"close\b", b.CurrentName or "", re.I):
                        from tools import pointer
                        pointer.element(b, "Closing the tab")
                        b.GetCurrentPattern(U.UIA_InvokePatternId).QueryInterface(U.IUIAutomationInvokePattern).Invoke()
                        return True
                if attempt == 0:           # a narrow tab shows its X only when it is the one in front
                    tab.GetCurrentPattern(U.UIA_SelectionItemPatternId).QueryInterface(
                        U.IUIAutomationSelectionItemPattern).Select()
                    time.sleep(0.3)
            return False
        close.tab = tab
        return close

    for w in windows._windows():
        if w["proc"] in windows._BROWSERS and not windows._is_jarvis(w):
            tabs = auto.ElementFromHandle(w["hwnd"]).FindAll(U.TreeScope_Descendants, kind(U.UIA_TabItemControlTypeId))
            for i in range(tabs.Length):
                t = tabs.GetElement(i)
                if t.CurrentClassName and t.CurrentClassName != "Tab":
                    continue               # a tab drawn inside a web page, not one of Chrome's
                try:
                    front = bool(t.GetCurrentPropertyValue(U.UIA_SelectionItemIsSelectedPropertyId))
                except Exception:
                    front = False
                out.append((t.CurrentName, closer(t), list(t.GetRuntimeId()), front))
    return out


def seen() -> list:
    """The ids of every tab open now, taken just before opening a page; None if it can't be told."""
    if os.getenv("JARVIS_OPEN_SITES", "1") == "0":
        return None
    try:
        return [t[2] for t in _open_tabs()]
    except Exception:
        return None


def track(url: str, before: list) -> None:
    """Remember the tab that has just appeared."""
    if before is not None:
        threading.Thread(target=_find_new, args=(url, before), daemon=True).start()


def _point(url: str, tab: tuple) -> None:
    """Jarvis's cursor goes to the tab he has just opened, and to Google's box after a search."""
    from urllib.parse import parse_qs, urlparse
    from tools import pointer
    e = getattr(tab[1], "tab", None)
    if e is None:
        return
    q = parse_qs(urlparse(url).query).get("q", [""])[0] if "google.com/search" in url else ""
    pointer.element(e, "Opened this")
    if q:
        pointer.searched(q)


def _find_new(url: str, before: list, tries: int = 14, wait: float = 0.5) -> None:
    mine = None
    for _ in range(tries):
        time.sleep(wait)
        try:
            tabs = _open_tabs()
        except Exception:
            continue
        if mine is None:
            new = [t for t in tabs if t[2] not in before]
            # Only the one in front: Chrome may bring old tabs back too, or renumber one of sir's
            # that was asleep, and his must never go on this list.
            new = [t for t in new if t[3]]
            if len(new) != 1:
                continue
            mine = new[0][2]
            _point(url, new[0])
        name = next((t[0] for t in tabs if t[2] == mine), None)
        if name is None:
            return                          # closed again already
        rows = load()
        row = next((r for r in reversed(rows) if r.get("id") == mine
                    or (r.get("url") == url and not r.get("id"))), None)
        if row is None:
            row = {"url": url, "at": time.time()}
            rows.append(row)
        row.update(id=mine, title=plain(name))
        _save(rows)
        if plain(name) not in ("new tab", "untitled", "") and "://" not in name and not re.match(r"[\w.-]+\.\w+/\S*$", plain(name)) and "loading" not in name.lower():
            return


def _flat(name: str) -> str:
    """"J R R Tolkien" is "J. R. R. Tolkien - Wikipedia"."""
    return re.sub(r"[^a-z0-9]", "", plain(name))


def _is(row: dict, tab: tuple) -> bool:
    if row.get("id") and len(tab) > 2 and tab[2] == row["id"]:
        return True
    return plain(tab[0]) == plain(row["title"])


def close(most: int = KEEP, named: str = "", since: float = 0) -> list:
    """Close up to `most` of the tabs he opened, newest first. Returns their titles. One tab for
    each page he opened and only on the exact title, so a page sir opened himself stays."""
    done, rows = [], load()
    named = plain(named)
    STUCK.clear()
    for row in reversed(list(rows)):
        if len(done) >= most:
            break
        if row.get("at", 0) < since:
            continue
        try:                               # looked up afresh: closing a tab renumbers the rest
            tabs = _open_tabs()
            tab = next((t for t in tabs if len(t) > 2 and row.get("id") and t[2] == row["id"]), None) \
                or next((t for t in tabs if _is(row, t)), None)
            if named and (tab is None or _flat(named) not in _flat(tab[0])):
                continue
            hit = tab and tab[1]
            if not hit:
                rows.remove(row)           # he has closed it himself
            elif hit():
                if len(tab) > 2 and not _gone(tab[2]):
                    STUCK.append(shown(tab[0]))   # never say "closed" of a tab still there
                    break
                rows.remove(row)
                done.append(shown(tab[0]) if row.get("id") else row["title"])
                time.sleep(0.25)
        except Exception:
            break
    _save(rows)
    if done:
        try:
            from tools.activity import record
            record("close_app_or_window", {"target": "pages I had opened"}, "Closed: " + "; ".join(t[:80] for t in done))
        except Exception:
            pass
    return done
