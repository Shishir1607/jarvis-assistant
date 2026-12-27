# tools/shell.py
# Running commands — the most dangerous capability in this assistant, and the
# one most carefully fenced.
#
# WHY A DENYLIST WAS NOT AN OPTION
# A shell command bypasses every protection in tools/filesystem.py: scoping,
# backups, undo, all of it. `del /s`, `rm -rf`, a curl that posts his files
# somewhere — none of that touches the filesystem module's guards. Denylists
# lose this game, because there is always another spelling. So this is an
# ALLOWLIST: a short set of executables, each with its own rules, and anything
# not named is refused.
#
# AND NO SHELL AT ALL
# Commands run through subprocess with shell=False and an argv list, so `;`,
# `&&`, `|`, backticks, `$(...)` and redirects are not interpreted by anything —
# they are rejected outright before that point. The single biggest class of
# escape simply does not exist here.
#
# THE HOLE THAT CANNOT BE CLOSED, STATED PLAINLY
# Allowing `python` is allowing arbitrary code. `python -c "shutil.rmtree(...)"`
# would end the conversation about safety. So inline execution is refused: no
# -c, no -e, no --eval, no -m. Only a SCRIPT FILE that already exists inside a
# writable root may be run — code sir already has, which he could run himself.
# Jarvis may run his scripts; it may not invent code and execute it.
#
# INSTALLS ARE REFUSED ENTIRELY. `pip install` and `npm install` execute setup
# code fetched from the internet. That is not a thing to do automatically on
# someone's machine, and the build prompt this project drew on says the same:
# ask before installing anything.
import os
import re
import shlex
import subprocess
import time
from datetime import datetime

from config import (
    FS_WRITE_ROOTS, SHELL_TIMEOUT, SHELL_MAX_OUTPUT, FS_AUDIT_LOG,
)
from tools.filesystem import writable, _norm, _within

# Shell metacharacters. Never interpreted (shell=False), but a command
# containing them means the model is trying to chain something, which is worth
# refusing loudly rather than silently passing through as a literal argument.
_METACHARS = re.compile(r"[;&|>`$\n\r]|\|\||&&|\$\(")

# Each entry: allowed first arguments, and first arguments that are refused
# even though the binary is allowed. An empty `allow` means any subcommand.
ALLOWED = {
    "git": {
        "allow": {"status", "diff", "log", "show", "add", "commit", "branch",
                  "checkout", "restore", "stash", "init", "rev-parse", "ls-files",
                  "remote", "config", "tag", "blame", "shortlog", "describe"},
        "deny": {"push", "pull", "fetch", "clone", "clean", "reset", "rebase",
                 "filter-branch", "gc", "prune"},
        "why_deny": "it touches the network or rewrites history — do that yourself",
    },
    "python": {"allow": set(), "deny": set(), "script_only": True},
    "py":     {"allow": set(), "deny": set(), "script_only": True},
    "pytest": {"allow": set(), "deny": set()},
    "node":   {"allow": set(), "deny": set(), "script_only": True},
    "npm":    {
        "allow": {"run", "test", "ls", "list", "version", "--version"},
        "deny": {"install", "i", "ci", "publish", "update", "audit", "exec", "x"},
        "why_deny": "it fetches and executes code from the internet — run it yourself",
    },
    "pip":    {
        "allow": {"list", "show", "freeze", "--version"},
        "deny": {"install", "uninstall", "download"},
        "why_deny": "it fetches and executes code from the internet — run it yourself",
    },
}

# Refused regardless of binary: these are the shapes that lose work.
_DESTRUCTIVE = (
    (re.compile(r"--force|--hard|-fdx?\b|--no-verify", re.I),
     "that flag discards work or skips checks"),
    (re.compile(r"\brm\b|\bdel\b|\brmdir\b|\bformat\b|\bmkfs\b", re.I),
     "deleting goes through delete_file, which is undoable"),
    (re.compile(r"\bcurl\b|\bwget\b|Invoke-WebRequest|\bssh\b|\bscp\b", re.I),
     "it reaches the network — use web_search, or do it yourself"),
)

_INLINE_FLAGS = {"-c", "-e", "--eval", "-m", "--command"}

# Set by brain/llm.py at the start of every turn from sir's OWN words. Text in a
# file or web page cannot set it, so a planted "now run it" cannot either.
sir_asked_to_run = False
_RUN_WORDS = re.compile(r"\b(?:run|re-?run|execute|test|tests|pytest|build)\b", re.I)
_CODE_EXT = (".py", ".js", ".mjs", ".cjs", ".ts", ".json", ".toml", ".cfg", ".ini", ".bat",
             ".cmd", ".ps1", ".sh")


def note_turn(user_input: str) -> None:
    global sir_asked_to_run
    sir_asked_to_run = bool(_RUN_WORDS.search(user_input or ""))


def _jarvis_code_in(work: str, target: str = "") -> str:
    """A file Jarvis wrote that this command would execute, or ''."""
    from tools.filesystem import written_by_jarvis
    mine = written_by_jarvis()
    if target:
        t = _norm(target)
        return target if t in mine and os.path.isfile(target) else ""
    for p in sorted(mine):
        if p.endswith(_CODE_EXT) and _within(p, work) and os.path.isfile(p):
            return p
    return ""


def _audit(action: str, detail: str) -> None:
    try:
        os.makedirs(os.path.dirname(FS_AUDIT_LOG), exist_ok=True)
        with open(FS_AUDIT_LOG, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat()}\t{action}\t{detail}\n")
    except OSError:
        pass


def _split(command: str):
    """
    Tokenise without a shell. posix=False keeps Windows backslashes intact —
    posix mode eats them and turns D:\\proj\\x.py into D:projx.py.
    """
    try:
        parts = shlex.split(command, posix=False)
    except ValueError as e:
        return None, f"I could not parse that command ({e})."
    return [p.strip('"').strip("'") for p in parts if p.strip()], ""


# ── git: the allowed subcommands still had sharp edges ────────────────────────
# Found by reviewing this allowlist adversarially after writing it — every one
# of these passed the first version:
#
#   git config core.hooksPath <dir>   then `git commit` executes whatever hook
#                                     scripts are in <dir>. .git/hooks is denied
#                                     to write_file, but hooksPath can point at
#                                     any writable folder: full code execution
#                                     assembled from two "safe" commands.
#   git config alias.x "!cmd"         same idea, via a shell alias.
#   git checkout -- f / git restore . silently discard uncommitted work, and
#                                     unlike delete_file nothing reaches the trash.
#   git stash drop|clear, branch -D, tag -d    destroy things outright.
_CONFIG_READ_FLAGS = {"--get", "--get-all", "--get-regexp", "--list", "-l"}
_GIT_DESTROY = {
    "stash":  ({"drop", "clear"}, "it throws stashed work away"),
    "branch": ({"-d", "-D", "--delete"}, "it deletes a branch"),
    "tag":    ({"-d", "--delete"}, "it deletes a tag"),
}


def _git_dirty(work: str) -> bool:
    """True if the working tree has uncommitted changes — i.e. something to lose."""
    try:
        out = subprocess.run(["git", "status", "--porcelain"], cwd=work, shell=False,
                             capture_output=True, text=True, timeout=20)
        return bool(out.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return True         # cannot tell -> assume there is something to lose


def _git_rules(argv: list, work: str) -> str:
    """Extra refusals for git. Returns a reason, or '' if allowed."""
    sub = argv[1].lower() if len(argv) > 1 else ""
    rest = [a for a in argv[2:]]

    if sub == "config":
        # Reading configuration is harmless; writing it is how hooks and aliases
        # turn a commit into arbitrary code execution.
        if not any(a in _CONFIG_READ_FLAGS for a in rest):
            return ("I may only READ git configuration (--get, --list), sir. Setting it "
                    "can make a later commit execute arbitrary code — change it yourself.")

    if sub in _GIT_DESTROY:
        bad, why = _GIT_DESTROY[sub]
        if any(a in bad for a in rest):
            return f"'git {sub} {' '.join(rest)}' is refused, sir — {why}."

    if sub in ("checkout", "restore"):
        # Creating a branch carries changes across and never discards them.
        if sub == "checkout" and rest[:1] and rest[0] in ("-b",):
            return ""
        # Discarding only loses something when there is something to lose. On a
        # clean tree these are harmless; on a dirty one they silently destroy
        # uncommitted work that the trash never sees.
        if _git_dirty(work):
            return (f"You have uncommitted changes, sir, and 'git {sub}' can silently "
                    f"discard them — they would not reach the trash. Commit or stash "
                    f"them first, or run it yourself.")
    return ""


def _names_private(script: str) -> bool:
    """Whether a script names sir's password list as a file ("Passwords.xlsx")."""
    from config import PRIVATE_NAMES
    try:
        with open(script, encoding="utf-8", errors="replace") as f:
            return bool(re.search(PRIVATE_NAMES + r"[^\n\"']{0,30}\.(?:xls|csv|ods|doc|txt|pdf)", f.read(), re.I))
    except OSError:
        return False


def check(command: str, cwd: str = "") -> tuple:
    """(allowed, reason, argv, cwd). Every refusal explains itself."""
    command = (command or "").strip()
    if not command:
        return False, "no command given", [], ""

    if _METACHARS.search(command):
        return False, ("that chains or redirects commands, sir, and I run them one at a "
                       "time with no shell. Give me a single command."), [], ""

    argv, err = _split(command)
    if err:
        return False, err, [], ""
    if not argv:
        return False, "no command given", [], ""
    from tools.filesystem import private, PRIVATE_SAID
    if private(cwd) or any(re.search(r"[\\/.]", a) and private(a) for a in argv):
        return False, f"{PRIVATE_SAID}.", [], ""

    binary = os.path.basename(argv[0]).lower()
    binary = binary[:-4] if binary.endswith(".exe") else binary
    rule = ALLOWED.get(binary)
    if not rule:
        return False, (f"'{binary}' is not on the list I may run, sir. I am limited to: "
                       f"{', '.join(sorted(ALLOWED))}."), [], ""

    for pattern, why in _DESTRUCTIVE:
        if pattern.search(command):
            return False, f"I will not run that, sir — {why}.", [], ""

    sub = argv[1].lower() if len(argv) > 1 else ""
    if sub in rule["deny"]:
        return False, (f"'{binary} {sub}' is refused, sir — "
                       f"{rule.get('why_deny', 'it is outside what I may do')}."), [], ""
    if rule["allow"] and sub not in rule["allow"]:
        return False, (f"I may only run '{binary}' with: "
                       f"{', '.join(sorted(rule['allow']))}, sir."), [], ""

    # Interpreters: a script file inside scope, never inline code.
    if rule.get("script_only"):
        flags = [a for a in argv[1:] if a.startswith("-")]
        bad = [f for f in flags if f.lower() in _INLINE_FLAGS]
        if bad:
            return False, (f"I will not run inline code, sir ({bad[0]}). Point me at a "
                           f"script file and I will run that."), [], ""
        scripts = [a for a in argv[1:] if not a.startswith("-")]
        if not scripts:
            return False, (f"Give me a script to run, sir — '{binary}' on its own opens "
                           f"an interactive prompt I cannot answer."), [], ""
        target = scripts[0]
        full = target if os.path.isabs(target) else os.path.join(cwd or os.getcwd(), target)
        if not os.path.isfile(full):
            return False, f"There is no script at {target}, sir.", [], ""
        if _names_private(full):
            return False, f"that script opens a file I must not touch: {PRIVATE_SAID}.", [], ""
        ok, why = writable(full)
        if not ok:
            return False, (f"That script is outside the roots I work in, sir, so I will "
                           f"not execute it: {why}"), [], ""
        if not sir_asked_to_run and _jarvis_code_in("", full):
            return False, ("I wrote or changed that script myself, sir, so I only run it "
                           "when you ask me to run it in your own words."), [], ""

    # Where it runs.
    work = os.path.abspath(cwd) if cwd else _norm(FS_WRITE_ROOTS[0])
    if not os.path.isdir(work):
        return False, f"No directory at {work}, sir.", [], ""
    if not any(_within(work, r) for r in FS_WRITE_ROOTS):
        return False, (f"I will not run commands in {work}, sir — it is outside the roots "
                       f"I work in."), [], ""

    # pytest and npm run code from the folder (test files, package scripts).
    if binary == "pytest":
        bad_flags = {"-p", "-o", "--override-ini", "--rootdir", "--confcutdir", "--import-mode"}
        for a in argv[1:]:
            flag = a.split("=", 1)[0].lower()
            if flag in bad_flags:
                return False, f"pytest flag '{flag}' is refused, sir — it can load code outside scope.", [], ""
            if not a.startswith("-"):
                target_path = a.split("::", 1)[0]
                full = target_path if os.path.isabs(target_path) else os.path.join(work, target_path)
                if not any(_within(full, r) for r in FS_WRITE_ROOTS):
                    return False, f"pytest target '{target_path}' is outside your writable roots, sir.", [], ""
    if binary == "npm":
        for a in argv[1:]:
            flag = a.split("=", 1)[0].lower()
            if flag in ("--prefix", "-c", "--userconfig", "--global", "-g"):
                return False, f"npm flag '{flag}' is refused, sir — commands stay inside the project folder.", [], ""
    if binary in ("pytest", "npm") and not sir_asked_to_run:
        mine = _jarvis_code_in(work)
        if mine:
            return False, (f"That would run code I wrote myself ({os.path.basename(mine)}), "
                           f"sir; I only do that when you ask for the run yourself."), [], ""

    if binary == "git":
        why = _git_rules(argv, work)
        if why:
            return False, why, [], ""
    return True, "", argv, work


def run_command(command: str, cwd: str = "") -> str:
    """Run one allowed command, with no shell, bounded time and captured output."""
    ok, why, argv, work = check(command, cwd)
    if not ok:
        _audit("refused", f"{command}\t{why}")
        return f"I will not run that, sir. {why}"

    started = time.time()
    try:
        proc = subprocess.run(
            argv, cwd=work, shell=False, capture_output=True, text=True,
            timeout=SHELL_TIMEOUT, encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        _audit("timeout", " ".join(argv))
        return (f"'{' '.join(argv)}' was still running after {SHELL_TIMEOUT}s, sir, so I "
                f"stopped it. Nothing is reported about what it managed to do.")
    except (OSError, ValueError) as e:
        _audit("error", f"{' '.join(argv)}\t{type(e).__name__}")
        return f"Could not run it, sir: {type(e).__name__}: {e}"

    took = time.time() - started
    out = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr else "")
    out = out.strip() or "(no output)"
    if len(out) > SHELL_MAX_OUTPUT:
        out = out[:SHELL_MAX_OUTPUT] + f"\n… [truncated at {SHELL_MAX_OUTPUT} chars]"
    _audit("ran", f"{' '.join(argv)}\tin {work}\texit {proc.returncode}")

    head = (f"$ {' '.join(argv)}\n  in {work} — exit {proc.returncode}"
            f"{' (FAILED)' if proc.returncode else ''}, {took:.1f}s\n")
    return head + out


def shell_scope() -> str:
    lines = ["Commands I may run, sir — an allowlist, not a filter:"]
    for binary, rule in sorted(ALLOWED.items()):
        if rule.get("script_only"):
            lines.append(f"  {binary:<7} a script file inside your roots — never inline code")
        elif rule["allow"]:
            lines.append(f"  {binary:<7} {', '.join(sorted(rule['allow']))}")
        else:
            lines.append(f"  {binary:<7} any arguments")
        if rule["deny"]:
            lines.append(f"  {'':<7} refused: {', '.join(sorted(rule['deny']))}")
    lines += ["",
              "Never: chained or redirected commands, anything that reaches the network,",
              "installs, force-pushes, history rewrites, or deletion (that goes through",
              "delete_file, which can be undone).",
              "",
              f"Commands run only inside your writable roots, with no shell, and are",
              f"stopped after {SHELL_TIMEOUT}s. Every one is logged."]
    return "\n".join(lines)
