""""a low-tier model for menial tasks, a higher one when the task needs more computation, instead of one
fixed hierarchy").

light     chat, thanks, a short command or question  -> small, fast models first
  standard  everything else                            -> the normal chain order
  heavy     reasoning, code, circuits, maths, long asks -> the strongest models first

The chain is still the safety net: a tier only changes which entries are tried FIRST. If
the preferred ones are benched or out of quota, the rest follow in order, so a turn is never
refused because its ideal model is down. Light turns also spare the big models' daily quota
(gpt-oss-120b hit its limit 86 times in a day of mostly small talk)."""
import re

import config

_HEAVY = re.compile(
    r"\b(?:derive|derivation|prove|proof|solve|calculate|compute|integral|differentiate|"
    r"step[- ]by[- ]step|think (?:hard|carefully|deeply)|analy[sz]e|trade-?offs?|"
    r"design|architecture|algorithm|complexity|debug|refactor|implement|"
    r"write (?:a |an |the )?(?:program|function|script|code|class|module|testbench)|"
    r"verilog|vhdl|fpga|op-?amp|transistor|circuit|filter|transfer function|"
    r"mcq|numerical|why does|why is|how does .* work|"
    r"explain (?:in detail|how|why)|compare|difference between|pros and cons|"
    r"essay|summari[sz]e (?:this|the) (?:document|paper|article|file))\b", re.I)
_LIGHT_CHAT = re.compile(
    r"^\W*(?:hi|hey|hello|yo|thanks?|thank you|ok(?:ay)?|cool|nice|great|good (?:morning|night|evening)|"
    r"how are you|how's it going|what's up|bye|goodbye|never ?mind|sorry|lol|haha|yes|no|yeah|nope|"
    r"stop|wait|go on|continue|tell me a joke|joke|you there)\b", re.I)


_ASKS = re.compile(r"^\W*(?:(?:hey|ok|so|and)[ ,]+)*(?:jarvis[ ,]+)?(?:what|why|how|who|which|when|"
                   r"where|can you tell|tell me (?:about|why|how)|explain|describe)\b", re.I)


def classify(user_input: str, history=None, interface: str = "voice") -> str:
    text = (user_input or "").strip()
    from brain.toolsets import pending_choice
    if pending_choice(history):
        return "standard"           # "45000, for travel" is short, but it decides the answer
    words = len(text.split())
    if _HEAVY.search(text) or words > 30:
        return "heavy"
    # A short QUESTION still deserves a good answer:
    asks = text.endswith("?") or _ASKS.match(text)
    if _LIGHT_CHAT.match(text) and words <= 9 or (words <= 7 and not asks):
        return "light"
    return "standard"


def preferred(tier: str) -> list:
    """Chain entries (provider:model) to try first for this tier, best first."""
    return list(config.TIER_FIRST.get(tier, []))
