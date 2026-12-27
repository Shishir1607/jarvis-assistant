# brain/personality.py: Jarvis's four personalities.
#
#   butler (default)  dry British wit, understatement
#   buddy             casual, warm, light teasing
#   coach             short and direct, no jokes (study, code, deadlines)
#   roaster           playful roasts, only when asked ("roast me", "Jarvis, be a roaster")
#
# Context picks butler, buddy or coach. "Jarvis, be X" holds X until "Jarvis, go back to auto".
# Code decides the mode; the model only gets a short cue.
import re

MODES = ("butler", "buddy", "coach", "roaster")
KEY = "persona_mode"          # profile key holding an explicit choice ("auto" = none)

_ALIASES = {
    "butler": "butler", "british": "butler", "formal": "butler", "classic": "butler",
    "buddy": "buddy", "friendly": "buddy", "casual": "buddy", "friend": "buddy",
    "coach": "coach", "focused": "coach", "focus": "coach", "strict": "coach",
    "serious": "coach",
    "roaster": "roaster", "roast": "roaster", "sarcastic": "roaster", "savage": "roaster",
    "auto": "auto", "automatic": "auto", "normal": "auto", "default": "auto",
}

_SWITCH_RE = re.compile(
    r"\b(?:go back to|switch back to|revert to|return to|be|go|switch to|change to|turn into|become|use|"
    r"activate|enable|back to)\s+"
    r"(?:in\s+|into\s+)?(?:a\s+|an\s+|the\s+|my\s+|your\s+)?"
    r"(butler|british|formal|classic|buddy|friendly|casual|friend|coach|focused|focus|strict|"
    r"serious|roaster|roast|sarcastic|savage|auto|automatic|normal|default)\b"
    r"(?:\s+(?:mode|personality|jarvis|again))?", re.I)
_LEAD_RE = re.compile(
    r"^\s*(?:(?:hey|ok|okay|please|now|from now on|alright|and)[ ,]+)*(?:jarvis[ ,]+)?"
    r"(?:please[ ,]+)?(?:(?:can|could|would) you[ ,]+|you should[ ,]+|i want you to[ ,]+|"
    r"i'?d like you to[ ,]+|just[ ,]+)?", re.I)
_ROAST_ME_RE =re.compile(r"\broast me\b|\broast (?:my|this)\b", re.I)

_COACH_RE = re.compile(
    r"\b(?:exam|exams|revise|revision|syllabus|study|studying|solve|derive|derivation|"
    r"mcqs?|quiz|deadline|assignment|lab|code|coding|debug|bug|error|compile|project|report|"
    r"resume|interview|viva|submission|schedule|plan|homework|formula|theorem|circuit)\b", re.I)
_BUDDY_RE = re.compile(
    r"\b(?:lol|lmao|haha+|bro|yaar|dude|bored|boring|chill|movie|song|music|game|gaming|"
    r"weekend|food|hungry|dinner|cricket|ipl|funny|joke|how'?s it going|what'?s up|sup|"
    r"how are you|how r u|chat|hang out|tell me something)\b", re.I)

CUES = {
    "butler": "",    # the default voice, set in the system prompt (config.py "Character")
    "buddy": ("\n[Voice: relaxed friend. Casual and warm, contractions, a light tease at most. "
              "A Hinglish word like 'yaar' is fine, rarely.]"),
    "coach": ("\n[Voice: focused coach. Short, direct, concrete next step. No jokes, no "
              "sarcasm, no filler. Answer questions of fact plainly; add a next step only when it is "
              "about study, code or a deadline, and say it as an ordinary sentence: never write "
              "'Next step:' or any such heading or label. A word with several meanings "
              "has the one his subject uses, and you say in a few words which you took.]"),
    "roaster": ("\n[Voice: playful roaster. First give the full, correct answer. Then add ONE "
                "sharp, specific roast of what he just said or asked, affectionate and never "
                "cruel, never about health, money trouble or family. Use ONLY the premise he "
                "just gave and facts in his profile: never invent his habits, hours, "
                "repositories or numbers. Make it clever: an exaggeration or a twist, not a generic insult. "
                "Never label it ('Roast:') or announce it.]"),
}

CRAFT = ("The line must be specific to THIS reply's subject (a twist on a word, an "
         "exaggeration, or a deadpan understatement), one sentence, and new. Never a stock line "
         "('as always', 'plot twist', 'who knew', 'sir, you never cease to amaze').")

# Each cue fires only when his words call for
# it, so it never becomes a tic.
_MOODS = [
    (re.compile(r"\b(?:tired|exhausted|sleepy|drained|worn out|burn(?:ed|t) out|no energy|"
                r"can'?t focus|dead tired)\b", re.I),
     "[He sounds worn out. Open with ONE human line that shows you noticed (not a stock "
     "sympathy phrase), then help briefly. If he has pushed hard or it is late, you may nudge "
     "him to rest. One caring question is allowed.]"),
    (re.compile(r"\b(?:stress\w*|anxious|anxiety|worried|nervous|panic\w*|overwhelm\w*|"
                r"scared|afraid|pressure)\b", re.I),
     "[He sounds stressed. Be steady and warm: name the feeling in one short line, then ONE "
     "calming, concrete thing. No jokes. One caring question is allowed.]"),
    (re.compile(r"\b(?:i (?:passed|cleared|got (?:it|selected|in|the job)|did it|finished|won)|"
                r"finally|yay|woohoo|so happy|excited|good news|made it|it worked)\b", re.I),
     "[He has good news. React for real: show you are pleased in your own voice, one specific "
     "line, maybe a small cheer. Then answer.]"),
    (re.compile(r"\b(?:frustrat\w*|annoy\w*|irritat\w*|fed up|hate|so slow|useless|stuck|"
                r"not working|doesn'?t work|keeps? (?:crashing|failing))\b", re.I),
     "[He is frustrated. Agree it is annoying if it is, do not lecture, then fix it.]"),
]
_OPINION_RE = re.compile(
    r"\b(?:what do you think|your (?:opinion|view|take)|do you (?:like|prefer|think)|which (?:is|one is|would be) "
    r"(?:better|best)|should i|would you|do you recommend|recommend|your favou?rite|"
    r"better\b.*\bor\b)\b", re.I)
_YOU_RE = re.compile(
    r"\b(?:how are you|how do you feel|how'?s your day|are you (?:happy|ok|okay|sad|bored|tired)|"
    r"do you (?:ever )?(?:feel|get (?:bored|tired|sad|lonely)))\b", re.I)
OPINION_CUE = ("[He wants YOUR view. Give a real opinion first, in your own voice ('I'd go with "
               "...', 'honestly, I think ...'), one reason, no hedging and no 'it depends' "
               "without picking a side. Only compare things you actually know: if one is unfamiliar "
               "(a name that may be misheard), say so and ask, never invent its features. For software, "
               "AI models, gadgets or any product, never claim benchmarks, accuracy or model size "
               "you have not been shown: judge by fit (his task, price, ecosystem, effort) and say "
               "plainly it is your take, not a measured result.]")
YOU_CUE = ("[He asked how YOU are. Answer as Jarvis with a real, specific mood and a reason "
           "drawn from today (the hour, the work, the weather in his day), light and brief. "
           "Never 'I have no feelings'. Only if he asks outright whether you are an AI, say yes, "
           "lightly.]")


def human_cue(text: str) -> str:
    """A feeling, opinion or 'how are you' cue for this turn, or ''."""
    text = text or ""
    if _YOU_RE.search(text):
        return "\n" + YOU_CUE
    for rx, cue in _MOODS:
        if rx.search(text):
            return "\n" + cue
    if _OPINION_RE.search(text):
        return "\n" + OPINION_CUE
    return ""


SWITCH_NOTE = ("\n\n[Sir just changed your personality to {mode}. Confirm in ONE short line, in "
               "that voice, then carry on with his request if he made one.]")


def _store_get(store=None) -> str:
    """The explicit choice ('' if none or auto)."""
    try:
        if store is not None:
            return store.get(KEY, "")
        from brain import profile
        for row in profile.all_facts():
            if row["key"] == KEY:
                v = row["value"].strip().lower()
                return v if v in MODES else ""
    except Exception:
        pass
    return ""


def _store_set(mode: str, store=None) -> None:
    try:
        if store is not None:
            store[KEY] = "" if mode == "auto" else mode
            return
        from brain import profile
        profile.remember(KEY, mode, category="preference")
    except Exception:
        pass


def detect_switch(text: str):
    """'butler' | 'buddy' | 'coach' | 'roaster' | 'auto' | 'roast_once' | None."""
    text = text or ""
    if _ROAST_ME_RE.search(text):
        return "roast_once"
    # "I need to be focused today" is not a command; "Jarvis, be focused" is.
    m = _SWITCH_RE.match(text[_LEAD_RE.match(text).end():])
    if m is None and re.search(r"\b(?:mode|personality)\b", text, re.I):
        m = _SWITCH_RE.search(text)
    if m:
        return _ALIASES[m.group(1).lower()]
    return None


def mode_for(text: str, store=None) -> str:
    """The personality for this turn (explicit choice first, else by context)."""
    explicit = _store_get(store)
    if explicit:
        return explicit
    if _COACH_RE.search(text or ""):
        return "coach"
    if _BUDDY_RE.search(text or ""):
        return "buddy"
    return "butler"


def resolve(text: str, store=None):
    """(mode, note). `note` is non-empty when sir just switched personality."""
    sw = detect_switch(text)
    if sw == "roast_once":
        return "roaster", ""
    if sw:
        _store_set(sw, store)
        return (mode_for(text, store) if sw == "auto" else sw), SWITCH_NOTE.format(
            mode="automatic (it follows the conversation)" if sw == "auto" else sw)
    return mode_for(text, store), ""
