"""Never claim what was not done.

"Welcome back, sir. I've closed the previously opened sites, paused any media and reset the lights" was said
in a turn where no tool had run at all. The lights, reminders, pages and messages each had a check of their own;
this one is for every other turn. It reads the reply a sentence at a time, as it arrives, and a sentence that
says something on his devices was changed is left out when nothing was.
"""
import re
from datetime import datetime

_THING = (r"(?:tabs?|pages?|sites?|web ?sites?|windows?|apps?|files?|folders?|lights?|leds?|strip|music|media|songs?|videos?|playback|volume|brightness|"
          r"screen|sound|timers?|stop ?watch|alarms?|reminders?|calculator|clock|vs code|youtube|spotify|whatsapp|chrome|laptop|calendar)")
_DID = (r"(?:closed|opened|reopened|launched|started|stopped|paused|resumed|muted|unmuted|played|locked|reset|restored|turned|switched|set|"
        r"dimmed|changed|saved|deleted|cleared|sent|scheduled|cancell?ed|adjusted|lowered|raised)")
_CLAIM = re.compile(
    r"\bI(?:'ve| have)? (?:also |just |now |already )*" + _DID + r"\b[^.!?\n]{0,60}\b" + _THING + r"\b"
    r"|^\W*(?:done[ ,:]+(?:sir[ ,.:]+)?)?" + _DID + r" (?:the |your |all |it|them)[^.!?\n]{0,50}\b" + _THING + r"\b[^.!?\n]*\bsir\b"
    r"|\b(?:the |your |all )(?:\w+ ){0,2}" + _THING + r"(?: \w+)? (?:is|are|has been|have been) (?:now |still |all |already |just )*"
    r"(?:open(?! (?:source|to|for|until|from))|closed|opened|paused|playing|running|set|reset|muted|locked|off|on|changed|started|stopped|restored|saved)\b", re.I)
# He asks about something earlier ("did you close the tabs?"), or how a thing works: then it is talk, not a claim.
_PAST = re.compile(r"\b(?:did you|have you|had you|were you|was it|what did|why did|when did|you (?:just )?(?:said|told)|did it|is it|are they|are the|is the|is my|are my|"
                   r"story|poem|joke|write|explain|how (?:do|does|did|can|to)|what (?:is|are|does|happens)|i(?:'ve| have)? (?:just |already )?(?:closed|opened|turned|switched|paused|set|changed|muted))\b", re.I)
NOTHING = "I haven't changed anything just now, sir. What would you like me to do?"


_CLOCK = re.compile(r"(\bit(?:'s|\u2019s| is) (?:now |currently )?)(\d{1,2}:\d\d ?[AP]M)\b(?! in\b)", re.I)


def clock(sentence: str, asked: str) -> str:
    """"It is 11:20 AM, sir", said in the evening: copied from the morning's chat. The time now is
    the laptop's. Left alone when he asks about another place."""
    if re.search(r"\b(?:in|at) (?!the |my )\w", asked or "", re.I):
        return sentence
    return _CLOCK.sub(lambda m: m[1] + f"{datetime.now():%I:%M %p}".lstrip("0"), sentence)


def claims(sentence: str) -> bool:
    return bool(_CLAIM.search((sentence or "").replace("\u2019", "'")))


def kept(stream, asked: str, ran):
    """The stream, without sentences that claim an action. [ran]() is true once any tool has run this turn."""
    if _PAST.search(asked or ""):
        yield from stream
        return
    buf, said, cut, code = "", False, False, False

    def sift(text):
        nonlocal said, cut, code
        if "```" in text:
            code = True                                  # a program is not talk
        if not code and not ran() and claims(text):
            cut = True
            print("[Jarvis] left out a claim of something not done")
            return ""
        text = text if code else clock(text, asked)
        said = said or bool(text.strip())
        return text
    for kind, payload in stream:
        if kind != "token":
            if buf:
                out, buf = sift(buf), ""
                if out:
                    yield "token", out
            yield kind, payload
            continue
        buf += payload
        while True:
            m = re.search(r"[.!?](?=\s)\s|\n", buf)
            if not m:
                break
            out, buf = sift(buf[:m.end()]), buf[m.end():]
            if out:
                yield "token", out
    if buf:
        out = sift(buf)
        if out:
            yield "token", out
    if cut and not said:
        yield "token", NOTHING
