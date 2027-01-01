# tools/codefile.py — "write a program to ... and open VS Code": written, kept as a file, and opened in VS Code.
#
# Asked for a triangle program and VS Code, Jarvis showed the code, opened an empty VS Code and saved nothing.
import ast
import os
import re
import shutil

DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "workspace")
_EDITOR = r"(?:vs ?code|v ?s code|visual studio(?: code)?|the (?:code )?editor)"
_MAKE = re.compile(r"\b(?:write|make|create|give|generate|build|need|want)\b.{0,40}?\b(?:code|program|script|function)\b", re.I | re.S)
_THERE = re.compile(r"\b(?:open|launch|start|show|put|in|into|with|using)\b[^.?!]{0,30}\b" + _EDITOR + r"\b", re.I)
_TAIL = re.compile(r"[, ]*\b(?:and |then )*(?:then )?(?:open|launch|start|show|put)(?: (?:it|that|this|the (?:code|file|program)))?(?: (?:up|in|into|with|on))* " + _EDITOR + r"(?: (?:once|when|after) [^.?!]*| for me| please| as well| too)*", re.I)
_OPEN_IT = re.compile(r"^\W*(?:jarvis\W+)?(?:please )?(?:(?:can|could) you )?(?:now )?(?:open|show|put|save)(?: (?:it|that|this|the (?:code|program|script)))(?: (?:up|in|into|with|on|and open|it))* " + _EDITOR + r"(?: please| now| for me| sir)*\W*$", re.I)
_BLOCK = re.compile(r"```([\w+#.-]*)[ \t]*\n(.*?)```", re.S)
_EXT = {"python": "py", "py": "py", "c": "c", "cpp": "cpp", "c++": "cpp", "javascript": "js", "js": "js", "html": "html", "css": "css", "java": "java",
        "verilog": "v", "systemverilog": "sv", "vhdl": "vhd", "matlab": "m", "bash": "sh", "sh": "sh", "powershell": "ps1", "sql": "sql", "json": "json",
        "typescript": "ts", "kotlin": "kt", "rust": "rs", "go": "go", "arduino": "ino"}
BRIEF = ("You write one small, complete, working program for an engineering student. Python unless he names another language. If it needs values from him, ask for "
         "them with clear prompts when it runs and print the answer in words. Handle wrong or odd input sensibly. Short comments, no invented libraries. Reply with ONE "
         "fenced code block marked with its language, whose first line is a comment with a short file name such as `# triangle_type.py`, and after it at most two plain "
         "sentences on how to run and use it. Never say that you saved or opened anything.")


def wanted(text: str, history=None):
    """('write', the request) | ('open', code, language), or None."""
    text = (text or "").strip()
    if not text or len(text) > 1200:
        return None
    if _OPEN_IT.match(text):
        last = next((str(m.get("content") or "") for m in reversed(history or []) if m.get("role") == "assistant" and "```" in str(m.get("content") or "")), "")
        got = _BLOCK.search(last)
        return ("open", got[2], got[1]) if got else None
    if _MAKE.search(text) and _THERE.search(text):
        return ("write", _TAIL.sub("", text).strip(" ,.") or text)
    return None


def _save(code: str, lang: str) -> str:
    """A new file in workspace; one that is there already is never written over."""
    ext = _EXT.get((lang or "python").lower(), "txt")
    first = re.match(r"\s*(?:#|//|--|%|<!--|/\*)\s*([A-Za-z][\w-]{1,40})\.\w{1,4}\b", code)
    name = re.sub(r"[^A-Za-z0-9_]+", "_", first[1] if first else "program").strip("_") or "program"
    os.makedirs(DIR, exist_ok=True)
    path, n = os.path.join(DIR, f"{name}.{ext}"), 2
    while os.path.exists(path):
        path, n = os.path.join(DIR, f"{name}_{n}.{ext}"), n + 1
    with open(path, "x", encoding="utf-8") as f:
        f.write(code.rstrip() + "\n")
    from tools.filesystem import _mark_written
    _mark_written(path)                                    # so it is run only when sir asks for that (tools/shell.py)
    return path


def _editor() -> str:
    for base in (os.getenv("LOCALAPPDATA", "") + r"\Programs", os.getenv("ProgramFiles", "")):
        exe = os.path.join(base, "Microsoft VS Code", "Code.exe")
        if os.path.isfile(exe):
            return exe
    found = shutil.which("code")
    exe = os.path.join(os.path.dirname(os.path.dirname(found)), "Code.exe") if found else ""
    return exe if os.path.isfile(exe) else ""


def _show(path: str) -> str:
    name = os.path.basename(path)
    exe = _editor() if os.getenv("JARVIS_OPEN_SITES", "1") != "0" else ""
    if exe:
        try:
            os.startfile(exe, arguments=f'"{path}"')
            return f"It's saved as {name} in the workspace folder, and opening in VS Code, sir."
        except OSError:
            pass
    return f"It's saved as {name} in the workspace folder, sir, but I couldn't open VS Code."


def _sound(code: str, lang: str) -> bool:
    if (lang or "python").lower() not in ("python", "py"):
        return True
    try:
        ast.parse(code)
        return True
    except (SyntaxError, ValueError):
        return False


def reply(want) -> str:
    if want[0] == "open":
        return _show(_save(want[1], want[2]))
    from brain import llm
    llm.set_tier("heavy")
    said = ""
    for _ in range(2):
        said = llm.complete(BRIEF, want[1], max_tokens=2500)
        got = _BLOCK.search(said or "")
        if got and _sound(got[2], got[1]):
            after = " ".join(said[got.end():].split())[:400]
            return f"```{got[1] or 'python'}\n{got[2].rstrip()}\n```\n\n" + (after + " " if after else "") + _show(_save(got[2], got[1]))
    return "I couldn't get working code for that just now, sir, so I saved nothing. Please ask me once more."
