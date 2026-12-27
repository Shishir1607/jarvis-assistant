# tools/webpage.py — "open a web page about J R R Tolkien", "open the Wikipedia article on PLLs", "... about him".
#
# The model answered "Opening the Wikipedia page for J. R. R. Found and opened in code: Wikipedia's
# own search first, else the best result of a web search.
import difflib
import re

import requests

_LEAD = r"^\W*(?:(?:hey|ok|okay|now|and) )*(?:jarvis\W+)?(?:please )?(?:(?:can|could|will) you )?(?:please )?"
_ASK = re.compile(_LEAD + r"(?:open|show me|show|bring up|pull up|find me|take me to|go to) (?:me )?(?:up )?(?:an? |the |some |his |her |its )?(?P<kind>(?:good |nice )?(?:web ?|wikipedia |wiki |internet )?(?:page|article|website|site))"
                  r" (?:about|on|of|for|regarding) (?P<what>.{2,80}?)(?: (?:in|on) (?:google )?chrome)?(?: please| now| jarvis| sir)*\W*$", re.I)
_BARE = re.compile(_LEAD + r"(?:open|show me|bring up) (?P<who>his|her|its|their|the) (?:wikipedia|wiki)(?: (?:page|article))?\W*$", re.I)
_IT = re.compile(r"^(?:him|her|it|them|that|this|this person|that person|the same|the topic)$", re.I)
_TOPIC = re.compile(_LEAD + r"(?:tell me (?:more |something )?about|who (?:is|was|are|were)|what (?:is|are|was)|explain|do you know(?: about)?|search for|open .{0,30}(?:about|on|of)) (?:the )?(?P<t>.{2,70}?)\W*$", re.I)
_UA = {"User-Agent": "personal-assistant/1.0"}


def _topic(history) -> str:
    for m in [m for m in reversed(history or []) if m.get("role") == "user"][:4]:
        t = _TOPIC.match(str(m.get("content") or ""))
        if t and not _IT.match(t["t"].strip()):
            return t["t"].strip()
    return ""


def wanted(text: str, history=None):
    """(subject, wikipedia only) or None."""
    text = (text or "").strip()
    m, b = _ASK.match(text), _BARE.match(text)
    if not m and not b:
        return None
    what = m["what"].strip() if m else "it"
    wiki = bool(b or re.search("wiki", m["kind"], re.I))
    if _IT.match(what):
        what = _topic(history)
    return (what, wiki) if what else None


def _wikipedia(what: str):
    try:
        r = requests.get("https://en.wikipedia.org/w/api.php", headers=_UA, timeout=6, params={
            "action": "query", "list": "search", "srsearch": what, "srlimit": 3, "format": "json"}).json()
        titles = [x["title"] for x in r["query"]["search"]]
    except (requests.RequestException, ValueError, KeyError):
        return None
    flat = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    for t in titles:                                # a page on it, not one that only mentions it
        a, b = flat(what), flat(t)
        if a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() > 0.7:
            return t, "https://en.wikipedia.org/wiki/" + requests.utils.quote(t.replace(" ", "_"))
    return None


def reply(want) -> str:
    what, wiki = want
    from tools import web_search as ws
    hit = _wikipedia(what)
    if hit:
        title, url = hit
        name = f"the Wikipedia page on {title}"
        title += " - Wikipedia"
    else:
        if wiki:
            return f"I couldn't find a Wikipedia page on {what}, sir."
        try:
            top = next(r for r in ws._web_results(what) if r.get("href", "").startswith("http"))
        except Exception:
            return f"I couldn't find a page about {what} just now, sir."
        title, url = top.get("title") or what, top["href"]
        name = f"a page about {what}, from {re.sub(r'^www[.]', '', url.split('/')[2])}"
    return f"Opening {name}, sir." if ws._show(url, title) or not ws.OPEN_SITES else f"I couldn't open {name}, sir."
