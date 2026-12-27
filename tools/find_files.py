# tools/find_files.py "Find my station project", "where is my resume": search the laptop's folders and
# files by name.
#
# Read-only and names only (contents are read_file / summarize_folder's job).
# Secret files and system folders are never listed. Bounded by depth, by a
# list of folders that are always noise (caches, toolchains, .git), and by a
# time budget, so it answers in a few seconds even on a full D: drive.
import os
import re
import time
from datetime import datetime

ROOTS = [r for r in ("D:\\", os.path.expanduser("~")) if os.path.isdir(r)]
MAX_DEPTH = 5
BUDGET_S = 6.0
MAX_HITS = 25

# Never descended into: system, caches, toolchains, dependency trees.
_SKIP = {
    "windows", "program files", "program files (x86)", "programdata", "$recycle.bin",
    "system volume information", "appdata", "node_modules", ".git", "__pycache__",
    ".venv", "venv", "env", "site-packages", ".gradle", "gradle-home", "pub-cache",
    ".pub-cache", "build", ".dart_tool", "android-build", "sdk", ".cache", ".npm",
    ".nuget", ".m2", ".vscode", ".idea", ".metadata", ".android", "tts_cache", "trash",
    "intermediates", "docnav", "obj", "dist", ".next", "target", "runs", "openlane_runs",
}
# Tool installs (Vivado, ESP-IDF, Python, Tcl...): thousands of files named
# like anything ("char.tcl" for "charging"), none of them sir's work.
_SKIP_RE = re.compile(r"^(esp-idf.*|\d{4}\.\d+|xilinx|vivado|vitis|matlab.*|python\d*|"
                      r"lib|libs|include|tcl|tps|msys64|mingw.*|boost.*|toolchain.*|"
                      r"git|locale|regression_results|scripts|dlls|share|anaconda\d*|miniconda\d*)$", re.I)
_WORD = re.compile(r"[a-z0-9]+")
_STOP = {"the", "a", "an", "of", "my", "for", "and", "project", "projects", "file",
         "folder", "design", "system", "using", "based", "with"}


def _words(s: str) -> list:
    """Meaningful words, in order (order matters for initials: neural network -> nn)."""
    out = []
    for w in _WORD.findall(s.lower()):
        if w not in _STOP and len(w) > 1 and w not in out:
            out.append(w)
    return out


def _same(w: str, h: str) -> bool:
    """Query word w matches name word h: equal, or sharing most of a stem
    ("manager"/"management", "robotic"/"robo"). Fragments under 4 letters must
    match exactly, or "medicine" finds every folder called "me"."""
    if w == h:
        return True
    if min(len(w), len(h)) < 4:
        return False
    p = len(os.path.commonprefix([w, h]))
    return p >= 4 and p >= 0.75 * min(len(w), len(h))


def _score(name: str, want: list, phrase: str) -> float:
    n = name.lower()
    compact = re.sub(r"[^a-z0-9]", "", n)
    if phrase and phrase in compact:
        return 10.0
    have = _words(n.replace("_", " ").replace("-", " "))
    matched = {w for w in want if any(_same(w, h) for h in have)}
    # initials: "nn" in "gl-controller" stands for "neural network" —
    # but only alongside a real word match, or "md", "ca" and "ra" match
    # half the folders on the drive
    if matched:
        for a, b in zip(want, want[1:]):
            if a[0] + b[0] in have:
                matched |= {a, b}
    return len(matched) / max(1, len(want))


def find(query: str, kind: str = "any") -> str:
    from tools.filesystem import readable
    want = _words(query or "")
    if not want:
        return "Tell me what to look for, sir: a name or a few words from it."
    phrase = re.sub(r"[^a-z0-9]", "", (query or "").lower())
    phrase = phrase if len(phrase) >= 5 else ""
    need = 1.0 if len(want) <= 1 else 0.5
    hits, seen, start = [], 0, time.monotonic()
    timed_out = False
    for root in ROOTS:
        base_depth = root.rstrip("\\/").count(os.sep)
        for dirpath, dirnames, filenames in os.walk(root):
            if time.monotonic() - start > BUDGET_S:
                timed_out = True
                break
            depth = dirpath.rstrip("\\/").count(os.sep) - base_depth
            dirnames[:] = [d for d in dirnames
                           if d.lower() not in _SKIP and not _SKIP_RE.match(d)
                           and not d.startswith(("$", "."))
                           and depth < MAX_DEPTH]
            seen += 1
            if kind in ("any", "folder"):
                for d in dirnames:
                    s = _score(d, want, phrase)
                    if s >= need and readable(os.path.join(dirpath, d))[0]:
                        hits.append((s, "folder", os.path.join(dirpath, d)))
            if kind in ("any", "file"):
                for f in filenames:
                    s = _score(os.path.splitext(f)[0], want, phrase)
                    full = os.path.join(dirpath, f)
                    if s >= need and readable(full)[0]:
                        hits.append((s, "file", full))
        if timed_out:
            break
    if not hits:
        return (f"Nothing on the laptop is named like '{query}', sir (searched {seen} "
                f"folders on D: and your user folder by name). Names can differ from "
                f"titles: try a shorter word, or search_brain for words inside files.")
    hits.sort(key=lambda h: (-h[0], h[1] != "folder", len(h[2])))
    lines = [f"Found by name for '{query}' ({len(hits)} matches, best first):"]
    for _, typ, path in hits[:MAX_HITS]:
        try:
            when = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%d %b %Y")
        except OSError:
            when = "?"
        lines.append(f"  {typ:<6} {path}   (changed {when})")
    if timed_out:
        lines.append("  [stopped at the time limit; there may be more]")
    return "\n".join(lines)
