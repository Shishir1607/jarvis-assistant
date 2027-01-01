# tools/chat_app.py: "Type a message in WhatsApp to the contact I have opened saying that I will call him in 10
# minutes" (a model told sir to paste it himself). Done in code: found, typed, read back, and sent only
# after his yes. WhatsApp's message box is named after the open chat, so Jarvis knows whom he is writing to.
# He never picks a contact himself, and reads nothing of the conversation.
import re
import time

from brain import heard
from tools import pilot

APP = "whatsapp"
_again = {}                 # {job, at}: a message he could not finish typing, for "do it now"
_asking = {}                # {at}: he was asked what the message should say, so his next words are it
_mine = {}                  # {chat, text, at}: the last thing he typed himself, which he may replace
_waiting = {}               # {chat, text, at}: typed, and waiting for his yes
_LEAD = r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:please )?(?:(?:can|could|will) you )?(?:please )?"
_OPEN = (r"(?:(?:to )?(?:the|this|that) (?:current |same |open(?:ed)? )?(?:contact|person|chat|guy|one|group|conversation)"
         r"(?: (?:that |which |who )?(?:i have|i've|i|is)? ?(?:just |already |currently )?(?:opened|open|selected)(?: now)?)?|him|her|them|there)")
_SAYING = r"(?:,? (?:saying|that says|which says|and say|to say|telling (?:him|her|them)|asking (?:him|her|them))|:)"
_WRITE = re.compile(_LEAD + r"(?:type|write|send|draft|compose|put|reply(?: with)?) (?:(?P<w1>(?!(?:a|the|this|quick|short)\b)[\w.]+(?: (?!(?:a|the|this|quick|short)\b)[\w.]+)?) )??(?:a |the |this )?(?:quick |short )?(?:message|text|reply|msg)"
                    r"(?:,? (?:to|for) (?P<w2>.{2,60}?))?" + _SAYING + r"(?: that)?,? (?P<msg>.+)$", re.I | re.S)
# "... to the contact that I have opened that I will call him": no "saying" (the whole of it was the message)
_THAT = re.compile(_LEAD + r"(?:type|write|send|draft|compose|put) (?:(?P<w1>(?!(?:a|the|this|quick|short)\b)[\w.]+) )??(?:a |the |this )?(?:quick |short )?(?:message|text|reply|msg)"
                   r"(?: (?:to|for) (?P<w2>" + _OPEN + r"|[\w.]+(?: [\w.]+)?))? that (?P<msg>.+)$", re.I | re.S)
# "type in WhatsApp to the contact that I've opened saying that I will be there": no "message" either
_TO = re.compile(_LEAD + r"(?:type|write|send|draft|say|reply)(?: something| this| it)? (?:to|for) (?P<w2>.{2,60}?)" + _SAYING + r"(?: that)?,? (?P<msg>.+)$", re.I | re.S)
# Said to "Shall I send it?" (a model answered "I've replaced the draft", and had not)
_REST = r"[,.]? *(?:(?:and|then) )*(?:delete|remove|erase|clear|get rid of) (?:the |all |every)(?:the )?(?:other|rest|extra|remaining|thing else|else).*$"
_ONLY = re.compile(r"^\W*(?:(?:no|sorry|actually|wait|jarvis|please)\W+)*(?P<cue>(?:just|only) (?:type|write|say)|(?:type|write|say) (?:just|only)|change (?:it|that|the message) to|"
                   r"make (?:it|that|the message) say|(?:it|the message) should (?:just |only )?(?:say|be)|type|write|say)[,:]? (?:that )?(?P<msg>.+)$", re.I | re.S)
_CLEAR = re.compile(r"^\W*(?:(?:no|nope|cancel|jarvis|please)\W+)*(?:(?:can|could) you )?(?:(?:do ?n[o'\u2019]?t|do not) (?:send|do)(?: (?:it|that|this|the message))?|no|nope|cancel(?: (?:it|that))?|"
                    r"(?:delete|remove|clear|erase) (?:it|that|this|everything|(?:the |this |that |whole |entire )*(?:message|draft|text|content)|what)(?: (?:that |which )?you(?:'ve|\u2019ve| have)? (?:just )?(?:typed|written|wrote))?"
                    r"(?: (?:in|from) (?:the |that |this )?(?:box|chat))?)(?: (?:now|please|sir|jarvis))*\W*$", re.I)
_EDIT = re.compile(_LEAD + r"(?:just )?(?:change|edit|add|replace|remove|delete|fix|correct|rewrite|shorten)\b.*\b(?:it|that|message|draft|text|content|sentence|words?|parts?|rest|end|start)\b", re.I)
_OURS = re.compile(r"\b(?:message|draft|content|chat|(?:typed|written|wrote))\b", re.I)
# Where he wants it, said anywhere in the sentence: "in the chat that I opened", "in the contact that I have opened"
_WHERE = re.compile(r",? ?\b(?:in|into|on|to|for) (?:(?:the|this|that|my) (?:current|currently open|open|opened|selected) (?:contact|chat|person|conversation|group|window)\b(?! (?:that|which|who|i|is)\b)|(?:the|this|that|my) (?:(?:current|currently|open|opened|same|selected) )*(?:contact|chat|person|conversation|group|window|one)"
                    r"(?: (?:that|which|who))?(?: (?:i|i'?ve|i\u2019ve|i have|is|it'?s|you see))?(?: (?:just|already|currently|have))*(?: (?:opened|open|selected))(?: (?:now|up|there))?\b),?", re.I)
_FILLER = re.compile(r"^(?:(?:the following|this|these words|the words)(?: message| text| words)?[:.,]\s*|(?:the following|saying|that says|the words)(?: message| text| words)?[:.,]?\s+(?:that )?)", re.I)
_VERB = re.compile(r"\b(?:type|write|send|draft|reply|text|message)\b", re.I)
_NOT_THIS = re.compile(_LEAD + r"(?:what|how|why|when|where|who|which|is|are|was|does|do|did|has|have|should|can i|could i|tell me|read|check|show|search|find|remind|set|stop)\b|\bremind|\bevery (?:day|morning)|\bwhen i say\b", re.I)
_COMMAND = re.compile(r"^\W*(?:jarvis\b.*|(?:open|close|play|pause|turn|switch|set|stop|search|remind|show|volume)\b.*|(?:no|nothing|cancel|never ?mind|forget it|leave it)(?: (?:it|that|sir|jarvis))?|what(?:'s| is) the (?:time|date|weather|news)\b.*)\W*$", re.I)
# A reply that says it was typed or sent (three in a row, and nothing had been)
_CLAIMS = re.compile(r"\bi(?:'ve| have)?(?: now| just| already| also)* (?:typed|entered|sent|written|wrote|replaced|deleted|removed|updated|changed|edited|put|added|cleared)\b|"
                     r"\b(?:has|have) (?:now |just )?been (?:typed|entered|sent|written|replaced|deleted|removed|updated)\b|"
                     r"\b(?:ready|waiting) for you to (?:send|review)\b|\bi(?:'ll| will|'m| am) (?:now )?(?:typ|send|enter)", re.I)
_NOW = re.compile(_LEAD + r"(?:(?:do|type|write|try|send) (?:it|that)(?: again| now)?|(?:(?:try|type|write) )?again|now|go on|continue)(?:,? (?:please|sir|jarvis|now|again))*"
                  r"(?:[,.]? *(?:i'?m|i am|it'?s|whats ?app is) .{0,40})?\W*$", re.I)
_TELL = re.compile(_LEAD + r"(?:tell|message|text|inform|let) (?P<w1>" + _OPEN[3:-1] + r"|[\w.]+)(?: know)?(?: that)?,? (?P<msg>.+)$", re.I | re.S)
_PLAIN = re.compile(_LEAD + r"(?:type|write|say|send)(?: out)?:? (?P<msg>.+)$", re.I | re.S)
_IN_IT = re.compile(r",? ?\b(?:in|on|using|via|through|over) (?:my |the )?whats ?app(?: app| chat)?\b", re.I)
_FIRST = re.compile(_LEAD + r"(?:open|use|in|on|go to) (?:my |the )?whats ?app(?: app)?,? ?(?:and |to |then )*", re.I)
_LAPTOP = re.compile(r",? ?\b(?:on|in) (?:my|the|this) (?:laptop|computer|pc)\b", re.I)
_YES = re.compile(r"^\W*(?:(?:yes|yeah|yep|sure|ok|okay)\W+)?(?:please )?send (?:it|that|the message)(?: now| please| sir| jarvis)*\W*$", re.I)


def _to_him(msg: str) -> str:
    """"I will call him" said to Jarvis is "I will call you" in the message. Left alone if someone else is named."""
    others = [n for n in re.findall(r"(?<!^)(?<![.!?] )\b[A-Z][a-z]+\b", msg)
              if not re.match(r"(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day|January|February|March|April|May|June|July|August|"
                              r"September|October|November|December", n)]
    first = re.match(r"([A-Z][a-z]+) (?:said|says|is|was|will|has|had|wants|told|asked|and|came|called)\b", msg)
    if others or first and first[1].lower() not in ("he", "she", "they", "it", "this", "that", "there", "what", "who", "everyone", "everything", "dinner", "lunch"):
        return msg
    after = r"(?=\s*(?:$|[.,!?]|(?:in|at|on|that|to|when|later|tomorrow|about|and|by|for|soon|back|now|today|tonight|if|with|after|before|from|up|there|again|once)\b))"
    for rx, new in ((r"\b(?:he|she)(?:'s| is)\b|\bthey(?:'re| are)\b", "you are"), (r"\b(?:he|she) was\b", "you were"),
                    (r"\b(?:he|she) has\b", "you have"), (r"\b(?:he|she) does\b", "you do"), (r"\b(?:he|she|they)\b", "you"),
                    (r"\b(?:him|them)\b", "you"), (r"\bher\b" + after, "you"), (r"\b(?:his|her|their)\b", "your")):
        msg = re.sub(rx, new, msg, flags=re.I)
    return msg


def _instead(text: str):
    """What he wants of the words waiting for his yes, when it is not a yes."""
    if _CLEAR.match(text):
        return ("clear",)
    short = re.sub(_REST, "", text, flags=re.I | re.S)
    m = _ONLY.match(short)
    if m and (short != text or not re.fullmatch("type|write|say", m["cue"], re.I)):
        msg = re.sub(r"\s+", " ", _to_him(m["msg"].strip()).strip("\"\u201c\u201d ")).removesuffix(".")
        return ("write", "", msg[:1].upper() + msg[1:]) if msg else ("ask",)
    swap = re.match(_LEAD + r"(?:change|replace) (?:the )?(.+?) (?:to|with|by) .+", text, re.I)      # "change 10 to 20"
    if swap and set(pilot._norm(swap[1]).split()) <= set(pilot._norm(_mine.get("text", "")).split()):
        return ("edit", text)
    return ("edit", text) if _EDIT.match(text) else None


def claims(said: str, talk: list) -> bool:
    """Does this reply say something was typed or sent, right after talk of WhatsApp?"""
    near = " ".join(str(m.get("content") or "")[:400] for m in (talk or [])[-5:])
    return bool(re.search(r"\bwhats ?app\b", near, re.I) and _CLAIMS.search((said or "").replace("\u2019", "'")))


def _model(rule: str, said: str) -> str:
    from brain import llm
    text, err = llm._call_model([{"role": "system", "content": rule}, {"role": "user", "content": said}], False, 600)
    text = re.sub(r"\s+", " ", "" if err else text).strip().strip("\"\u201c\u201d").strip()
    return "" if len(text) > 900 or re.fullmatch(r"none\W*", text, re.I) else text


def _work_out(said: str) -> str:
    """The message in a sentence no pattern knew. Only his own words count: a model may not write it for him."""
    msg = _model("The user asks his assistant to type a message into the WhatsApp chat that is open. Reply with exactly the words of "
                 "that message and nothing else. Leave out every instruction about where, how or to whom. Only if there is no message at all, reply NONE. "
                 "Examples: 'in the open chat put good night there' -> good night. 'the chat that is open, type see you in that' -> see you. "
                 "'write to the open WhatsApp chat' -> NONE.", said)
    his = set(pilot._norm(said).split())
    got = pilot._norm(msg).split()
    return _to_him(msg).removesuffix(".") if got and sum(w in his for w in got) >= 0.8 * len(got) else ""


def _edited(said: str) -> str:
    """The waiting message, changed as he says."""
    return _model("Here is a chat message that is typed but not sent. Change it exactly as the user asks and in no other way. "
                  "Reply with only the full new message.\n\nMESSAGE: " + _mine["text"], said).removesuffix(".")


def wanted(text: str):
    """("yes",), ("clear",), ("edit", his words), ("guess", his words), ("ask",), or ("write", who, message) with who '' for the open chat; None when it is not this."""
    text = (text or "").strip()
    if _waiting and time.time() - _waiting["at"] < pilot.YES_FOR and (pilot._YES.match(text) or _YES.match(text)):
        return ("yes",)
    asked = _waiting and time.time() - _waiting["at"] < pilot.YES_FOR
    bare = _IN_IT.sub("", _LAPTOP.sub("", text, 1), 1)
    instead = None
    if asked or _mine and time.time() - _mine["at"] < 600 and _OURS.search(bare):
        instead = _instead(bare)
        if instead and instead[0] in ("write", "ask") and (bare != text or not asked):
            instead = None                                # a new request, read below
    if instead and instead[0] == "edit":
        return instead                                    # if it cannot be changed, the question stands
    answer = _asking and time.time() - _asking["at"] < 90
    _asking.clear()
    _waiting.clear()                                      # anything else takes the question back; the words stay typed
    if instead:
        return instead
    if _again and time.time() - _again["at"] < pilot.YES_FOR and _NOW.match(text):
        return _again["job"]                              # "Do it now, I'm in WhatsApp" (he had forgotten what)
    if answer and text and not re.search(r"\bwhats ?app\b", text, re.I) and not _COMMAND.match(text) and len(text) < 900:
        m = _PLAIN.match(text)
        return _job("", _to_him(_FILLER.sub("", m["msg"] if m else text).strip()))
    if len(text) > 900 or not re.search(r"\bwhats ?app\b", text, re.I) or re.search(r"\b(?:on|in) (?:my|the) (?:phone|mobile)\b", text, re.I):
        return None
    said = text
    text = _LAPTOP.sub("", text, 1)
    inside = _FIRST.match(text)
    text = text[inside.end():] if inside else _IN_IT.sub("", text, 1)
    text = re.sub(r"\bwhats ?app (?=message|text|msg)", "", text, count=1, flags=re.I).strip()
    text = re.sub(r"\s+", " ", _WHERE.sub("", text, 1)).strip(" ,")
    text = heard._WANT_YOU.sub(r"\1", text)
    m = _WRITE.match(text) or _THAT.match(text) or _TO.match(text) or _TELL.match(text)
    if m:
        who = (m.groupdict().get("w2") or m["w1"] or "").strip()
        msg = _to_him(_FILLER.sub("", m["msg"].strip()))
    elif re.match(_LEAD + r"(?:type|write|send|draft|compose)(?: (?:a|the))?(?: (?:message|text|reply|msg))?(?: to .{2,60})?\W*$", text, re.I):
        return ("ask",)
    else:
        m = _PLAIN.match(text)
        if not m:                                         # said some other way: read by a model, typed by code
            return ("guess", said) if _VERB.search(said) and not _NOT_THIS.search(said) else None
        who, msg = "", _to_him(_FILLER.sub("", m["msg"].strip()))
        if re.match(r"(?:(?:a |the |this )?(?:quick |short )?(?:message|text|reply|msg) (?:to|for|in|on)|(?:to|for) " + _OPEN[3:-1] + r")\b", msg, re.I):
            return ("ask",)                               # what he said about the message is not the message
        to = re.search(r"\s+to (" + _OPEN[3:-1] + r")\W*$", msg, re.I)
        msg = msg[:to.start()] if to else msg
    if re.fullmatch(_OPEN, who, re.I):
        who = ""
    return _job(who, msg)


def _job(who: str, msg: str):
    msg = re.sub(r"\s+", " ", msg.strip("\"“” ")).removesuffix(".")   # a new line would press Enter, and send it
    return ("write", who, msg[:1].upper() + msg[1:]) if msg else ("ask",)


def _box(hwnd: int):
    """(the message box, the open chat's name, what is written in it), or None when no chat is open."""
    uia, U = pilot._uia()
    # Asked for by its name: reading the whole window took 19 s, this takes 0.1 s.
    want = uia.CreateAndCondition(uia.CreatePropertyCondition(30003, 50004), uia.CreatePropertyConditionEx(30005, "Type a message", 3))
    e = uia.ElementFromHandle(hwnd).FindFirst(4, want)
    if not e:
        return None
    name = re.sub(r"^type a message(?: to)?\s*", "", e.CurrentName or "", flags=re.I).strip()
    reader = pilot.Screen.__new__(pilot.Screen)
    reader.U = U
    held = reader._value(e)
    return e, name, "" if re.match(r"type a message\b", held, re.I) else held


def _in_front(hwnd: int, chat: str) -> bool:
    """WhatsApp draws its chats in a second window of its own, which comes to the front once the box is used."""
    front = pilot._user32.GetForegroundWindow()
    if front == hwnd:
        return True
    try:
        there = _box(front)
    except Exception:
        return False
    return bool(there and there[1] == chat)


def _same(who: str, chat: str) -> bool:
    return set(pilot._norm(who).split()) <= set(pilot._norm(chat).split())


def reply(job) -> str:
    if job[0] == "guess":
        job = _job("", _work_out(job[1]))
    if job[0] == "edit":
        new = _edited(job[1])
        job = _job("", new) if new and new != _mine["text"] else ("unsure",)
    if job[0] == "ask":
        _asking["at"] = time.time()
        return "What should the message say, sir?"
    if job[0] == "unsure":
        return "I haven't changed it, sir. Say: just type, and then the whole message as you want it."
    if not pilot._run.acquire(blocking=False):
        return "I am already working in an app, sir. Say stop first."
    pilot._halt["why"] = ""
    esc = pilot._Esc()
    try:
        pilot.cursor.aware()
        pilot.cursor.ready()
        if job[0] == "yes":
            return _send()
        if job[0] == "clear":
            return _clear()
        _again.update(job=job, at=time.time())
        said = _write(job[1], job[2])
        if _waiting:
            _again.clear()
        return said
    except Exception as e:
        print(f"[Jarvis] WhatsApp failed: {type(e).__name__}: {e}")
        return "I ran into a problem in WhatsApp, sir, so I stopped. Nothing was sent."
    finally:
        esc.over.set()
        pilot.cursor.hide(1.5)
        pilot.tell("")
        pilot._run.release()


def _write(who: str, msg: str) -> str:
    if pilot._CARD.search(msg):
        return "Card numbers are yours to type, sir, so I wrote nothing."
    pilot.tell("Opening WhatsApp")
    x = pilot._start(APP)
    if not x:
        return "I couldn't open WhatsApp on your laptop, sir."
    box = None
    for _ in range(12):
        box = _box(x["hwnd"])
        if box:
            break
        time.sleep(0.5)
    if not box:
        return "No chat is open in WhatsApp, sir. Open the one you want and say it again."
    e, chat, held = box
    if who and not _same(who, chat):
        return f"The open chat is {chat}, not {who}, sir, so I wrote nothing. Open {who}'s chat and say it again."
    ours = _mine.get("chat") == chat and pilot._norm(held) == pilot._norm(_mine["text"])      # his own words, to be replaced
    done = held if ours and held or len(held) >= 3 and msg.startswith(held) else ""      # his own half of it, from a try that was stopped
    if held and not done:
        return f"There is already something written in the box for {chat}, sir, so I left it alone."
    if not pilot._focus(x["hwnd"]):
        return "WhatsApp wouldn't come to the front, sir, so I typed nothing."
    pilot.tell("Typing")
    pilot._show(("", 0, e), "")
    e.SetFocus()
    time.sleep(0.25)
    if not _in_front(x["hwnd"], chat):
        return "Another window came in front of WhatsApp, sir, so I typed nothing. Say do it now and I'll try again."
    if done and done != msg:                              # cleared and typed afresh
        pilot._keys("ctrl+a")
        pilot._keys("backspace")
    if done != msg and pilot._type(x["hwnd"], msg, None, lambda: _in_front(x["hwnd"], chat)) != "ok":
        return pilot._halt["why"] or "I stopped typing, sir."
    time.sleep(0.3)
    now = _box(x["hwnd"])
    _mine.update(chat=chat, text=msg, at=time.time())
    if not now or now[1] != chat or pilot._norm(now[2]) != pilot._norm(msg):
        return f"I typed it for {chat}, sir, but I can't read it back, so please check it and send it yourself."
    _waiting.update(chat=chat, text=msg, at=time.time())
    return f"I've typed \"{msg}\" to {chat}, sir. Shall I send it?"


def _clear() -> str:
    """Take his own words out of the box again, and nothing else."""
    x = pilot._window(APP)
    now = _box(x["hwnd"]) if x else None
    if not now or not now[2] or now[1] != _mine.get("chat") or pilot._norm(now[2]) != pilot._norm(_mine["text"]):
        return "Nothing was sent, sir. The box has changed since, so I left it alone."
    if not pilot._focus(x["hwnd"]):
        return "Nothing was sent, sir, but the words are still in the box."
    now[0].SetFocus()
    time.sleep(0.25)
    if not _in_front(x["hwnd"], now[1]):
        return "Nothing was sent, sir, but the words are still in the box."
    pilot._keys("ctrl+a")
    pilot._keys("backspace")
    time.sleep(0.3)
    now = _box(x["hwnd"])
    if now and not now[2]:
        _mine.clear()
    return "Deleted it, sir. Nothing was sent." if now and not now[2] else "Nothing was sent, sir, but the words are still in the box."


def _send() -> str:
    chat, msg = _waiting["chat"], _waiting["text"]
    _waiting.clear()
    x = pilot._window(APP)
    now = _box(x["hwnd"]) if x else None
    if not now or now[1] != chat or pilot._norm(now[2]) != pilot._norm(msg):
        return "The chat or the message has changed since, sir, so I sent nothing."
    if not pilot._focus(x["hwnd"]):
        return "WhatsApp wouldn't come to the front, sir, so I sent nothing."
    now[0].SetFocus()
    time.sleep(0.25)
    if not _in_front(x["hwnd"], chat):
        return "Another window came in front of WhatsApp, sir, so I sent nothing."
    pilot._keys("enter")
    for _ in range(8):
        time.sleep(0.25)
        after = _box(x["hwnd"])
        if after and after[1] == chat and not after[2]:
            _mine.clear()
            return f"Sent to {chat}, sir."
    return "I pressed Enter, sir, but the message is still in the box, so please check."
