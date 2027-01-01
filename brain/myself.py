"""What Jarvis's brain is made of, told from the settings and never by a model.

Asked "What does your brain consist of?" and then "Show me that list", a model made up seven models he has never used.
"""
import re

_LEAD = r"^\W*(?:(?:hey|ok|okay|so|and) )*(?:jarvis\W+)?(?:please )?(?:(?:can|could|will) you )?(?:please )?(?:tell me |show me |list |explain )?"
_ASK = re.compile(
    _LEAD + r"(?:(?:what|which)(?:'s| is| are| does| do)? )?(?:all )?(?:the )?(?:"
    r"(?:is )?(?:in )?your (?:own )?(?:brain|mind)(?: (?:consists? of|made (?:up )?of|made from|contains?|run(?:s|ning)? on|use[sd]?|look like|models?|list))?"
    r"|(?:ai |language |different )?(?:models?|llms?|ais?|brains?) (?:(?:that )?(?:do |are |does )?(?:you|your brain|jarvis|in your brain)(?: (?:use|using|have|run|running on|run on|made of|consist of|consists of|contains?|based on))?)"
    r"|(?:list of )?your (?:ai |language |own )?(?:models?|llms?)(?: list)?"
    r"|(?:powers|runs|drives) (?:you|your brain)|(?:are )?you (?:running|built|made|based) (?:on|with|of))\W*$", re.I)
_LIST = re.compile(r"^\W*(?:jarvis\W+)?(?:please )?(?:(?:can|could) you )?(?:show|give|tell|read)(?: me)? (?:that|the|this|your)(?: (?:full|whole|model))? list\b", re.I)
_MAKERS = {"groq": "Groq", "gemini": "Google", "nvidia": "NVIDIA", "openrouter": "OpenRouter", "cerebras": "Cerebras", "ollama": "this laptop"}
MINE = "free models"


def _name(model: str) -> str:
    n = model.split("/")[-1].removesuffix(":free").removesuffix("-latest")
    n = re.sub(r"\bgpt-oss-", "GPT-OSS ", n, flags=re.I)
    return " ".join(w if w[:1].isupper() else w.upper() if re.fullmatch(r"\d+b", w) else w[:1].upper() + w[1:] for w in re.split(r"[- ]", n) if w)


def chain() -> list:
    import config
    return [(_name(e.split(":", 1)[1]), _MAKERS.get(e.split(":", 1)[0], e.split(":", 1)[0].title())) for e in config.BRAIN_CHAIN]


def wanted(text: str, history=None):
    """'short' | 'list', or None."""
    text = (text or "").strip()
    if len(text) > 120:
        return None
    if _ASK.match(text):
        return "list" if re.search(r"\blist\b|\bshow\b|\ball\b", text, re.I) else "short"
    last = next((str(m.get("content") or "") for m in reversed(history or []) if m.get("role") == "assistant"), "")
    return "list" if MINE in last and _LIST.match(text) else None


def reply(want: str) -> str:
    names = chain()
    if want == "list":
        return ("My models, sir, in the order I try them:\n" + "\n".join(f"{i}. {n}, from {who}" for i, (n, who) in enumerate(names, 1))
                + "\nI see pictures with Google's Gemini and speak with Microsoft's voice.")
    return (f"My brain is {len(names)} {MINE} used in turn, sir, not one. {names[0][0]} on {names[0][1]} usually answers; when its free "
            f"allowance runs out, {names[1][0]} takes over, and so on down the list. Short questions start on a smaller, quicker one. "
            "Say \"show me that list\" for all of them.")
