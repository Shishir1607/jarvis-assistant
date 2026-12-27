#
# Silence now gets a short apology and never reaches the brain, the history or a tool.
import re

SORRY = "Sorry, I didn't catch that, sir."

_FILLERS = {"um", "uh", "umm", "uhh", "hmm", "hm", "mm", "mmm", "mhm", "ah", "oh", "er", "erm",
            "huh", "eh", "ha"}
# What Whisper writes for silence or room noise.
_HALLUCINATED = {"thanks for watching", "thank you for watching", "please subscribe",
                 "subtitles by the amara.org community", "you"}


def no_speech(text) -> bool:
    """True when `text` carries no words: empty, punctuation only, or only fillers."""
    t = (text or "").strip()
    if not re.search(r"[A-Za-z0-9\u0900-\u097F]", t):
        return True
    words = re.findall(r"[a-z']+", t.lower())
    if words and all(w in _FILLERS for w in words):
        return True
    return re.sub(r"[^a-z ]", "", t.lower()).strip() in _HALLUCINATED
