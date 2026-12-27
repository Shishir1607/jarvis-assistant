# tools/ask_claude.py — "ask Claude ..." and "tell Claude Code to ... in my ATLAS project".
#
#   * A question: answered in the background and read out. Claude gets no files, no commands and
#     none of sir's connections, only web search.
#   * A job for Claude Code: the Claude desktop app opens on the project he names (claude --desktop)
#     and his words are typed into the prompt box, not sent. He presses Enter, or says "send it".
#     "... in the terminal" opens a terminal window instead, after his "yes". Trust and permission
#     questions are his to answer; Jarvis never answers them.
# Jarvis's own folder is not offered: his rules must not be changed by a misheard sentence.
import difflib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time

ANSWER_S = 150
YES_FOR = 120
PROJECTS = "D:\\"
_NOT_PROJECTS = re.compile(r"^(?:jarvis.*|\$.*|\..*|downloads|git|python.*|node.*|android-build|docker|espressif|miktex|"
                           r"system volume information|c-moved|temp|tmp|\d+\.\d+|programs?|program files.*|light-apps|ledfx|hyperhdr)$", re.I)
_CLAUDE = r"(?:claude|cloud|clod|claud)"
_LEAD = r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:please )?(?:(?:can|could|will) you )?(?:please )?"
_CODE = re.compile(_LEAD + r"(?:(?:open|launch|start|use|get|have) " + _CLAUDE + r" code(?:,? and (?:ask|tell)(?: it)?| with(?: the prompt| this prompt)?|)|"
                   r"(?:ask|tell|prompt|message) " + _CLAUDE + r" code(?: with)?)\s*[:,]?\s*(?:to )?(?P<task>.{4,2000})$", re.I | re.S)
_IN_FIRST = re.compile(_LEAD + r"in (?:my |the )?(?P<where>[\w .-]{2,40}?)(?: project| folder| repo)?,? (?P<rest>(?:ask|tell|get|have|use) " + _CLAUDE + r" code .+)$", re.I | re.S)
_ASK = re.compile(_LEAD + r"(?:open " + _CLAUDE + r",? and ask(?: it)?|ask " + _CLAUDE + r"|(?:send|give) (?:this |a )?(?:prompt |question |message )?to " + _CLAUDE +
                  r"|(?:give|send) " + _CLAUDE + r" (?:this|the|a) (?:prompt|question|message))(?! code\b)\s*[:,]?\s*(?P<q>.{3,4000})$", re.I | re.S)
_WHERE = re.compile(r".*(?P<cut>[ ,]+(?:in|on|for|inside) (?:my |the )?(?P<where>[\w .-]{2,40}?)(?P<kind> project| folder| repo(?:sitory)?)?[ .!?]*)$", re.I | re.S)
_TERMINAL = re.compile(r"[ ,]+(?:in|using|from) (?:the |a )?(?:terminal|command line|console)\b", re.I)
_DESKTOP = re.compile(r"[ ,]+(?:in|on|using|from) (?:the |my )?(?:claude )?(?:desktop|laptop)(?: app| application)?\b", re.I)
_JUST_OPEN = re.compile(_LEAD + r"(?:open|launch|start) " + _CLAUDE + r" code(?:(?: app)?(?: in| on| for) (?:my |the )?(?P<where>[\w .-]{2,40}?)(?: project| folder| repo)?)?[ .!?]*$", re.I)
_YES = re.compile(r"^\W*(?:yes|yeah|yep|sure|ok|okay|go ahead|do it|send(?: it| that)?|open it|press enter)(?:\W+(?:jarvis|sir|please|go ahead|do it|send it))*\W*$", re.I)

REMEMBER_S = 600         # "ask Claude ..." again within ten minutes goes on with the same conversation
_chat = {"id": "", "at": 0.0}
_waiting = {}       # {task, folder, at}: a job waiting for his yes
_proc = {"p": None}
_stopped = {"it": False}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def projects() -> dict:
    """{name: folder} of his projects: the folders on D: that are his work."""
    from tools.filesystem import private
    try:
        return {e.name: e.path for e in os.scandir(PROJECTS)
                if e.is_dir(follow_symlinks=False) and not _NOT_PROJECTS.match(e.name) and not private(e.path)}
    except OSError:
        return {}


def find_project(name: str) -> list:
    """The folders [name] could mean. Of several, the one that is a git project ("ATLAS" is
    atlas-repo, not its dataset or backups); a misheard spelling only when nothing else fits."""
    want = _norm(name)
    if len(want) < 3:
        return []
    have = {_norm(n): p for n, p in projects().items()}
    if want in have:
        return [have[want]]
    hits = [p for n, p in have.items() if want in n]
    if len(hits) > 1:
        code = [p for p in hits if os.path.exists(os.path.join(p, ".git"))]
        return code if len(code) == 1 else hits
    return hits or [have[n] for n in difflib.get_close_matches(want, have, 1, 0.8)]


def wanted(text: str):
    """('yes',) | ('code', task, where) | ('ask', question), or None."""
    text = (text or "").strip()
    if _waiting:
        if time.time() - _waiting["at"] < YES_FOR and _YES.match(text):
            return ("yes",)
        # "ATLAS" or "in the ATLAS project", in answer to "which project?"
        if not _waiting["folder"] and time.time() - _waiting["at"] < YES_FOR and len(text) < 60:
            name = re.sub(r"^\W*(?:in |it'?s |use )?(?:my |the )?|(?: project| folder| repo)?\W*$", "", text, flags=re.I)
            if find_project(name):
                return (_waiting["how"], _waiting["task"], name)
        _waiting.clear()
    terminal = bool(_TERMINAL.search(text))
    text = _DESKTOP.sub("", _TERMINAL.sub("", text)) if re.search(_CLAUDE + r" code\b", text, re.I) else text
    m = _JUST_OPEN.match(text)
    if m and not terminal and (not m["where"] or find_project(m["where"])):
        return ("open", m["where"] or "")
    first = _IN_FIRST.match(text)
    m = _CODE.match(first["rest"] if first else text)
    if m:
        task, where = m["task"].strip(), first["where"] if first else ""
        w = _WHERE.match(task)
        # "in the ATLAS project" names a folder; "in the login page" is part of the job.
        if not where and w and (w["kind"] or find_project(w["where"])):
            where, task = w["where"], task[: w.start("cut")].strip()
        return (("terminal" if terminal else "code"), task, where) if len(task) >= 4 else None
    m = _ASK.match(text)
    return ("ask", m["q"].strip()) if m else None


def _exe() -> str:
    own = os.path.expanduser(r"~\.local\bin\claude.exe")
    return own if os.path.isfile(own) else (shutil.which("claude.exe") or "")


def _env() -> dict:
    """Without API keys, so his own plan is used, and without traces of another Claude session."""
    return {k: v for k, v in os.environ.items() if not re.match(r"ANTHROPIC_|CLAUDE", k, re.I) and not k.upper().endswith("_API_KEY")
            and k.upper() not in ("JARVIS_ACCESS_TOKEN", "GMAIL_APP_PASSWORD")}


def stop() -> None:
    p = _proc["p"]
    if p and p.poll() is None:
        _stopped["it"] = True
        p.kill()


def ask(question: str) -> str:
    """Claude's answer to a question, or plainly why there is none."""
    from tools.filesystem import redact_secrets
    exe = _exe()
    if not exe:
        return "Claude Code isn't installed on the laptop, sir, so I can't reach Claude."
    _stopped["it"] = False
    prompt = (redact_secrets(question)[:4000] + "\n\n(The answer is read aloud: plain sentences, no markdown, at most "
              "120 words unless a longer answer is asked for.)")
    args = [exe, "-p", "--output-format", "json", "--model", "sonnet", "--tools", "WebSearch", "--allowedTools", "WebSearch",
            "--strict-mcp-config", "--safe-mode", "--permission-prompts", "none"]
    again = _chat["id"] if time.time() - _chat["at"] < REMEMBER_S else ""
    if again:
        args += ["--resume", again]
    try:
        empty = os.path.join(tempfile.gettempdir(), "jarvis-asks-claude")   # nothing of his to look at; the
        os.makedirs(empty, exist_ok=True)                                   # same folder, or it can't go on
        p = _proc["p"] = subprocess.Popen(args, cwd=empty, env=_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                          creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            out, err = p.communicate(prompt, timeout=ANSWER_S)
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            return "Claude took too long to answer, sir, so I stopped waiting."
    except OSError as e:
        return f"I couldn't start Claude, sir ({type(e).__name__})."
    try:
        got = json.loads(out)
    except ValueError:
        got = {}
    said = str(got.get("result") or "").strip()
    if again and not said and not _stopped["it"]:     # that conversation is gone: ask afresh, once
        _chat.update(id="", at=0.0)
        return ask(question)
    if got.get("is_error") or not said:
        print(f"[Jarvis] claude: exit {p.returncode} {(said or err or '')[:160]!r}")
        if re.search(r"log ?in|sign|auth|credential", said + err, re.I):
            return "Claude Code isn't signed in on the laptop, sir. Open a terminal, type claude, and sign in once."
        if re.search(r"limit|rate|overloaded|429|529", said + err, re.I):
            return "Your Claude plan has reached its limit for now, sir. Try again later."
        return "Claude didn't give me an answer that time, sir."
    _chat.update(id=str(got.get("session_id") or ""), at=time.time())
    return f"Claude says: {said}"


def open_code(task: str, folder: str) -> str:
    """A Claude Code window in [folder] with [task] as its first message. He takes it from there."""
    exe = _exe()
    if not exe:
        return "Claude Code isn't installed on the laptop, sir."
    try:
        # No shell. "--" ends the options, so his words can never be read as one.
        subprocess.Popen([exe, "--permission-mode", "manual", "--", task], cwd=folder, env=_env(),
                         creationflags=subprocess.CREATE_NEW_CONSOLE)
    except OSError as e:
        return f"I couldn't open Claude Code, sir ({type(e).__name__})."
    return (f"Claude Code is open on the laptop in {os.path.basename(folder)}, with your prompt, sir. "
            "The first time in a folder it asks if you trust it, and it asks before it changes anything. Those answers are yours.")


def _app_window():
    """The Claude app when it is the window in front, else None."""
    from tools import windows
    from tools.pilot import _user32
    front = _user32.GetForegroundWindow()
    return next((x for x in windows._windows() if x["hwnd"] == front and x["proc"] == "claude.exe"), None)


def _box(x, folder: str):
    """(the prompt box, what is in it) of a NEW session on [folder], else (None, '').
    A chat that is already open has "Chat messages" on the page: his words must never land there."""
    from tools.pilot import Screen, _uia
    uia, U = _uia()
    try:
        root = uia.ElementFromHandle(x["hwnd"])
        named = lambda n: uia.CreatePropertyCondition(30005, n)
        # "New session" too: while an open chat is still loading, its messages are not there yet.
        if (root.FindFirst(4, named("Chat messages")) or not root.FindFirst(4, named("New session"))
                or not root.FindFirst(4, named("Folder: " + os.path.basename(folder)))):
            return None, ""
        e = root.FindFirst(4, uia.CreateAndCondition(uia.CreatePropertyCondition(30003, 50004), named("Prompt")))
        if not e:
            return None, ""
        reader = Screen.__new__(Screen)             # only its way of reading a field
        reader.U = U
        held = re.sub(r"[\u200b\ufeff\ufffc]", "", reader._value(e)).strip()
    except Exception:                               # the page changed while it was being read
        return None, ""
    return ("Prompt", 50004, e, True), "" if held == "Describe a task or ask a question" else held


def _asks_trust(x) -> bool:
    """The app is asking whether he trusts this folder. Only he answers that."""
    from tools.pilot import _uia
    uia, _ = _uia()
    try:
        return bool(uia.ElementFromHandle(x["hwnd"]).FindFirst(4, uia.CreatePropertyCondition(30005, "Trust workspace")))
    except Exception:
        return False


def desktop(folder: str) -> str:
    """Open the Claude desktop app on [folder]. '' when it is in front and ready, else why not."""
    exe = _exe()
    if not exe:
        return "Claude Code isn't installed on the laptop, sir."
    try:                                            # it insists on a console of its own; that closes by itself
        p = subprocess.Popen([exe, "--desktop"], cwd=folder, env=_env(), creationflags=subprocess.CREATE_NEW_CONSOLE)
        if p.wait(25) != 0:
            return "The Claude desktop app wouldn't open there, sir."
    except subprocess.TimeoutExpired:
        p.kill()
        return "The Claude desktop app didn't answer, sir."
    except OSError as e:
        return f"I couldn't open Claude, sir ({type(e).__name__})."
    for _ in range(40):
        if _app_window():
            time.sleep(1.5)                         # the new page comes a moment after the window
            return ""
        time.sleep(0.25)
    return "I opened Claude, sir, but it didn't come to the front."


def write_prompt(task: str, folder: str) -> str:
    """The app on that project, with [task] typed into an empty prompt box. Never sent here."""
    from tools import pilot
    pilot.tell("Opening Claude Code")
    try:
        return _write(task, folder)
    finally:
        pilot.tell("")


def _write(task: str, folder: str) -> str:
    from tools import pilot
    why = desktop(folder)
    if why:
        return why
    name, pilot._halt["why"] = os.path.basename(folder), ""
    pilot.cursor.aware()
    x, box, held = None, None, ""
    for _ in range(16):                             # its controls can take a few seconds to be readable
        x = _app_window()
        if x and _asks_trust(x):
            _waiting.update(how="code", task=task, folder=folder, at=time.time())
            return f"Claude asks whether you trust {name}, sir. That answer is yours. Once you have given it, say \"go ahead\" and I'll type your prompt."
        if x:
            box, held = _box(x, folder)
            if box:
                break
        time.sleep(0.5)
    if not box:
        return f"Claude is open on {name}, sir, but I couldn't find an empty new session to type in."
    if held:
        return f"Claude is open on {name}, sir, but its box already has something in it, so I typed nothing."
    line = re.sub(r"\s*\n\s*", " ", task)            # Enter would send it
    try:
        pilot.tell("Typing your prompt")
        pilot.cursor.ready()
        pilot._show(box, "")
        box[2].SetFocus()
        done = pilot._type(x["hwnd"], line)
    finally:
        pilot.cursor.hide(1.0)
    if done != "ok":
        return pilot._halt["why"] or "I stopped typing, sir."
    time.sleep(0.4)
    if not _same(_box(x, folder)[1], line):
        return f"I typed it into Claude on {name}, sir, but I can't confirm it arrived whole. Please check before sending."
    _waiting.update(how="send", task=line, folder=folder, at=time.time())
    return f"Your prompt is typed into Claude Code on {name}, sir. Press Enter, or say \"send it\"."


def _same(shown: str, typed: str) -> bool:
    # The field gives back at most 400 characters by one route, so a long prompt is compared that far.
    a, b = _norm(shown), _norm(typed)
    return bool(a) and (a == b or (len(shown) >= 390 and b.startswith(a)))


def send() -> str:
    """Press Enter on the prompt typed before, if it is still there, unchanged, and in front."""
    from tools import pilot
    task, folder = _waiting["task"], _waiting["folder"]
    _waiting.clear()
    x = _app_window()
    box, held = _box(x, folder) if x else (None, "")
    if not box or not _same(held, task):
        return "That prompt is no longer in front of me as I typed it, sir, so I sent nothing."
    box[2].SetFocus()
    pilot._keys("enter")
    return "Sent, sir. Claude Code will show its questions in the app; those are yours to answer."


def reply(want) -> str:
    if want[0] == "ask":
        return ask(want[1])
    if want[0] == "open":
        hits = find_project(want[1]) if want[1] else [PROJECTS]
        if len(hits) > 1:
            return "Which one, sir: " + ", ".join(os.path.basename(h) for h in hits[:5]) + "?"
        return desktop(hits[0]) or f"Claude Code is open in the desktop app{' on ' + os.path.basename(hits[0]) if want[1] else ''}, sir."
    if want[0] == "yes":
        task, folder = _waiting["task"], _waiting["folder"]
        if _waiting["how"] == "send":
            return send()
        if not folder:
            return "Which project should that be in, sir?"
        how = _waiting["how"]
        _waiting.clear()
        return write_prompt(task, folder) if how == "code" else open_code(task, folder)
    from tools.filesystem import redact_secrets
    task, where = redact_secrets(want[1])[:2000], want[2]
    hits = find_project(where) if where else []
    _waiting.update(how=want[0], task=task, folder=hits[0] if len(hits) == 1 else "", at=time.time())
    if len(hits) == 1 and want[0] == "code":
        _waiting.clear()
        return write_prompt(task, hits[0])
    if len(hits) == 1:
        return f"I'll open Claude Code in a terminal in {hits[0]} with this prompt: \"{task}\". Shall I, sir?"
    if hits:
        return "Which one, sir: " + ", ".join(os.path.basename(h) for h in hits[:5]) + "?"
    return (f"I can't find a project called {where} on D:, sir. Which one is it?" if where else "Which project should that be in, sir?")
