# tools/tidy.py — "clean up the temporary files", "stop Spotify starting with Windows". Both wait for his yes.
#
# Adapted from Open Ultron's pc_control.py (Apache 2.0, Copyright 2026 Nitish, github.com/codeWithNitish01/OpenUltron).
# What differs here: only his own temporary folder, never Windows' one; files must be three days old; links out of
# the folder are never followed; and what is said afterwards is what was really freed, or really switched.
import os
import re
import tempfile
import time

OLD = 3 * 86400
YES_FOR = 90
_LEAD = r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:please )?(?:(?:can|could|will) you )?(?:please )?"
_END = r"(?: (?:on|from|in|of) (?:my|the|this) (?:laptop|computer|pc|system))?(?: please| now| for me| jarvis| sir)*\W*$"
_CLEAN = re.compile(_LEAD + r"(?:(?:clean(?: up)?|clear(?: out)?|delete|remove|empty|get rid of) (?:all )?(?:the |my |old )*(?:temp|temporary|junk)(?: files?| folder)?(?: up)?|free(?: up)? (?:some |disk |storage )*space)" + _END, re.I)
_STARTS = r"(?:from )?(?:start|starting|opening|open|running|run|launching|launch)(?:ing)?(?: up)?(?: automatically| by itself)?(?: (?:with windows|at startup|on startup|at start-?up|when (?:i|the laptop|windows|my laptop) (?:start|turn|boot)s?(?: on| up)?(?: the laptop| my laptop)?))"
_SWITCH = [(False, re.compile(_LEAD + r"(?:stop|prevent|don'?t let|do not let|keep) (?P<app>[\w .+-]{2,30}?) " + _STARTS + _END, re.I)),
           (False, re.compile(_LEAD + r"(?:disable|turn off|switch off|remove) (?P<app>[\w .+-]{2,30}?) (?:at|on|from|in) (?:the |my )?start-?up(?: apps?| list)?" + _END, re.I)),
           (True, re.compile(_LEAD + r"(?:let|make|allow|have) (?P<app>[\w .+-]{2,30}?) (?:to )?" + _STARTS + _END, re.I)),
           (True, re.compile(_LEAD + r"(?:enable|turn on|switch on|add) (?P<app>[\w .+-]{2,30}?) (?:at|on|to|in) (?:the |my )?start-?up(?: apps?| list)?" + _END, re.I))]
_YES = re.compile(r"^\W*(?:yes|yeah|yep|yup|sure|ok|okay|go ahead|do it|confirm)(?:\W+(?:jarvis|sir|please|go ahead|do it))*\W*$", re.I)
_NO = re.compile(r"^\W*(?:no|nope|nah|don'?t|do not|leave (?:it|them)|cancel|not now|never ?mind)(?:\W+(?:jarvis|sir|thanks|thank you|do (?:it|that)|leave (?:it|them)))*\W*$", re.I)
COUNT_FOR = 4               # seconds of counting before he is asked; the disk can be slow
_waiting = {"what": None, "at": 0.0}


def wanted(text: str):
    text = (text or "").strip()
    held, at = _waiting["what"], _waiting["at"]
    _waiting["what"] = None                              # anything but a yes takes the question back
    if held and time.time() - at < YES_FOR and _YES.match(text):
        return ("go", held)
    if held and time.time() - at < YES_FOR and _NO.match(text):
        return ("no",)
    if len(text) > 120:
        return None
    if _CLEAN.match(text):
        return ("clean",)
    for on, rx in _SWITCH:
        m = rx.match(text)
        if m and not re.match(r"(?:it|that|this|them|you|yourself)$", m["app"], re.I):
            return ("switch", m["app"].strip(), on)
    return None


def _folder() -> str:
    return tempfile.gettempdir()


def _old_files():
    """Files in his own temporary folder that nothing has touched for three days."""
    top, before = _folder(), time.time() - OLD
    for root, dirs, files in os.walk(top):
        dirs[:] = [d for d in dirs if not d.startswith(".") and not os.path.islink(os.path.join(root, d)) and not os.path.isjunction(os.path.join(root, d))]
        for name in files:
            path = os.path.join(root, name)
            try:
                s = os.lstat(path)
                if not os.path.islink(path) and max(s.st_mtime, s.st_ctime) < before:
                    yield path, s.st_size
            except OSError:
                continue


def _size(n: int) -> str:
    return f"{n / 2**30:.1f} GB" if n >= 2**30 else f"{max(1, round(n / 2**20))} MB"


def _clean() -> str:
    freed = gone = 0
    for path, size in _old_files():
        try:
            os.remove(path)
            freed, gone = freed + size, gone + 1
        except OSError:                                  # in use: left alone
            continue
    return f"Done, sir. {gone:,} old temporary files are gone, which freed {_size(freed)}." if gone else "Windows was using all of them, sir, so nothing was removed."


def _same(a: str) -> str:
    return re.sub(r"[^a-z0-9]", "", a.lower())


def reply(want) -> str:
    if want[0] == "clean":
        found, began, more = [], time.time(), ""
        for _, s in _old_files():
            found.append(s)
            if time.time() - began > COUNT_FOR:
                more = "at least "
                break
        if sum(found) < 2**20:
            return "There is next to nothing old in your temporary folder, sir, so it can stay as it is."
        _waiting.update(what=("clean",), at=time.time())
        return f"I can delete {more}{len(found):,} temporary files nothing has used for three days, {_size(sum(found))} in all, sir. They can't be brought back. Shall I?"
    if want[0] == "no":
        return "Left as it is, sir."
    if want[0] == "switch":
        from tools import laptop
        _, app, on = want
        key = _same(app)
        row = next((r for r in laptop.startup_rows() if key and (_same(r["name"]) == key or len(key) > 3 and key in _same(r["name"]))), None)
        if not row:
            return f"I don't see {app} in the startup list, sir. Ask \"what are my startup apps\" to hear it. Store apps have their own switch in Settings, under Startup."
        if row["on"] == on:
            return f"{row['name']} {'already starts' if on else 'does not start'} with Windows, sir."
        if row["all"]:
            return f"{row['name']} is set for every user of this laptop, sir, so Windows wants an administrator for that. Task Manager's Startup page has the switch."
        _waiting.update(what=("switch", row["id"], row["name"], on), at=time.time())
        return f"{'Let' if on else 'Stop'} {row['name']} {'start' if on else 'starting'} with Windows, sir? Say yes to go ahead."
    held = want[1]
    if held[0] == "clean":
        return _clean()
    from tools import laptop
    _, ident, name, on = held
    return (f"Done, sir. {name} will {'start' if on else 'no longer start'} with Windows." if laptop.set_startup(ident, on)
            else f"Windows wouldn't change that one, sir; {name} is as it was.")
