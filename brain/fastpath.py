# brain/fastpath.py — answers that need no language model at all.
#
# Borrowed from AbuZar-Ansarii/Jarvis's "macro fast path": a request that matches one of these
# exactly is answered locally, instantly. Anything with more to it ("open config.py and fix the
# bug") is not matched and goes to the model as usual. Patterns are anchored at both ends on
# purpose.
import re
from datetime import datetime

_LEAD = r"^\s*(?:(?:hey|ok|okay)\s+)?(?:jarvis[,!.]?\s+)?(?:please\s+)?(?:can you\s+)?"
_TAIL = r"\s*(?:,?\s*(?:please|jarvis|sir))*\s*[?.!]*\s*$"

# Every everyday way of asking. The model must never answer these: given the
# exact time in its prompt it still said 5:46 at 5:50 and 7:40 at 7:39,
# because "What's THAT time" missed the old, narrower pattern.
_WHATS = r"(?:what(?:'s|s| is| was)?|whats|tell me|do you know|could you tell me)"
_NOW = r"(?:\s+(?:now|right now|currently|at the moment|today|please))*"
_TIME = re.compile(_LEAD + r"(?:" + _WHATS + r"\s+(?:(?:the|that|this|current|exact)\s+)*time"
                   r"(?:\s+is\s+it)?" + _NOW + r"|what time is it" + _NOW +
                   r"|(?:the |current )?time" + _NOW + r"|time check)" + _TAIL, re.I)
_DATE = re.compile(_LEAD + r"(?:" + _WHATS + r"\s+(?:the |that |today'?s |current )?(?:date|day)"
                   r"(?:\s+is\s+it)?(?:\s+(?:today|now|please))*"
                   r"|what day is it(?:\s+today)?|today'?s date|(?:the )?date(?: today)?)" + _TAIL, re.I)
_OPEN = re.compile(_LEAD + r"(?:open|launch|start)\s+(?:up\s+)?(?:the\s+|my\s+)?"
                   r"([a-z0-9][a-z0-9 .+'&-]{0,38}?)(?:\s+(?:app|application|website|site))?"
                   + _TAIL, re.I)
# Ask instead. ("open it" / "open that" refer back to something, so they still go to the model.)
_BARE_OPEN = re.compile(_LEAD + r"(?:open|launch|start)(?:\s+(?:up|the|my|a))?" + _TAIL, re.I)
# "Close X": closed for real (tools/windows.py).
_CLOSE = re.compile(_LEAD + r"(?:close|quit|exit)\s+(?:down\s+)?"
                    r"([a-z0-9][a-z0-9 ._+'&-]{0,38}?)" + _TAIL, re.I)
_NOT_A_CLOSE = re.compile(r"\b(?:and|then|reminder|task|ticket|account|deal|loop|issue|gap|"
                          r"the day|application form|file|draft|email)\b|\.\w{1,4}$", re.I)
# Things that look like "open X" but are requests for work, not a launch.
_NOT_A_LAUNCH = re.compile(r"\b(?:and|then|file|timer|reminder|recording|test|quiz|"
                           r"session|discussion|conversation|draft|email|new|a|an|any|some|something)\b|\.\w{1,4}$",
                           re.I)


# Thanks need no model: a short, courteous line, never the same one twice running.
_THANKS = re.compile(r"^\W*(?:(?:ok|okay|great|nice|perfect|alright|cool|good)[ ,.!]+)*(?:thank you|thanks|thankyou|thank u|"
                     r"many thanks|cheers)(?: (?:so much|very much|a lot|a ton|again|for that|for (?:the|your) help))*"
                     r"(?:[ ,]+(?:to )?(?:jarvis|sir|man|buddy|friend|bro))*\W*$", re.I)
_WELCOME = ("You're welcome, sir.", "My pleasure, sir.", "Any time, sir.", "Not at all, sir.")
_welcomed = [0]


def time_reply(now: datetime = None) -> str:
    """The spoken time. One function, so the voice warmed in advance
    (interfaces/web.py) is exactly the sentence this path says."""
    now = now or datetime.now()
    return f"It is {now.strftime('%I:%M %p').lstrip('0')}, sir."


def handle(user_input: str):
    """(reply, tool_name_or_None) if this is a fast-path request, else None."""
    text = (user_input or "").strip()
    if not text or len(text) > 80:
        return None
    if _THANKS.match(text):
        _welcomed[0] += 1
        return _WELCOME[_welcomed[0] % len(_WELCOME)], None
    now = datetime.now()
    if _TIME.match(text):
        return time_reply(now), None
    if _BARE_OPEN.match(text):
        return "Open what, sir? I only caught the word \"open\".", None
    if _DATE.match(text):
        return f"Today is {now.strftime('%A, %d %B %Y')}, sir.", None
    from tools.wled import wanted
    if wanted(text):                      # "Start following the music" is for his lights, not an app
        return None
    # "Open the LinkedIn app in my laptop", and "WhatsApp and my laptop" as speech writes it
    text = re.sub(r"^(.*\b(?:open|launch|start)\b.+?)\s+(?:in|on|and|from)\s+(?:my|the|this)\s+(?:laptop|computer|pc)(?=\W*$)", r"\1", text, flags=re.I)
    text = re.sub(r"^(.*\b(?:open|launch|start)\s+(?:up\s+)?(?:the\s+|my\s+)?(?!any\b|an?\b|some\b|this\b|that\b|same\b)[\w.+-]+(?:\s[\w.+-]+)?)\s+app(?:lication)?(?=\W*$)", r"\1", text, flags=re.I)
    m = _OPEN.match(text)
    if m and re.search(r"\s(?:and|then)\s|,", m.group(1)):
        parts = [re.sub(r"^(?:the|my)\s+", "", p.strip(" .!?"), flags=re.I)
                 for p in re.split(r"\s*(?:,|\band\b|\bthen\b)\s*", m.group(1)) if p.strip(" .!?")]
        if 2 <= len(parts) <= 4 and all(len(p.split()) <= 4 and not _NOT_A_LAUNCH.search(p)
                                        for p in parts):
            from tools.files import open_target
            done = []
            for p in parts:
                r = open_target(p)
                done.append(p if not r.startswith("NOT FOUND") or "web search" in r else None)
            names = [d for d in done if d]
            if names:
                return "Opening " + ", ".join(names[:-1]) + (" and " if len(names) > 1 else "") + names[-1] + ", sir.", "open_app_or_folder"
    if m:
        target = m.group(1).strip()
        if re.search(r"\b(?:website|site)" + _TAIL, text, re.I) and not re.search(r"\bsite$", target, re.I):
            target += " website"
        if len(target.split()) <= 4 and not _NOT_A_LAUNCH.search(target):
            from tools.files import open_target
            result = open_target(target)
            if result.startswith("NOT FOUND") and "web search" in result:
                name = re.sub(r"^(?:the|my)\s+", "", target, flags=re.I).rstrip(" .!?")
                if re.search(r"\b(?:website|site)$", name, re.I):
                    return f"I've opened the {name} in Chrome, sir.", "open_app_or_folder"
                return (f"{name[:1].upper() + name[1:]} isn't an app on the laptop, sir, so I've "
                        f"opened its top web result in Chrome."), "open_app_or_folder"
            if result.startswith("NOT FOUND"):
                return result.split(": ", 1)[-1].rstrip(".") + ", sir.", "open_app_or_folder"
            return f"{result.rstrip('.')}, sir.", "open_app_or_folder"
    m = _CLOSE.match(text)
    if m:
        target = re.sub(r"^(?:the|my|this|that)\s+", "", m.group(1).strip(), flags=re.I)
        if len(target.split()) <= 7 and not _NOT_A_CLOSE.search(target):
            from tools.windows import close_target
            result = close_target(target)
            if result.startswith(("NOT FOUND", "NOT CLOSED")):
                detail = result.split(":", 1)[1].strip()
                return f"{detail[0].upper()}{detail[1:].rstrip('.')}, sir.", "close_app_or_window"
            return f"{result.rstrip('.')}, sir.", "close_app_or_window"
    return None
