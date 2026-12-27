# tools/folder_digest.py
# "Go to D:\Projects and summarise what's inside" in one step.
#
# From the OpenJarvis video sir sent: summarising a whole folder, or
# finding the one document in it, was its most useful trick. Done with
# list_dir + read_file it takes one tool call per file and blows the 8k
# tokens-a-minute budget. This reads the start of each readable file in a
# single call, inside the same secret-file rules as read_file.
import fnmatch
import os

from tools.filesystem import readable, _injection_warning

TEXT_EXT = {".txt", ".md", ".rst", ".csv", ".json", ".py", ".c", ".h", ".cpp", ".js",
            ".jsx", ".ts", ".html", ".css", ".v", ".sv", ".m", ".ini", ".yaml", ".yml",
            ".log", ".tex"}
DOC_EXT = {".pdf", ".docx"}
PER_FILE = 700          # characters taken from each file
BUDGET = 4200           # file text in total; with names and notes it stays under 6,000
MAX_FILES = 12
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "build", "dist"}


def _text(path: str, ext: str) -> str:
    try:
        if ext in TEXT_EXT:
            if os.path.getsize(path) > 2 * 1024 * 1024:
                return ""
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                return f.read(20000)
        if ext == ".pdf":
            from tools.vault import _read_pdf
            return _read_pdf(path)[:20000]
        if ext == ".docx":
            import docx
            return "\n".join(p.text for p in docx.Document(path).paragraphs)[:20000]
    except Exception:
        return ""
    return ""


def digest(path: str, pattern: str = "") -> str:
    """The files in a folder (two levels deep) and the opening text of each."""
    path = (path or "").strip().strip('"')
    if not os.path.isdir(path):
        return f"No folder at {path}."
    from tools.filesystem import private, PRIVATE_SAID
    if private(path):
        return f"I will not look in there, sir: {PRIVATE_SAID}."
    found = []
    base_depth = path.rstrip("\\/").count(os.sep)
    for root, dirs, files in os.walk(path):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        if root.rstrip("\\/").count(os.sep) - base_depth >= 2:
            dirs[:] = []
        for name in sorted(files):
            if not private(os.path.join(root, name)):
                found.append(os.path.join(root, name))
    if pattern:
        # "Find the Q3 marketing plan": a file NAMED for it first, else a file
        # whose text mentions it (the first 150 readable files are checked).
        want = pattern.lower().strip("*")
        named = [f for f in found if fnmatch.fnmatch(os.path.basename(f).lower(), f"*{want}*")]
        if not named:
            for f in found[:150]:
                ext = os.path.splitext(f)[1].lower()
                if ext in TEXT_EXT | DOC_EXT and readable(f)[0] and want in _text(f, ext).lower():
                    named.append(f)
        found = named
    if not found:
        return (f"Nothing in {path} matches '{pattern}'." if pattern else f"{path} has no files.")

    out = [f"{path}: {len(found)} file(s)" + (f" matching '{pattern}'" if pattern else "")]
    used, read, skipped = 0, 0, []
    for full in found:
        rel = os.path.relpath(full, path)
        ext = os.path.splitext(full)[1].lower()
        if ext not in TEXT_EXT | DOC_EXT or not readable(full)[0]:
            skipped.append(rel)
            continue
        if read >= MAX_FILES or used >= BUDGET:
            skipped.append(rel)
            continue
        body = " ".join(_text(full, ext).split())[:min(PER_FILE, BUDGET - used)]
        if not body:
            skipped.append(rel)
            continue
        out.append(f"\n## {rel}\n{body}" + _injection_warning(body, rel))
        used += len(body)
        read += 1
    if skipped:
        shown = ", ".join(skipped[:15]) + (f" and {len(skipped) - 15} more" if len(skipped) > 15 else "")
        out.append(f"\nNot read (binary, secret, empty or over the limit): {shown}")
    out.append(f"\n[Read the opening of {read} file(s). Summarise only from this text and "
               f"name the files; say which files were not read.]")
    return "\n".join(out)
