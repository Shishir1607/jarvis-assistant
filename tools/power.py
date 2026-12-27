# tools/power.py — shut down, restart or sleep the laptop, by voice.
#
# Always asked first, then WAIT seconds in which "cancel" stops it. Windows is never told to force
# programs closed, so one with unsaved work still puts up its own question. (shutdown /t with any
# time above 0 forces them; that is why the waiting is done here and /t is 0.)
import ctypes
import re
import subprocess
import threading
import time

WAIT, YES_FOR = 20, 60
_LEAD = r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:please )?(?:(?:can|could|will) you )?(?:please )?"
_LAP = r"(?:the |my |this )?(?:laptop|computer|pc|system|windows)"
_END = r"(?: (?:now|please|jarvis|sir|for me))*\W*$"
_RX = [
    ("shut down", re.compile(_LEAD + r"(?:(?:shut ?down|power off|power down|switch off|turn off) " + _LAP + r"|(?:shut|power|switch|turn) " + _LAP + r" (?:down|off)|shut ?down)" + _END, re.I)),
    ("restart", re.compile(_LEAD + r"(?:restart|reboot) " + _LAP + _END + r"|" + _LEAD + r"reboot" + _END, re.I)),
    ("sleep", re.compile(_LEAD + r"(?:put " + _LAP + r" to sleep|(?:sleep|suspend) " + _LAP + r"|make " + _LAP + r" sleep)" + _END, re.I)),
]
_YES = re.compile(r"^\W*(?:yes|yeah|yep|sure|ok|okay|go ahead|do it|confirm)(?:\W+(?:jarvis|sir|please|go ahead|do it|shut ?down|restart))*\W*$", re.I)
_NO = re.compile(r"^\W*(?:jarvis\W+)?(?:no|cancel|stop|wait|don'?t|never ?mind|abort)\b.{0,40}$", re.I)
_asked = {"what": "", "at": 0.0}
_going = {"timer": None, "what": ""}
_held = {"at": 0.0}


def wanted(text: str):
    text = (text or "").strip()
    if len(text) > 80 and not counting():
        return None
    # Once it is counting down, anything he says stops it.
    if text and counting():
        _held["at"] = 0.0
        return ("cancel", _going["what"])
    if _asked["what"] and time.time() - _asked["at"] < YES_FOR:
        if _YES.match(text):
            return ("go", _asked["what"])
        if _NO.match(text):
            return ("no", _asked["what"])
    _asked["what"] = ""
    for what, rx in _RX:
        if rx.match(text):
            return ("ask", what)
    return None


def _do(what: str) -> None:
    _going.update(timer=None, what="")
    if what == "sleep":
        ctypes.windll.powrprof.SetSuspendState(False, False, False)
    else:
        subprocess.Popen(["shutdown", "/s" if what == "shut down" else "/r", "/t", "0"], creationflags=subprocess.CREATE_NO_WINDOW)


def halt() -> bool:
    """Stop a countdown (the Stop button does this too). True if there was one."""
    t = _going["timer"]
    _going.update(timer=None, what="")
    if t is not None:
        t.cancel()
    return t is not None


def counting() -> bool:
    """A shut down is on its way, or was just held because he began to speak."""
    return _going["timer"] is not None or time.time() - _held["at"] < YES_FOR


def hold() -> None:
    """He has started to speak during the countdown: stop it now, before his words are even understood."""
    if halt():
        _held["at"] = time.time()


def reply(want) -> str:
    how, what = want
    if how == "ask":
        _asked.update(what=what, at=time.time())
        warn = "" if what == "sleep" else " Save your work first; anything unsaved could be lost."
        return f"{'Put the laptop to sleep' if what == 'sleep' else what.capitalize() + ' the laptop'}, sir?{warn} Say yes to go ahead."
    if how == "no":
        _asked["what"] = ""
        return "Left as it is, sir."
    if how == "cancel":
        halt()
        return "Cancelled, sir. The laptop stays on. Ask again if you did want it off."
    _asked["what"] = ""
    halt()
    t = threading.Timer(WAIT, _do, args=[what])
    t.daemon = True
    _going.update(timer=t, what=what)
    t.start()
    doing = {"shut down": "Shutting down", "restart": "Restarting", "sleep": "Going to sleep"}[what]
    return f"{doing} in {WAIT} seconds, sir. Say anything at all to stop it."
