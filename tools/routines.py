# tools/routines.py — "whenever I say cinema time, set the volume to 35, open YouTube and make the
# lights follow my screen": kept on the laptop, and done in code, step by step.
#
# Each step here is one of the things Jarvis already does in code, and the answer is made of what
# each one reported.
import json
import re
from pathlib import Path

_FILE = Path(__file__).resolve().parent.parent / "data" / "routines.json"
MOST, STEPS = 30, 8
_LEAD = r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:please )?(?:(?:can|could|will) you )?(?:please )?"
_WHEN = re.compile(_LEAD + r"(?:when|whenever|if|every ?time) i say\W+(?P<rest>.{4,400})$", re.I | re.S)
_AFTER = re.compile(_LEAD + r"(?:i want you to |i'd like you to )?(?:do|start|run|use) (?:all )?(?:this|that|it|these|those|the same)(?: things)? (?:when|whenever|if|every ?time) i say\W+(?P<say>.{2,40}?)\W*$", re.I)
_DROP = re.compile(_LEAD + r"(?:forget|delete|remove) (?:the |my )?(?P<say>.{2,40}?) routine\W*$", re.I)
_LIST = re.compile(_LEAD + r"(?:what are|list|show me|tell me|what)(?: all)?(?: my| the)?(?: laptop(?:'s)?)? routines(?: do i have)?(?: on the laptop)?\W*$", re.I)
_CUT = re.compile(r"\s*(?:[,;:]|\.(?=\s|$)|\band then\b|\bthen\b|\band\b)\s*", re.I)
_VERB = re.compile(r"\b(?=(?:open|close|turn|switch|set|make|change|start|play|pause|resume|follow|volume|brightness|mute|unmute|lock)\b)", re.I)
_FILL = [re.compile(r"^(?:(?:also|please|you should|you must|i want you to|i'd like you to|it should|just|to|so)\s+)+", re.I),
         re.compile(r"\s*\b(?:if|when|as long as) (?:it|the laptop|my laptop)(?:'s| is)? (?:connected|on|there|awake|available)\b", re.I),
         re.compile(r"\s*\b(?:in|on|of) (?:my|the|this) (?:laptop|computer|pc)\b", re.I), re.compile(r"^\W+|[\s.!?\"”]+$")]
_START = re.compile(r"^(?:start|run|do|set|begin|play|activate|it's|its|it is)\s+(?:the |my )?", re.I)


def key(text: str) -> str:
    text = re.sub(r"^\W*(?:(?:hey|ok|okay)\W+)?(?:jarvis\W+)?(?:please )?", "", (text or "").lower())
    return re.sub(r"\s+", " ", re.sub(r"[^\w' ]+", " ", text)).strip().removesuffix(" please").removesuffix(" routine")


def load() -> dict:
    try:
        d = json.loads(_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d: dict) -> None:
    _FILE.parent.mkdir(exist_ok=True)
    _FILE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def _clean(step: str) -> str:
    for rx in _FILL:
        step = rx.sub("", step).strip()
    return step


def _which(step: str):
    """(kind, what) for one step he could also have said by itself, or None. Nothing is done here."""
    from brain import fastpath
    from tools import controls, music, player, wled
    if not step or len(step) > 80:
        return None
    for kind, how in (("light", wled.wanted), ("controls", controls.wanted), ("player", player.wanted), ("music", music.wanted)):
        got = how(step)
        if got:
            return None if got[0] == "lock" else (kind, got)
    m = fastpath._OPEN.match(step)
    if m and len(m[1].split()) <= 4 and not fastpath._NOT_A_LAUNCH.search(m[1]):
        return ("open", step)
    m = fastpath._CLOSE.match(step)
    if m and len(m[1].split()) <= 7 and not fastpath._NOT_A_CLOSE.search(m[1]):
        return ("close", step)
    return None


def _split(text: str, ok) -> list | None:
    """[text] as steps that are all [ok]; he does not always pause between them. None when one is not."""
    def pieces(chunk):
        chunk = _clean(chunk)
        if ok(chunk):
            return [chunk]
        for at in reversed([m.start() for m in _VERB.finditer(chunk) if m.start() > 0]):
            if ok(_clean(chunk[:at])):
                rest = pieces(chunk[at:])
                if rest:
                    return [_clean(chunk[:at])] + rest
        return None
    out = []
    for chunk in _CUT.split(text):
        if not _clean(chunk):
            continue
        got = pieces(chunk)
        if not got:
            return None
        out += got
    return _once(out) if out and len(out) <= STEPS else None


def _once(steps: list) -> list:
    out: dict = {}
    for s in steps:
        out.setdefault(s.lower(), s)
    return list(out.values())


def _named(step: str, have: dict) -> str:
    k = key(step)
    return k if k in have else next((x for x in [key(_START.sub("", k))] if x in have), "")


def _make(rest: str):
    """The phrase, then the steps. With no pause between them, the phrase is the fewest words that leave
    only things he can do."""
    words = rest.split()
    for n in range(1, min(6, len(words) - 1) + 1):
        say, after = " ".join(words[:n]).strip(" ,.;:\"“”"), " ".join(words[n:])
        steps = _split(after, _which)
        if steps:
            return ("taken", say, []) if _which(say) or len(key(say)) < 3 else ("make", say, steps)
    say, comma, after = rest.partition(",")
    if comma and len(say.split()) <= 6:
        parts = [_clean(p) for p in _CUT.split(after) if _clean(p)]
        bad = [p for p in parts if not _split(p, _which)]
        if bad and len(bad) < len(parts):
            return ("bad", say.strip(), bad)
    return None


def wanted(text: str, history: list | None = None):
    text = (text or "").strip()
    if not text or len(text) > 450:
        return None
    m = _AFTER.match(text)
    if m:                                    # "I want you to do this when I say party time": what he just described
        for h in reversed((history or [])[-6:]):
            w = _WHEN.match(str(h.get("content", ""))) if h.get("role") == "user" else None
            made = _make(w["rest"]) if w else None
            if made and made[0] == "make":
                return ("make", m["say"], made[2])
        return ("what", m["say"], [])
    m = _WHEN.match(text)
    if m:
        return _make(m["rest"])
    if _LIST.match(text):
        return ("list", "", [])
    have = load()
    m = _DROP.match(text)
    if m:
        return ("drop", m["say"], [])
    if not have or len(text) > 160:
        return None
    k = key(text)
    m = re.match(r"(?:stop|end|finish|cancel|turn off) (?:the |my )?(.+)$", k)
    if m and m[1] in have:
        return ("stop", m[1], have[m[1]]["steps"])
    name = _named(text, have)
    if name:
        return ("run", name, have[name]["steps"])
    if any(n in k for n in have):            # "close YouTube Music and then party time"
        steps = _split(text, lambda s: _named(s, have) or _which(s))
        if steps:
            flat = []
            for s in steps:
                flat += have[_named(s, have)]["steps"] if _named(s, have) else [s]
            return ("run", k, _once(flat))
    return None


def _do(step: str) -> str:
    from brain import fastpath
    from tools import controls, music, player, wled
    kind, got = _which(step) or ("", None)
    try:
        if kind == "light":
            return wled.reply(*got)
        if kind == "controls":
            return controls.reply(got)
        if kind == "player":
            return player.reply(got, None) or f"I couldn't do this one: {step}."
        if kind == "music":
            return music.reply(*got)
        if kind:
            said = fastpath.handle(step)
            return said[0] if said else f"I couldn't do this one: {step}."
    except Exception as e:
        print(f"[Jarvis] routine: {step!r} {type(e).__name__}: {e}")
    return f"I couldn't do this one: {step}."


def live(steps: list):
    """Each step's result as it happens: starting the music lights takes half a minute, too long to say nothing."""
    from tools.activity import record
    from tools import pointer
    for i, s in enumerate(steps):
        kind = (_which(s) or ("",))[0]
        pointer.doing({"controls": "controls", "player": "music_control"}.get(kind, ""))
        r = _do(s)
        try:
            record("routine", {"step": s}, r)
        except Exception:
            pass
        # One "sir" is enough for the whole of it.
        yield r if i == len(steps) - 1 else re.sub(r",? sir(?=[.,?!])", "", r).strip() + " "


def _run(steps: list) -> str:
    return "".join(live(steps))


def reply(want) -> str:
    how, say, steps = want
    if how == "run":
        return _run(steps)
    have = load()
    if how == "list":
        return ("Your routines on the laptop, sir. " + " ".join(f"\"{r['say']}\": {', '.join(r['steps'])}." for r in have.values()) if have
                else "There are no routines on the laptop yet, sir. Try: when I say movie time, volume 25 and open Netflix.")
    if how == "drop":
        if have.pop(key(say), None) is None:
            return f"I have no routine called {say}, sir."
        _save(have)
        return f"The {say} routine is gone, sir."
    if how == "stop":
        kinds = [_which(s) for s in steps]
        undo = (["stop following the music"] if any(k and k[0] == "light" and k[1][0] in ("music", "video") for k in kinds) else [])
        from tools import player
        out = [_do(s) for s in undo]
        if any(k and k[0] in ("open", "music", "player") for k in kinds):
            was = player.reply("pause", None) or ""
            if not re.search(r"already paused|nothing is playing", was, re.I) or not out:
                out.append(was or "Nothing was playing, sir.")
        return " ".join(out) or "There is nothing in that routine to stop, sir."
    if how == "taken":
        return f"\"{say}\" already means something to me, sir. Please choose another phrase."
    if how == "what":
        return f"Tell me the steps with it, sir, like: when I say {say}, volume 25 and open YouTube."
    if how == "bad":
        return f"I can't put this in a routine, sir: {'; '.join(steps)}. It can open and close things, play music, and set the volume, brightness and lights."
    if len(have) >= MOST and key(say) not in have:
        return "That is thirty routines already, sir. Forget one first."
    have[key(say)] = {"say": key(say), "steps": steps}
    _save(have)
    return f"Saved, sir. Say \"{key(say)}\" and I will: {', '.join(steps)}."
