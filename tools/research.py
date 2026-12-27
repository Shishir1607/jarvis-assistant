# tools/research.py — "look into X and report back", done in the background.
#
# A research question takes several searches and a long read; doing that inside
# a voice turn kept sir waiting 20+ seconds with nothing to say. Borrowed from
# CyberVerse's background SubAgents: the turn answers at once ("I'll report
# back"), the work runs on its own thread, and the report arrives in the shared
# conversation (and on every connected device) when it is ready.
import json
from config import OWNER
import re
import threading
from concurrent.futures import ThreadPoolExecutor

_deliver = []          # set by the web interface: fn(title, text)
_running = set()
MAX_PARALLEL = 2


def on_report(fn) -> None:
    _deliver.append(fn)


def _queries(topic: str) -> list:
    """Two or three focused searches for the topic (a cheap model call)."""
    from brain.llm import complete
    try:
        raw = complete("Return ONLY a JSON list of 3 short web search queries that together "
                       "would answer the research question. No commentary.", topic,
                       interface="text", max_tokens=700)
        found = json.loads(re.search(r"\[.*\]", raw, re.S).group(0))
        qs = [str(q).strip() for q in found if str(q).strip()][:3]
        return qs or [topic]
    except Exception:
        return [topic]


def _work(topic: str) -> str:
    from brain.llm import complete
    from tools.web_search import search
    queries = _queries(topic)
    with ThreadPoolExecutor(max_workers=3) as pool:
        material = list(pool.map(search, queries))
    corpus = "\n\n".join(material)[:11000]
    report = complete(
        f"You are Jarvis, writing a short research note for sir ({OWNER}). Use ONLY the "
        "material given. At most 250 words: a one-line answer first, then up to 6 bullets "
        "with the key facts. Name the site for each fact and put the links at the end. No "
        "tables. If the material does not answer the question, say so plainly.",
        f"Research question: {topic}\n\nMaterial:\n{corpus}", interface="text", max_tokens=1400)
    return report.strip() or "I could not put a report together from what I found, sir."


def _run(topic: str) -> None:
    try:
        text = _work(topic)
    except Exception as e:
        text = f"The research on '{topic}' failed ({type(e).__name__}), sir."
    finally:
        _running.discard(topic.lower())
    for fn in _deliver:
        try:
            fn(f"Research: {topic}", text)
        except Exception:
            pass


def start(topic: str) -> str:
    topic = " ".join((topic or "").split())[:200]
    if not topic:
        return "No research topic was given."
    if topic.lower() in _running:
        return f"Research on '{topic}' is already under way; the report will appear when ready."
    if len(_running) >= MAX_PARALLEL:
        return "Two research jobs are already running; tell sir to wait for those first."
    _running.add(topic.lower())
    threading.Thread(target=_run, args=(topic,), daemon=True, name="research").start()
    return (f"Started researching '{topic}' in the background. Tell sir in one short sentence "
            f"that you will report back in a minute or two. Do not answer the topic now.")
