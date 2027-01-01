# tools/windows.py — close what sir names: a folder window, an app, or a site's tab.
#
# Jarvis could open things but not close them, and when asked to close the
# Jarvis folder it said "Jarvis folder closed, sir." having done nothing at all
#. This closes for real, and says exactly what it closed or that nothing
# matched.
#
# Windows are asked to close (WM_CLOSE), as clicking X does, so an app with
# unsaved work still asks to save. Jarvis's own window and server are never
# touched. A site ("Google", "YouTube") is a browser TAB, so only that tab is
# closed (Ctrl+W), and only after checking that tab's window really is in front;
# otherwise nothing is pressed, because Ctrl+W in the wrong window would close
# the wrong thing.
import ctypes
import os
import re
import time
from ctypes import wintypes

import psutil

_user32 = ctypes.windll.user32
WM_CLOSE = 0x0010
_BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe"}
# Process names for apps sir may name; anything else is matched by its process
# name or its window title.
_APPS = {
    "chrome": {"chrome.exe"}, "google chrome": {"chrome.exe"}, "browser": {"chrome.exe"},
    "edge": {"msedge.exe"}, "firefox": {"firefox.exe"},
    "notepad": {"notepad.exe"}, "calculator": {"calculatorapp.exe", "calc.exe"},
    "vs code": {"code.exe"}, "vscode": {"code.exe"}, "code": {"code.exe"},
    "word": {"winword.exe"}, "excel": {"excel.exe"}, "powerpoint": {"powerpnt.exe"},
    "spotify": {"spotify.exe"}, "whatsapp": {"whatsapp.exe", "whatsapp.root.exe"},
    "arduino": {"arduino ide.exe", "arduino.exe"}, "paint": {"mspaint.exe"},
    "file explorer": {"explorer.exe"}, "explorer": {"explorer.exe"},
    "settings": {"systemsettings.exe"}, "photos": {"photos.exe"},
    "teams": {"ms-teams.exe", "teams.exe"}, "zoom": {"zoom.exe"},
}
_SITES = {"google", "youtube", "youtube music", "gmail", "google news", "google drive", "drive", "maps",
          "chatgpt", "claude", "instagram", "linkedin", "github", "whatsapp web", "amazon",
          "flipkart", "wikipedia", "netflix", "google docs", "google sheets", "google meet"}
_OWN_PIDS = {os.getpid()}


def _windows():
    """Visible top-level windows: (hwnd, title, class name, process name)."""
    out = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        if not _user32.IsWindowVisible(hwnd):
            return True
        n = _user32.GetWindowTextLengthW(hwnd)
        if n == 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        _user32.GetWindowTextW(hwnd, buf, n + 1)
        cls = ctypes.create_unicode_buffer(256)
        _user32.GetClassNameW(hwnd, cls, 256)
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        try:
            proc = psutil.Process(pid.value)
            name, cmd = proc.name().lower(), " ".join(proc.cmdline()).lower()
        except Exception:
            name, cmd = "", ""
        if name == "applicationframehost.exe":
            ghost = ctypes.c_int()
            ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(ghost), 4)
            inside = _user32.FindWindowExW(wintypes.HWND(hwnd), None, "Windows.UI.Core.CoreWindow", None)
            if ghost.value or not (inside or _user32.IsIconic(wintypes.HWND(hwnd))):
                return True
        out.append({"hwnd": hwnd, "title": buf.value, "cls": cls.value, "proc": name,
                    "pid": pid.value, "cmd": cmd})
        return True

    _user32.EnumWindows(proto(each), 0)
    return out


def _is_jarvis(w) -> bool:
    """Jarvis's own app window (an Edge --app window on the local server) or
    anything running Jarvis's code."""
    return (w["pid"] in _OWN_PIDS or "jarvis_server" in w["cmd"] or "jarvis.pyw" in w["cmd"]
            or ("--app=http://127.0.0.1" in w["cmd"]) or "desktop-profile" in w["cmd"])


def _words(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def _has(hay: str, needle: str) -> bool:
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", hay.lower()))


def _close(ws) -> list:
    done = []
    from tools import pointer
    for w in ws:
        pointer.closing(w["hwnd"], re.split(r" [-–—|] ", w["title"])[-1])
        if _user32.PostMessageW(w["hwnd"], WM_CLOSE, 0, 0):
            done.append(w["title"])
    return done


def plain_same(tab: str, title: str) -> bool:
    """A tab's name and the window title that shows it ("X - Google Chrome")."""
    from tools.my_tabs import plain
    return bool(plain(tab)) and _words(title).startswith(_words(plain(tab))[:40])


def _close_tab(w) -> bool:
    """Ctrl+W in [w], but only once it is verifiably the foreground window."""
    hwnd = w["hwnd"]
    if _user32.IsIconic(hwnd):
        _user32.ShowWindow(hwnd, 9)                      # SW_RESTORE
    # A background process may not simply take the foreground. Sharing the
    # current foreground thread's input for a moment allows it, without pressing
    # any key in whatever sir is using.
    kernel32 = ctypes.windll.kernel32
    fg = _user32.GetForegroundWindow()
    fg_tid = _user32.GetWindowThreadProcessId(fg, None) if fg else 0
    me = kernel32.GetCurrentThreadId()
    attached = bool(fg_tid and fg_tid != me and _user32.AttachThreadInput(me, fg_tid, True))
    try:
        _user32.BringWindowToTop(hwnd)
        _user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            _user32.AttachThreadInput(me, fg_tid, False)
    for _ in range(10):
        if _user32.GetForegroundWindow() == hwnd:
            break
        time.sleep(0.05)
    if _user32.GetForegroundWindow() != hwnd:
        return False
    try:                                                 # his cursor on the tab that is about to go
        from tools import my_tabs, pointer
        front = next((t[1].tab for t in my_tabs._open_tabs() if t[3] and plain_same(t[0], w["title"])), None)
        if front is not None:
            pointer.element(front, "Closing the tab")
    except Exception:
        pass
    if _user32.GetForegroundWindow() != hwnd:            # he moved on meanwhile
        return False
    _user32.keybd_event(0x11, 0, 0, 0)                   # Ctrl down
    _user32.keybd_event(0x57, 0, 0, 0)                   # W
    _user32.keybd_event(0x57, 0, 2, 0)
    _user32.keybd_event(0x11, 0, 2, 0)                   # Ctrl up
    return True


def _close_folder(name: str) -> str:
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    try:
        shell = win32com.client.Dispatch("Shell.Application")
        tabs = []                                   # (window handle, folder name, shell item)
        for w in shell.Windows():
            try:
                if "explorer" in (w.FullName or "").lower():
                    tabs.append((int(w.HWND), w.LocationName or "", w))
            except Exception:
                continue
        hits = [t for t in tabs if _has(t[1], name)]
        if not hits:
            return f"NOT FOUND: no open folder called '{name}'. Nothing was closed."
        # So: a window that holds only this folder is closed; a tab beside others is closed with
        # Ctrl+W only if it is the tab in front; otherwise nothing is touched.
        closed, skipped = 0, 0
        for hwnd in {h for h, _, _ in hits}:
            in_window = [t for t in tabs if t[0] == hwnd]
            mine = [t for t in in_window if _has(t[1], name)]
            if len(mine) == len(in_window):
                mine[0][2].Quit()
                closed += len(mine)
                continue
            title = _title(hwnd)
            front = re.sub(r"\s+-\s+file explorer$", "", title.lower()).strip()
            if _has(front, name) and _close_tab({"hwnd": hwnd}):
                closed += 1
            else:
                skipped += 1
        if closed and not skipped:
            return f"Closed the {name} folder."
        if closed:
            return (f"Closed the {name} folder where it was the tab in front; another '{name}' "
                    f"tab sits behind other tabs and was left open.")
        return (f"NOT CLOSED: the {name} folder is a tab behind other folder tabs in one "
                f"window, and closing that window would close those too. Sir can switch to "
                f"it and ask again, or close it with Ctrl+W.")
    finally:
        pythoncom.CoUninitialize()


def _title(hwnd) -> str:
    n = _user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    _user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _tab_names(hwnd) -> list:
    """Every tab in one browser window, read through UI Automation (read-only).
    A window's title shows only the tab in front; this sees all of them."""
    import comtypes
    import comtypes.client
    comtypes.CoInitialize()
    try:
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        uia = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
        cond = uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId,
                                           U.UIA_TabItemControlTypeId)
        items = uia.ElementFromHandle(hwnd).FindAll(U.TreeScope_Descendants, cond)
        names = [items.GetElement(i).CurrentName or "" for i in range(items.Length)]
    finally:
        comtypes.CoUninitialize()
    # "YouTube - Memory usage - 376 MB" is Chrome's hover card, not the title.
    return [re.sub(r"\s+-\s+memory usage\s+-\s+[\d.,]+\s*[kmg]b$", "", n, flags=re.I).strip()
            for n in names]


def _folders() -> list:
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    try:
        out = []
        for w in win32com.client.Dispatch("Shell.Application").Windows():
            try:
                if "explorer" in (w.FullName or "").lower():
                    out.append(w.LocationName or "")
            except Exception:
                continue
        return out
    finally:
        pythoncom.CoUninitialize()


_NOT_APPS = {"explorer.exe", "textinputhost.exe", "applicationframehost.exe",
             "shellexperiencehost.exe", "searchhost.exe", "startmenuexperiencehost.exe",
             "systemsettingsbroker.exe", "lockapp.exe"}


def open_windows() -> str:
    """What is open on the laptop: browser tabs (all of them), folders and apps. It can, read-only."""
    lines, apps = [], {}
    for w in _windows():
        if _is_jarvis(w):
            continue
        if w["proc"] in _BROWSERS:
            try:
                tabs = _tab_names(w["hwnd"])
            except Exception:
                tabs = []
            tabs = tabs or [w["title"]]
            apps.setdefault(w["proc"], []).append(tabs)
        elif w["proc"] and w["proc"] not in _NOT_APPS:
            apps.setdefault(w["proc"], []).append(w["title"])
    for proc, wins in apps.items():
        name = proc.replace(".exe", "").title()
        if proc in _BROWSERS:
            n = sum(len(t) for t in wins)
            lines.append(f"{name}: {n} tab{'s' if n != 1 else ''} in {len(wins)} "
                         f"window{'s' if len(wins) != 1 else ''}:")
            for i, tabs in enumerate(wins, 1):
                lines += [f"  - window {i}: {t}" for t in tabs]
    others = [t for p, wins in apps.items() if p not in _BROWSERS for t in wins]
    if others:
        lines.append(f"Other apps ({len(others)}): " + ", ".join(others))
    try:
        folders = _folders()
    except Exception:
        folders = []
    if folders:
        lines.append(f"Folders ({len(folders)}): " + ", ".join(folders))
    if not lines:
        return "Nothing is open on the laptop apart from Jarvis."
    return "Open on the laptop right now (Jarvis itself not counted):\n" + "\n".join(lines)


_user_words = ""
_BROWSER_WORD = re.compile(r"\b(?:chrome|edge|firefox|brave|opera|browser)\b", re.I)
_TAB_WORD = re.compile(r"\b(?:tabs?|websites?|web ?sites?|sites?|pages?|links?|videos?|music|song|"
                       r"opened)\b", re.I)


def note_turn(user_input: str) -> None:
    global _user_words
    _user_words = user_input or ""


def _may_close_whole_browser() -> bool:
    if not _user_words:                 # not from a chat turn (tests, scripts): leave to caller
        return True
    return bool(_BROWSER_WORD.search(_user_words)) and not _TAB_WORD.search(_user_words)


_ALL_TABS = {"all tabs", "all the tabs", "tabs", "the tabs", "all websites", "all sites", "all pages",
             "all the websites", "everything", "all windows", "all the windows"}
_THAT_PAGE = {"website", "site", "web site", "web page", "webpage", "page", "tab",
              "browser tab", "it", "the page", "the site", "the website", "that one",
              "the tab", "search result", "result", "link", "the link"}


# "the website that you opened", "the page you opened for me", "this site": the last page
_SAID_THAT_PAGE = re.compile(
    r"^(?:the |that |this |my )?(?:web ?sites?|sites?|web ?pages?|pages?|tabs?|links?)"
    r"(?: (?:that |which )?(?:you|jarvis) (?:just |have |had |\'ve )?(?:open(?:ed)?|showed|found|pulled up|searched)"
    r"(?: for me| for sir)?)?$|^(?:the )?(?:web ?sites?|pages?|tabs?) (?:you|jarvis) (?:just |have )?open(?:ed)?$", re.I)


def _close_last_page(all_w) -> str:
    """Close the tab of the page a web search last opened for sir (tools/web_search.py)."""
    import time as _t
    from tools.web_search import LAST_OPENED
    mine = _close_recorded(1)
    if mine:
        return mine[0]
    from tools import my_tabs
    if my_tabs.STUCK:
        return (f"NOT CLOSED: '{my_tabs.STUCK[0]}' is still open. Chrome may be asking whether to leave the page.")
    title = (LAST_OPENED.get("title") or "").strip()
    if not title or _t.time() - LAST_OPENED.get("at", 0) > 3 * 3600:
        return "NOT FOUND: none of the pages I opened is still open, so there was nothing to close."
    real = _words(LAST_OPENED.get("window") or "")

    def same(win_title: str) -> bool:
        """The window shows the page Jarvis opened: its real title, else a close match."""
        wt = _words(win_title)
        if (real and real == wt) or wt == _words(title) or wt.startswith(_words(title) + " - "):
            return True
        want = set(re.findall(r"[a-z0-9]{3,}", _words(title))) - {"google", "chrome", "the", "and"}
        have = set(re.findall(r"[a-z0-9]{3,}", wt)) - {"google", "chrome"}
        return not real and len(want & have) >= 3 and len(want & have) / len(want) >= 0.5
    tabs = [w for w in all_w if w["proc"] in _BROWSERS and same(w["title"])]
    if not tabs:
        return (f"NOT FOUND: the page '{title}' is not the tab in front of any browser window "
                f"right now (only the front tab of each window can be seen). Nothing was closed.")
    if _close_tab(tabs[0]):
        from tools.web_search import OPENED_BEFORE
        LAST_OPENED.update(OPENED_BEFORE.pop() if OPENED_BEFORE else {"title": ""})
        return f"Closed the page '{title}' in {tabs[0]['proc'].replace('.exe', '').title()}."
    return (f"NOT CLOSED: the page '{title}' is open but its window could not be brought to the "
            f"front, so nothing was pressed. Sir can close it with Ctrl+W.")


def _close_recorded(most: int = 40) -> list:
    from tools import my_tabs
    from tools.web_search import LAST_OPENED, OPENED_BEFORE
    done = my_tabs.close(most)
    for title in done:
        for old in [o for o in OPENED_BEFORE if o.get("title") == title]:
            OPENED_BEFORE.remove(old)
        if LAST_OPENED.get("title") == title:
            LAST_OPENED.update(OPENED_BEFORE.pop() if OPENED_BEFORE else {"title": ""})
    return [f"Closed the page '{t}'." for t in done]


def _close_my_pages() -> str:
    """Closing one brings the next tab to the front, so look again each time."""
    import time as _t
    done = _close_recorded()
    for _ in range(6):
        said = _close_last_page([w for w in _windows() if not _is_jarvis(w)])
        if not said.startswith("Closed"):
            break
        done.append(said)
        _t.sleep(0.4)
    if not done:
        return said
    return done[0] if len(done) == 1 else f"Closed the {len(done)} pages I had opened."


def close_target(target: str) -> str:
    """Agent entry point: close a folder window, an app, or a site's tab."""
    text = re.sub(r"\s+(?:in|on) (?:my|the|this) (?:laptop|computer|pc)$", "", _words(target or ""))
    every = re.sub(r"^(?:all|every one|each)(?: of)? (?=.*\b(?:you|jarvis)\b)", "", text)
    if every != text and _SAID_THAT_PAGE.match(every):
        return _close_my_pages()
    text = re.sub(r"^(?:the|my|this|that)\s+", "", text)
    text = re.sub(r"\s+(?:window|windows|app|application|program)$", "", text).strip()
    if not text:
        return "NOT CLOSED: no target was named."
    folder = re.sub(r"\s+folder$", "", text).strip() if text.endswith("folder") else None
    all_w = [w for w in _windows() if not _is_jarvis(w)]

    if folder is None and text in ("jarvis", "yourself", "you"):
        return ("NOT CLOSED: that is Jarvis's own window; sir can close it himself. Say "
                "'close the Jarvis folder' for the folder.")

    # ── a folder: just its File Explorer tab ───────────────────────────────────
    # Windows 11 keeps folders as tabs of one window, and a window's title shows
    # only the tab in front, so closing the WINDOW would close every folder tab
    # in it. The shell lists each tab on its own; only the matching ones close.
    if folder is not None or text in ("downloads", "documents", "desktop", "pictures",
                                      "music", "videos"):
        name = folder if folder is not None else text
        return _close_folder(name)

    # ── "that website": the page Jarvis last opened for sir ────────────────────
    if re.match(r"(?:web ?sites|sites|web ?pages|pages|tabs|links)\b", text) and _SAID_THAT_PAGE.match(text):
        return _close_my_pages()
    if text in _THAT_PAGE or _SAID_THAT_PAGE.match(text):
        return _close_last_page(all_w)

    named = re.match(r"(.{3,60}?) (?:web ?page|page|web ?site|site|article|tab)$", text)
    if named and named[1] not in ("this", "that", "the", "last", "current", "web", "all", "every"):
        from tools import my_tabs
        done = my_tabs.close(1, named=re.sub(r"^(?:wikipedia|web) (?:page|article) (?:about|on|of) | wikipedia$", "", named[1]))
        if done:
            return f"Closed the page '{done[0]}'."
        if my_tabs.STUCK:
            return f"NOT CLOSED: the {named[1]} page is still open. Chrome may be asking whether to leave it."

    # ── a site: close just its tab ─────────────────────────────────────────────
    site = text.replace(" tab", "").strip()
    # LinkedIn, Claude or ChatGPT may be an app of its own, and "close LinkedIn" saw only tabs
    own = site in _SITES and not text.endswith(" tab") and [
        w for w in all_w if w["proc"].removesuffix(".exe") == site.replace(" ", "") and w["proc"] not in _BROWSERS]
    if own and (re.search(r"\bapp\b", target, re.I) or not any(w["proc"] in _BROWSERS and _has(w["title"], site) for w in all_w)):
        all_w = own                                       # closed as an app, below, and his tab is left alone
    elif site in _SITES or text.endswith(" tab"):
        tabs = [w for w in all_w if w["proc"] in _BROWSERS and _has(w["title"], site)]
        if not tabs:
            from tools import my_tabs
            if my_tabs.close(1, named=site):      # behind another tab, but one Jarvis opened
                return f"Closed the {site} tab I had opened."
            if my_tabs.STUCK:
                return f"NOT CLOSED: the {site} tab is still open. Chrome may be asking whether to leave the page."
            return (f"NOT FOUND: no browser window is showing '{site}' right now (only the "
                    f"tab in front of each window can be seen). Nothing was closed.")
        if _close_tab(tabs[0]):
            return f"Closed the {site} tab in {tabs[0]['proc'].replace('.exe', '').title()}."
        return (f"NOT CLOSED: the {site} tab is open but its window could not be brought to "
                f"the front, so nothing was pressed. Sir can close it with Ctrl+W.")

    # "Close all the tabs you opened": Jarvis cannot list which tabs those are, and closing browser
    # windows to be safe would close everything. Say so instead.
    if text in _ALL_TABS or re.search(r"\ball\b.*\b(?:tabs|websites|sites|pages|windows)\b", text):
        done = _close_recorded()
        if done:
            n = len(done)
            return f"Closed the {n} page{'s' if n > 1 else ''} I had opened and left your own tabs alone."
        if "window" not in text and text != "everything":
            return "NOT CLOSED: none of the pages I opened is still open, and I leave your own tabs alone. Name one to close it."
        return ("NOT CLOSED: I cannot tell which tabs are the ones I opened, and closing "
                "browser windows would close sir's other tabs too. Name the site or page "
                "('close YouTube Music', 'close that website') and its tab will close.")

    # ── an app: its windows ────────────────────────────────────────────────────
    procs = _APPS.get(text)
    if procs:
        # Calculator, Clock and other Store apps show through a shared frame, named only by title.
        hits = [w for w in all_w if w["proc"] in procs
                or (w["proc"] == "applicationframehost.exe" and w["title"].lower() == text)]
    else:
        hits = [w for w in all_w if _has(w["proc"].replace(".exe", ""), text)
                or _has(w["title"], text)]
    if not hits and len(text.replace(" ", "")) >= 5:
        flat = lambda t: re.sub(r"[^a-z0-9]", "", t.lower().removesuffix(".exe"))
        hits = [w for w in all_w if flat(text) in (flat(w["proc"]), flat(re.split(r" [-–—|] ", w["title"])[-1]), flat(w["title"]))]
    if not hits:
        return f"NOT FOUND: nothing called '{text}' is open. Nothing was closed."
    # A browser window holds all of sir's tabs, and its title names only the one in front ("YouTube
    # Music - Google Chrome"). Matching on that title must close the TAB, never the window:
    browsers = [w for w in hits if w["proc"] in _BROWSERS]
    asked_for_browser = text.replace(" ", "") in {p.replace(".exe", "") for p in _BROWSERS} \
        or (procs is not None and any(p in _BROWSERS for p in procs))
    if browsers and asked_for_browser and not _may_close_whole_browser():
        return ("NOT CLOSED: closing the whole browser would close all of sir's tabs, and he did "
                "not ask for that. Ask which site or page to close ('close YouTube Music' or "
                "'close that website'); only 'close Chrome' closes the browser itself.")
    if browsers and not asked_for_browser:
        closed = []
        for w in browsers[:1]:
            if _close_tab(w):
                closed.append(w["title"])
        others = [w for w in hits if w["proc"] not in _BROWSERS]
        done = _close(others) if others else []
        if closed or done:
            return (f"Closed the {text} tab" + (f" and {len(done)} other window"
                    f"{'s' if len(done) != 1 else ''}" if done else "") + ".")
        return (f"NOT CLOSED: the {text} tab is open but its window could not be brought to "
                f"the front, so nothing was pressed. Sir can close it with Ctrl+W.")
    done = _close(hits)
    n = len(done)
    return f"Closed {text} ({n} window{'s' if n != 1 else ''})."
