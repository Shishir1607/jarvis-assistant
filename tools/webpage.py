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
# "... and tell me about him" (the page opened and he said nothing about him)
_AND_TELL = re.compile(r",? (?:and|then) (?:then )?(?:(?:tell|read|show) me|explain|summari[sz]e|read)\b.*$", re.I | re.S)
# "Tell me something about X and open the Google webpage": the same two things, the other way round
_TELL_FIRST = re.compile(_LEAD + r"(?:tell me (?:something |more |a (?:bit|little) )?about|explain|what (?:is|are)|who (?:is|was)) (?P<what>.{2,80}?),? (?:and|then) (?:then )?"
                         r"(?:open|show me|bring up|pull up) (?:me )?(?:up )?(?:an? |the |its |his |her |some )?(?P<kind>(?:google |good |nice |wikipedia |wiki )?(?:web ?)?(?:page|article|website|site))s?(?: (?:about|on|for) (?:it|him|her|that|them|this))?(?: (?:in|on) (?:google )?chrome)?(?: please| now| jarvis| sir)*\W*$", re.I)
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
    both = _TELL_FIRST.match(text)
    if both and not re.match(r"(?:my|our|your)\b", both["what"], re.I):
        what = _topic(history) if _IT.match(both["what"].strip()) else re.sub(r"^the (?=[a-z])", "", both["what"].strip())
        return (what, bool(re.search("wiki", both["kind"], re.I)), True) if what else None
    text, tell = _AND_TELL.sub("", text), bool(_AND_TELL.search(text))
    m, b = _ASK.match(text), _BARE.match(text)
    if not m and not b:
        return None
    what = m["what"].strip() if m else "it"
    wiki = bool(b or re.search("wiki", m["kind"], re.I))
    if _IT.match(what):
        what = _topic(history)
    return ((what, wiki, True) if tell else (what, wiki)) if what else None


def _summary(url: str) -> str:
    """The first sentences of that Wikipedia page, in its own words."""
    try:
        r = requests.get("https://en.wikipedia.org/api/rest_v1/page/summary/" + url.rsplit("/wiki/", 1)[1], headers=_UA, timeout=6).json()
        text = re.sub(r"\s*\([^()]*\)", "", str(r.get("extract") or "")).strip()
    except (requests.RequestException, ValueError, IndexError):
        return ""
    said = ""
    for s in re.split(r"(?<=[a-z0-9\]][.!?]) (?=[A-Z])", text)[:4]:
        if said and len(said) + len(s) > 420:
            break
        said += (" " if said else "") + s
    return said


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
    what, wiki = want[:2]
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
    done = f"Opening {name}, sir." if ws._show(url, title) or not ws.OPEN_SITES else f"I couldn't open {name}, sir."
    if len(want) < 3:
        return done
    about = _summary(url) if hit else ""
    return f"{done} {about}" if about else f"{done} I couldn't read it out just now, so it is there for you to read."
