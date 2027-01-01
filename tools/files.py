# tools/files.py
import os
import re
import shutil
import urllib.parse

KNOWN_FOLDERS = {
    "downloads":  os.path.expanduser("~\\Downloads"),
    "desktop":    os.path.expanduser("~\\Desktop"),
    "documents":  os.path.expanduser("~\\Documents"),
    "pictures":   os.path.expanduser("~\\Pictures"),
    "music":      os.path.expanduser("~\\Music"),
    "videos":     os.path.expanduser("~\\Videos"),
    "jarvis":     os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "d drive":    "D:\\",
    "c drive":    "C:\\",
    "d:":         "D:\\",
    "c:":         "C:\\",
}

KNOWN_APPS = {
    "notepad":      "notepad.exe",
    "calculator":   "calc.exe",
    "chrome":       r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "browser":      r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "explorer":     "explorer.exe",
    "vs code":      "code.exe",
    "vscode":       "code.exe",
    "arduino":      "arduino.exe",
    "whatsapp":     "whatsapp:",
    "spotify":      "spotify:",
    "netflix":      "netflix:",
    "photos":       "ms-photos:",
    "settings":     "ms-settings:",
    "store":        "ms-windows-store:",
    "mail":         "outlookmail:",
    "calendar":     "outlookcal:",
    "google news":  "https://news.google.com",
    "maps":         "https://maps.google.com",
    "chatgpt":      "https://chatgpt.com",
    "claude":       "https://claude.ai",
    "instagram":    "https://www.instagram.com",
    "whatsapp web": "https://web.whatsapp.com",
    "linkedin":     "https://www.linkedin.com",
    "github":       "https://www.github.com",
    "youtube":      "https://www.youtube.com",
    "gmail":        "https://mail.google.com",
    "drive":        "https://drive.google.com",
    "google drive": "https://drive.google.com",
    "google":       "https://www.google.com",
    "google docs":  "https://docs.google.com",
    "google sheets": "https://sheets.google.com",
    "google calendar": "https://calendar.google.com",
    "google meet":  "https://meet.google.com",
    "youtube music": "https://music.youtube.com",
    "amazon":       "https://www.amazon.in",
    "flipkart":     "https://www.flipkart.com",
    "wikipedia":    "https://www.wikipedia.org",
}


def _named(table: dict, text: str):
    """The entry whose name appears in [text] as whole words, longest name
    first. Plain substring matching, in table order, found "mail" inside
    "gmail" and opened the Windows Mail app for "open Gmail"."""
    for name in sorted(table, key=len, reverse=True):
        if re.search(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", text):
            return name, table[name]
    return None


def _only_filler(text: str, name: str) -> bool:
    """Whether what is left of [text] around a known [name] says nothing: "gmail please", not "google pay"."""
    left = re.sub(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", " ", text, count=1)
    return all(w in _FILLER for w in re.findall(r"[a-z0-9]+", left))


_FILLER = set("""a an and at for from go google home homepage in inbox into it jarvis launch main me my new now of on open our page
please quickly screen show site sir start tab the this to up web webpage website window with www com""".split())


# Searches run in Python, never through cmd.exe: the target name is only ever
# compared against directory entries, so no text can be executed (25 Oct 2026).
_SEARCH_ROOTS = [os.path.expanduser("~"), "D:\\"]
# Modern apps (Arduino IDE 2.x, VS Code, Discord, Slack) install to
# AppData\Local\Programs, not Program Files. The old roots missed them so
# "open Arduino IDE" wrongly reported "executable not found".
_APP_ROOTS = [
    "C:\\Program Files", "C:\\Program Files (x86)",
    os.path.join(os.path.expanduser("~"), r"AppData\Local\Programs"),
    os.path.join(os.path.expanduser("~"), r"AppData\Roaming\Microsoft\Windows\Start Menu\Programs"),
    r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs",
]
_MAX_DEPTH = 3


def _walk(roots, want_dirs: bool, name: str, suffix: str = ""):
    """Bounded breadth-first search; returns matching paths, shortest first."""
    name = name.lower()
    hits, frontier = [], [(r, 0) for r in roots if os.path.isdir(r)]
    while frontier and len(hits) < 20:
        path, depth = frontier.pop(0)
        try:
            with os.scandir(path) as it:
                for e in it:
                    low = e.name.lower()
                    is_dir = e.is_dir(follow_symlinks=False)
                    if name in low and is_dir == want_dirs and low.endswith(suffix):
                        hits.append(e.path)
                    if is_dir and depth < _MAX_DEPTH and not low.startswith((".", "$")):
                        frontier.append((e.path, depth + 1))
        except OSError:
            continue
    return sorted(hits, key=len)


def _find_folder(name: str) -> str | None:
    from tools.filesystem import private
    hits = [h for h in _walk(_SEARCH_ROOTS, True, name) if not private(h)]
    return hits[0] if hits else None


def _find_app(name: str) -> str | None:
    found = shutil.which(name) or shutil.which(name + ".exe")
    if found:
        return found
    hits = _walk(_APP_ROOTS, False, name, ".exe")
    return hits[0] if hits else None


_CHROME = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
           r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
           os.path.expanduser(r"~\AppData\Local\Google\Chrome\Application\chrome.exe")]
_URL = re.compile(r"^https?://[^\s\"'<>]+$", re.I)
_BARE = re.compile(r"^(www\.)?[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}(/[^\s\"'<>]*)?$", re.I)


def as_url(text: str) -> str | None:
    """'https://x.com/a' or 'github.com/me' -> a safe https URL; else None."""
    t = (text or "").strip()
    if _URL.match(t):
        return t
    if _BARE.match(t):
        return "https://" + t
    return None


def open_url(url: str) -> str:
    """The URL is checked to be plain http(s) with no quotes or spaces, so it can only ever be one argument
    to Chrome."""
    url = as_url(url)
    if not url:
        return "That isn't a web address I can open."
    chrome = next((p for p in _CHROME if os.path.isfile(p)), None)
    from tools import my_tabs
    before = my_tabs.seen()                 # so "close the website" can find this one again
    if chrome:
        os.startfile(chrome, arguments=f'"{url}"')
    else:
        os.startfile(url)
    my_tabs.track(url, before)
    return f"Opening {url} in {'Chrome' if chrome else 'the browser'}."


def _open(thing: str) -> None:
    """Open a path, executable or URI via the OS — no shell involved."""
    thing = thing.strip('"')
    if _URL.match(thing):
        open_url(thing)
    else:
        os.startfile(thing)


# Windows already keeps the list of installed apps with a launch id for each, Store apps included;
# this asks it.


def _norm(s: str) -> str:
    s = re.sub(r"\b\d+(?:\.\d+)*\b", " ", (s or "").lower())       # "KiCad 10.0" -> "kicad"
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s)).strip()


def start_apps() -> list:
    """[(name, launch id)] for every app in the Start menu (tools/startapps.py)."""
    from tools.startapps import start_apps as _apps
    return _apps()


def _start_app(text: str, apps: list = None):
    """The installed app [text] names: exact, then a close spelling ("keycad"
    for KiCad), never a loose partial. Returns (name, launch id) or None."""
    import difflib
    want = _norm(text)
    if len(want) < 3:
        return None
    apps = start_apps() if apps is None else apps
    exact = [a for a in apps if _norm(a[0]) == want]
    if exact:
        return min(exact, key=lambda a: len(a[0]))
    # The maker's name or edition around it: "teams" -> Microsoft Teams,
    # "zoom" -> Zoom Workplace.
    if len(want) >= 4:
        around = [a for a in apps if _norm(a[0]).startswith(want + " ")
                  or _norm(a[0]).endswith(" " + want)]
        if around:
            return min(around, key=lambda a: len(a[0]))
    # A misheard spelling: "keycad" is two letters from "kicad".
    squash = want.replace(" ", "")
    best, score = None, 0.0
    for name, appid in apps:
        n = _norm(name).replace(" ", "")
        s = difflib.SequenceMatcher(None, squash, n).ratio()
        # Same first letter and same ending, so "slack" never becomes "clock".
        if (len(squash) >= 5 and len(n) >= 5 and squash[0] == n[0]
                and squash[-3:] == n[-3:] and _edits(squash, n) <= 2):
            s = max(s, 0.9)
        if s > score:
            best, score = (name, appid), s
    return best if score >= 0.85 else None


def _edits(a: str, b: str) -> int:
    """Levenshtein distance (small strings only)."""
    if abs(len(a) - len(b)) > 3:
        return 99
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _launch(appid: str) -> None:
    os.startfile(f"shell:AppsFolder\\{appid}")


def open_target(target: str) -> str:
    """Agent entry point: open an app, folder, or website by name; his cursor goes to what appears."""
    from tools import pointer
    before = pointer.windows_now()
    said = _open_target(target)
    if re.match(r"Launching |Opening .*folder", said):      # a page's new tab is pointed at by my_tabs
        pointer.opened(before, re.sub(r"^(?:Launching|Opening(?: the)?) | \(.*|\.$", "", said))
    return said


def _open_target(target: str) -> str:
    text = (target or "").lower().strip()
    if not text:
        return "No target was specified."

    # ── a web address ─────────────────────────────────────────────────────────
    if as_url(target.strip()):
        return open_url(target.strip())

    path = os.path.expandvars(os.path.expanduser(target.strip().strip('"\'')))
    from tools.filesystem import private, PRIVATE_SAID
    if private(path) and not re.search(r"1password", path, re.I):
        return f"NOT OPENED: {PRIVATE_SAID}. Sir can open it himself."
    if os.path.isabs(path) and os.path.exists(path):
        _open(path)
        kind = "folder" if os.path.isdir(path) else "file"
        return f"Opening the {kind} {os.path.basename(path.rstrip(chr(92) + '/')) or path}."

    # "Gmail in Chrome": the site is what is wanted; sites open in Chrome anyway.
    text = re.sub(r"\s+(?:in|on|using|with|via)\s+(?:google\s+)?(?:chrome|the browser|browser)$",
                  "", text).strip() or text
    text = re.sub(r"^(?:the|my)\s+", "", text).strip(" .!?")
    # "the Canva app" is an app; "the jarvis folder" is a folder.
    is_app = bool(re.search(r"\s+(?:app|application|software|program)$", text))
    is_folder = bool(re.search(r"\s+folder$", text))
    text = re.sub(r"\s+(?:app|application|software|program|folder)$", "", text).strip() or text
    is_site = bool(re.search(r"\s+(?:website|web ?site|site)$", text))
    if is_site and re.sub(r"\s+(?:website|web ?site|site)$", "", text) in KNOWN_APPS:
        text = re.sub(r"\s+(?:website|web ?site|site)$", "", text)

    # ── exact names first: a folder, an app or site Jarvis knows ──────────────
    if not is_app and text in KNOWN_FOLDERS:
        _open(KNOWN_FOLDERS[text])
        return f"Opening {text} folder."
    # "Open LinkedIn", then "Open LinkedIn app" both opened the website, though the app
    # is installed. An installed app of exactly that name comes before a website.
    if not is_folder and not is_site and _URL.match(KNOWN_APPS.get(text, "")):
        hit = _start_app(text)
        if hit and hit[0].lower().strip() == text:
            _launch(hit[1])
            return f"Launching {hit[0]}."
    if not is_folder and text in KNOWN_APPS:
        _open(KNOWN_APPS[text])
        return f"Opening {text}." if _URL.match(KNOWN_APPS[text]) else f"Launching {text}."

    # ── an installed app (Start menu), exact or a close spelling ──────────────
    if not is_folder:
        hit = _start_app(text)
        if hit:
            _launch(hit[1])
            return f"Launching {hit[0]}."

    # ── a known name inside a longer phrase ("youtube music", "gmail please") ─
    hit = None if is_app else _named(KNOWN_FOLDERS, text)
    if hit and (is_folder or text == hit[0]):
        _open(hit[1])
        return f"Opening {hit[0]} folder."
    hit = None if is_folder else _named(KNOWN_APPS, text)
    if hit and not _only_filler(text, hit[0]):           # "Open Google Pay" opened google.com
        hit = None
    if hit:
        _open(hit[1])
        return f"Opening {hit[0]}." if _URL.match(hit[1]) else f"Launching {hit[0]}."

    # ── a folder by that exact name somewhere in his files ────────────────────
    if not is_app:
        path = _find_folder(text)
        if path and os.path.basename(path).lower() == text:
            _open(path)
            return f"Opening the {os.path.basename(path)} folder ({path})."

    # ── an app executable by that name ────────────────────────────────────────
    if not is_folder:
        app_path = _find_app(text)
        if app_path:
            _open(app_path)
            return f"Launching {text}."
    if is_app or is_folder:
        kind = "app" if is_app else "folder"
        return f"NOT FOUND: There's no {kind} called '{text}' on the laptop, so nothing was opened."

    # ── nothing local by that name: treat it as a website ─────────────────────
    # "open google news", "open the vtu results page": Chrome goes straight to
    # the top search result (DuckDuckGo's !ducky), rather than Jarvis saying it
    # can't open a browser.
    query = re.sub(r"^(the|my)\s+|\s+(website|site|page|in chrome)$", "", text).strip()
    open_url("https://duckduckgo.com/?q=" + urllib.parse.quote_plus("!ducky " + query))
    return (f"NOT FOUND: no app or folder called '{query}' exists on the laptop. Nothing was "
            f"launched as an app; a web search for it (its top result) was opened in Chrome instead. Tell sir "
            f"exactly that, and that you cannot click things on his screen.")
