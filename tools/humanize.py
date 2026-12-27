# tools/humanize.py — make Jarvis's emails read like sir wrote them.
#
# Sir rewrote one of Jarvis's pitches by hand (brain/voice/email_sample.txt):
# shorter sentences, no dashes, a plain introduction, the reader's situation,
# the link on its own line, one offer, "Regards" and his name. Every email Jarvis
# drafts now goes through two passes:
#   1. a rewrite by the model against that sample and the strongest rules from
#      Wikipedia's "Signs of AI writing" (via the humanizer skill), and
#   2. a mechanical clean-up that does not depend on the model obeying —
#      dashes, chatbot wrappers and stock AI words.
# If the rewrite loses a link, an email address or a number, it is thrown away
# and only the mechanical pass is kept: a nicer-sounding email with a wrong
# link is worse than a stiff one with the right link.
import os
from config import OWNER, OWNER_ABOUT
import re

_SAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "brain", "voice", "email_sample.txt")

STRUCTURE = f"""How sir's emails are built (copy this shape):
1. Greeting: "Respected Sir/Ma'am," (whoever reads it).
2. Who he is, one or two short sentences: "I'm {OWNER}{f', {OWNER_ABOUT}' if OWNER_ABOUT else ''}."
3. One paragraph about the reader's situation and what this would do for them. Concrete, from their own details. Short sentences.
4. Any link on its own line.
5. One line with the offer.
5a. Use the full name of a business as it appears on its website.
6. "Regards," then "{OWNER}" on the next line. Nothing after it."""

RULES = """Rewrite the email so it reads like the sample: a person writing to one reader.
Keep every fact, name, number, link and email address exactly. Do not add any new fact.
Remove these AI-writing patterns:
- "Not X but Y" contrasts, and "it's not just X, it's Y".
- One-line closers that repeat the point; dramatic fragments.
- Run-ups like "Here's the thing", "Let's dive in", "I wanted to reach out".
- Forced lists of three where the meaning has fewer parts.
- Em dashes and en dashes. Use a full stop, comma or colon instead.
- Inflated words: crucial, pivotal, seamless, leverage, robust, enhance, showcase,
  delve, vibrant, landscape, testament, valuable, game-changer, cutting-edge, empower.
- Sales language: "in the heart of", "renowned", "stunning", "unlock", "revolutionize".
- "serves as", "boasts", "features" where "is" or "has" works.
- Chatbot leftovers: "I hope this email finds you well", "I hope this helps",
  "Feel free to reach out", "Looking forward to hearing from you", "Let me know if".
Vary sentence length. Plain words. Return ONLY the email body, no commentary."""

_DASH = re.compile(r"\s*[—–]\s*|\s+--\s+")
_RESIDUE = re.compile(
    r"^.*\b(I hope (this|you|all) .*?(finds you well|well)|I hope this helps|"
    r"Feel free to reach out|Don't hesitate to|Looking forward to hearing from you)\b.*$\n?",
    re.I | re.M)
_WORDS = {
    r"\bleverage\b": "use", r"\butilize\b": "use", r"\bseamless(ly)?\b": "smooth",
    r"\brobust\b": "reliable", r"\benhance\b": "improve", r"\bshowcase\b": "show",
    r"\bcrucial\b": "important", r"\bpivotal\b": "important",
}


def sample() -> str:
    try:
        with open(_SAMPLE, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def mechanical(text: str) -> str:
    """The clean-up that doesn't depend on the model: dashes, wrappers, stock words."""
    out = _RESIDUE.sub("", text)
    # A dash between clauses becomes a comma; a spaced dash before a short
    # trailing phrase reads fine as a comma too. URLs and words like "2-week"
    # have no spaces around their hyphens, so they are untouched.
    out = _DASH.sub(", ", out)
    out = out.replace("‑", "-")      # models emit non-breaking hyphens ("2‑week")
    for pat, rep in _WORDS.items():
        out = re.sub(pat, rep, out, flags=re.I)
    out = re.sub(r",\s*,", ",", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def _facts(text: str) -> set:
    """What a rewrite must not lose: links, email addresses, numbers."""
    return set(re.findall(r"https?://\S+|[\w.+-]+@[\w-]+\.[\w.]+|\d[\d,.]*", text))


def tells(text: str) -> list:
    """Remaining AI-writing patterns, for tests and for the model's reply."""
    found = []
    if re.search(r"[—–]", text):
        found.append("dashes")
    if re.search(r"\bnot (just|only|merely)\b.*\bbut\b|\bit'?s not .*?, it'?s\b", text, re.I):
        found.append("not X but Y")
    if _RESIDUE.search(text):
        found.append("chatbot residue")
    found += [f"word: {m}" for m in ("delve", "leverage", "seamless", "pivotal", "vibrant", "testament")
              if re.search(rf"\b{m}\b", text, re.I)]
    return found


def humanize(body: str, rewrite=None) -> str:
    """Return the email in sir's voice. `rewrite(system, user)` is the model call
    (injected so tests can run without one)."""
    body = (body or "").strip()
    if not body:
        return body
    if rewrite is None:
        from brain.llm import complete

        def rewrite(system, user):
            return complete(system, user, interface="text", max_tokens=900)
    system = f"{RULES}\n\n{STRUCTURE}\n\nSir's own email, the voice to match:\n---\n{sample()}\n---"
    try:
        candidate = (rewrite(system, body) or "").strip()
    except Exception:
        candidate = ""
    candidate = re.sub(r"^```\w*\n|\n```$", "", candidate).strip()
    # Never trade accuracy for tone: a rewrite that drops a link, an address or a
    # number is discarded.
    if not candidate or not _facts(body) <= _facts(candidate):
        candidate = body
    return mechanical(candidate)
