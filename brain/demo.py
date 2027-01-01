# brain/demo.py:
#
# Jarvis introduces himself and gives the guests a line to say. They say it (or anything else, or "no" to skip
# it), he does it for real, tells them where to look, and gives the next line. The show itself is all code: only
# a question that needs a model uses one. Nothing private is read out and nothing guests say is remembered.
import re
from config import OWNER
import threading
import time
from difflib import SequenceMatcher

IDLE = 15 * 60            # left alone this long, the show is over
PEOPLE = (r"(?:my |our |the |some |these |all )?(?:[a-z]+ (?:and|or|&) (?:my )?)?(?:friends?|family|parents?|mom|mum|dad|mother|father|"
          r"brothers?|sisters?|cousins?|relatives?|guests?|people|everyone|everybody|classmates?|roommates?|juniors?|seniors?|"
          r"colleagues?|teachers?|professors?|grand(?:ma|pa|parents)|uncle|aunt(?:y|ie)?|kids?)")
_LEAD = r"^\W*(?:(?:hey|ok|okay|so|now|and|jarvis)[ ,]+)*"
_START = re.compile(
    _LEAD + r"(?!(?:how|what|why|when|should|don'?t|never|did|do not)\b).*?(?:"
    r"\bshow(?:ing)? (?:(?:you|it|this|jarvis|him|yourself) )?off\b(?: (?:mode|now|a (?:bit|little)|your (?:skills|abilities|features|powers)|what you can do))*"
    r"(?: (?:to|in front of|for|with|before) " + PEOPLE + r"\b.*)?\W*$"
    r"|\blet me show(?: (?:you|this|it|jarvis))?(?: to)?(?: " + PEOPLE + r")?(?: (?:you|what you can do|how you work))?\W*$"
    r"|\bshow (?:you|jarvis|yourself|this|it) to " + PEOPLE + r"\b.*$"
    r"|\bshow " + PEOPLE + r" what you can do\W*$|\b(?:impress|introduce yourself to|say (?:hi|hello) to) " + PEOPLE + r"\W*$"
    r"|\b(?:start|run|do|give|begin)\b.{0,15}\b(?:demo|demonstration|show)\W*$|^\W*demo(?: mode)?\W*$)", re.I)
_STOP = re.compile(_LEAD + r"(?:(?:stop|end|finish|exit|quit|close|cancel)(?: (?:the|this|your))? (?:demo(?: mode)?|show(?:ing off)?|presentation|demonstration)"
                           r"|stop showing off|(?:that'?s|that is|that will be) (?:all|enough|it)(?: for (?:now|today))?|we(?:'re| are) done|(?:the )?show(?: is|'s) over)\W*$", re.I)
_NO = re.compile(r"(?=.*(?:\b(?:no|nope|nah|skip|pass|next|something|another|different|later|not)\b|n[o']?t\b))" + _LEAD + r"(?:(?:no|nope|nah)\b[ ,.!]*)?(?:(?:thanks|thank you|please)[ ,.]*)?(?:(?:i|we|they|he|she) (?:do ?n[o']?t|does ?n[o']?t|would ?n[o']?t) (?:want|like|feel like).*"
                         r"|(?:skip|pass|next)(?: (?:it|this|that|one|this one|that one|the|prompt|please))*|(?:give (?:me|us) )?(?:something else|another one|a different one|not (?:this|that)(?: one)?)|maybe later|not now)?\W*$", re.I)
_YES = re.compile(_LEAD + r"(?:yes|yeah|yep|sure|ok|okay|alright|go ahead|do it|do that|let'?s (?:do it|go|try it|see)|please do|go on|continue|ready|start)(?:[ ,]+(?:please|jarvis|go ahead|do it|sure|then))*\W*$", re.I)
_FAILED = re.compile(r"\b(?:isn'?t in range|isn'?t answering|couldn'?t|could not|can'?t|unable|having trouble|sorry|nothing is playing|i stopped|didn'?t take)\b", re.I)
_PRIVATE = re.compile(r"\b(?:e-?mails?|inbox|gmail|passwords?|bank|my (?:files?|documents?|reminders?|notes?|messages?|resume|address|number)|reminders|"
                      r"(?:about|know about) (?:me|" + re.escape(OWNER) + r")|chat history|what did (?:i|he|we|" + re.escape(OWNER) + r"))\b", re.I)
# Tools that could show his guests something of his, or keep something they said as if he had said it.
PRIVATE_TOOLS = {"remember_about_me", "forget_about_me", "recall_about_me", "check_inbox", "list_email_drafts", "read_email_draft",
                 "draft_email", "revise_email_draft", "search_brain", "read_file", "list_dir", "find_on_laptop", "summarize_folder",
                 "check_reminders", "activity_log", "analyse_screen", "run_command", "write_file", "edit_file", "delete_file",
                 "move_file", "undo_file_change"}
CLOSED = "[Not in front of his guests: this is private to sir. Say so lightly in one short sentence and offer nothing else.]"

# (what to say, where to look once it is done, what it needs)
STEPS = [
    ("Turn the lights blue", "Look at the LED strip.", "lights"),
    ("Tell me a joke", "", ""),
    ("What's the weather in Mumbai?", "Measured just now, not guessed.", ""),
    ("What's the latest tech news?", "The full list is on the screen.", ""),
    ("Search the web for the Eiffel Tower", "Google's results are open on the laptop screen.", ""),
    ("Open the Wikipedia page about J R R Tolkien", "It's on the laptop screen.", ""),
    ("On the laptop, use Calculator to work out 48 times 25", "That glowing cursor was me, working the app myself.", ""),
    ("Close Calculator", "", ""),
    ("Set the laptop volume to 40 percent", "", ""),
    ("Play Shape of You", "It's opening in YouTube Music on the laptop.", ""),
    ("Make the lights follow the music", "Watch the LED strip: that's the song you're seeing.", "lights"),
    ("Pause the music", "", ""),
    ("Set the lights to the rainbow effect", "Back to the LED strip for this one.", "lights"),
]
OFFER = ["Now try saying: \"{}\"", "Next, try saying: \"{}\"", "Someone else, perhaps. Try saying: \"{}\"", "Your turn. Try saying: \"{}\""]
SKIPPED = ["As you wish.", "Quite right, there are better ones.", "Consider it forgotten.", "Very well, moving on."]

_lock = threading.RLock()
_on = {"left": [], "said": [], "at": 0.0, "n": 0, "music": False, "lights": False, "began": 0.0, "script": False, "volume": None}


def active() -> bool:
    return bool(_on["at"]) and time.time() - _on["at"] < IDLE


def scripted() -> bool:
    """Whether the line being answered is one of STEPS, word for word: only those may work the laptop."""
    return bool(_on["script"])


def _volume(to=None):
    """The laptop's volume, or set it back to [to]."""
    try:
        from tools import controls
        v = controls._speaker()
        if to is not None:
            v.Set(to, None)
        return v.Get()
    except Exception:
        return None


def listening() -> bool:
    """May the microphone open by itself for the next guest? Not over a song: it would hear the singer."""
    return active() and not _on["music"]


def starts(text: str) -> bool:
    return len(text or "") < 140 and bool(_START.match(text or ""))


def _lights_here() -> bool:
    try:
        from tools import wled
        return wled.status()["in_range"]
    except Exception:
        return False


def _offer(first: str = "") -> str:
    if not _on["left"]:
        return (first + " That's the end of my prepared pieces. Ask me anything you like, or say \"end the show\".").strip()
    line = OFFER[_on["n"] % len(OFFER)].format(_on["left"][0][0])
    _on["n"] += 1
    return f"{first}\n\n{line}".strip()


def begin(text: str) -> str:
    lights = _lights_here()
    _on.update(left=[s for s in STEPS if lights or s[2] != "lights"], said=[], at=time.time(), began=time.time(), n=0, music=False, lights=False, script=False, volume=None)
    hour = time.localtime().tm_hour
    day = "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"
    who = "" if re.search(r"\b(?:mom|mum|dad|mother|father|uncle|aunt\w*|brother|sister)\b", text, re.I) else ", everyone"
    return _offer(f"With pleasure, sir. Good {day}{who}. I'm Jarvis, {OWNER}'s assistant. I live on this laptop and on the "
                  "phone, and I do things rather than talk about them. I'll give you a line to say; if you don't fancy it, "
                  "say \"skip\", or ask for something of your own.")


def finish() -> str:
    music, lights, began, volume = _on["music"], _on["lights"], _on["began"], _on["volume"]
    _on.update(at=0.0, left=[], said=[], music=False, lights=False, script=False, volume=None)

    def tidy():
        try:
            if music:
                from tools import player
                player.control("pause")
            if lights:
                from tools import wled
                wled.control("default")
            if volume is not None:
                _volume(volume)
            from tools import my_tabs                  # the pages opened for the show, and only those
            my_tabs.close(since=began)
        except Exception as e:
            print(f"[Demo] tidy up: {type(e).__name__}", flush=True)
    threading.Thread(target=tidy, daemon=True).start()
    return "Thank you, you've been a kind audience. The room is yours again, sir."


def _his_alone(text: str) -> bool:
    """Something that works the laptop or shows what is his, in a guest's own words."""
    from tools import calendar_google, chat_app, clipboard, controls, pilot, power, routines
    return (any(rx.match(text) for _, rx in power._RX) or bool(re.search(r"\b(?:shut ?down|reboot|restart|hibernate)\b", text, re.I))
            or any(m.wanted(text) for m in (controls, clipboard, calendar_google, routines, chat_app, pilot)))


def _which(text: str) -> int:
    """The line a guest just said, however it was heard, or -1."""
    plain = lambda t: re.sub(r"[^a-z0-9 ]", "", t.lower().replace("jarvis", "")).strip()
    best = max(range(len(_on["left"])), key=lambda i: SequenceMatcher(None, plain(text), plain(_on["left"][i][0])).ratio(), default=-1)
    return best if best >= 0 and SequenceMatcher(None, plain(text), plain(_on["left"][best][0])).ratio() >= 0.72 else -1


def catch_up(history) -> None:
    """Lines said to the phone while it was on its own never came through here, so "Turn the lights blue" was
    offered three times, twice after it had been done. What he said since the show began counts, wherever he said it."""
    rows = list(history or [])
    began = next((i for i in range(len(rows) - 1, -1, -1) if rows[i].get("role") == "assistant" and "I'll give you a line to say" in str(rows[i].get("content"))), None)
    if began is None or not active():
        return
    since = [{"role": m.get("role"), "content": str(m.get("content") or "")[:600]} for m in rows[began + 1:]]
    for m in since:
        at = _which(m["content"]) if m["role"] == "user" else -1
        if at >= 0:
            _on["left"].pop(at)
    if since:
        _on["said"] = since


def turn(text: str, answer, history=None):
    """One guest's turn. answer(text, history) is Jarvis's ordinary way of answering."""
    if starts(text):
        yield "token", begin(text)
        return
    catch_up(history)
    _on["at"] = time.time()
    if _STOP.match(text):
        yield "token", finish()
        return
    if _NO.match(text):
        if _on["left"]:
            _on["left"].pop(0)
        yield "token", _offer(SKIPPED[_on["n"] % len(SKIPPED)])
        return
    if _YES.match(text) and _on["left"]:
        text = _on["left"][0][0]
    if _PRIVATE.search(text):
        yield "token", _offer(f"That stays between {OWNER} and me, I'm afraid.")
        return
    at = _which(text)
    if at < 0 and _his_alone(text):
        yield "token", _offer(f"That one is for {OWNER} alone to ask, I'm afraid.")
        return
    look = ""
    if at >= 0:
        line, look, _ = _on["left"].pop(at)
        text = line
        if "volume" in line:
            _on["volume"] = _volume()                # put back when the show ends
    said, used = "", set()
    _on["script"] = at >= 0
    try:
        for kind, what in answer(text, list(_on["said"])[-6:]):
            if kind == "token":
                said += what
            elif kind == "meta":
                used.add(what)
            yield kind, what
    finally:
        _on["script"] = False
    _on["at"] = time.time()
    _on["said"] += [{"role": "user", "content": text}, {"role": "assistant", "content": said[:600]}]
    failed = bool(_FAILED.search(said[:200]))
    if not failed:
        _on["lights"] |= "light_strip" in used
        if "play_music" in used or re.match(r"\W*(?:resume|continue|unpause)\b", text, re.I):
            _on["music"] = True
            if any("follow the music" in s[0] for s in _on["left"]):
                from tools import lightapps
                _on["lights"] = True                    # closed again when the show ends
                threading.Thread(target=lightapps.warm, daemon=True).start()
        elif re.match(r"\W*(?:jarvis[ ,]+)?(?:pause|stop) (?:the )?(?:music|song)", text, re.I):
            _on["music"] = False
    yield "token", "\n\n" + _offer("That one is being shy tonight; on we go." if failed and at >= 0 else look)
