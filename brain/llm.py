# brain/llm.py
# The brain: any OpenAI-compatible provider, with a manual function-calling
# agent loop. The model itself decides when to call tools — no keyword routing.
#
# Groq, Cerebras, OpenRouter, Google Gemini and local Ollama all expose the same
# /chat/completions dialect, so one thin `requests` client speaks to all of them.
# config.BRAIN_CHAIN lists them in preference order; the moment one errors or
# exhausts its free quota we fall forward to the next, which is a different
# quota bucket entirely. No new dependency — `requests` was already installed.
import json
import os
import re
import time

import requests

from config import (
    BRAIN_CHAIN, PROVIDERS, MAX_TOKENS, MAX_TOKENS_TEXT, MAX_TOOL_HOPS,
    get_system_prompt,
)
from brain import cards, lean
from brain.tools_schema import TOOL_SCHEMAS, execute_tool

# Connect fast — a dead provider should not stall the chain — but allow a long
# read, since a 70B model streaming a full answer legitimately takes a while.
TIMEOUT = (10, 120)
# How long a model may stay silent before the next one is asked. Gemini kept a question waiting 74 s.
SILENCE = {"groq": 15, "gemini": 12}
SILENCE_OTHER = 15


def _patience(brain) -> tuple:
    return (5, SILENCE.get(brain.provider, SILENCE_OTHER))

# Most characters of a single tool result fed back into the conversation.
# ~1,500 tokens: enough for a real file slice or search result, small enough
# that a two-call turn stays under the free tier's 8,000 tokens a minute.
TOOL_RESULT_MAX = 6000


# ── tool declarations: provider-neutral schemas -> OpenAI function format ─────
OPENAI_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": t["name"],
            "description": t["description"],
            "parameters": t.get("parameters") or {"type": "object", "properties": {}},
        },
    }
    for t in TOOL_SCHEMAS
]


# ── the provider chain ────────────────────────────────────────────────────────
class Brain:
    """One entry in the fallback chain: a provider plus a model on it."""

    def __init__(self, provider: str, model: str):
        self.provider = provider
        self.model = model
        base_url, key_env = PROVIDERS[provider]
        self.base_url = base_url.rstrip("/")
        self.api_key = os.getenv(key_env, "") if key_env else ""
        self.needs_key = bool(key_env)

    @property
    def usable(self) -> bool:
        """Ollama needs no key; every hosted provider is skipped without one."""
        return bool(self.api_key) or not self.needs_key

    def __str__(self) -> str:
        return f"{self.provider}:{self.model}"

    def headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        if self.provider == "openrouter":
            # OpenRouter asks callers to identify themselves; doing so also
            # unlocks its higher free-tier rate limits.
            h["HTTP-Referer"] = "https://github.com/"
            h["X-Title"] = "Jarvis"
        return h


def _build_chain() -> list:
    chain = []
    for entry in BRAIN_CHAIN:
        provider, _, model = entry.partition(":")
        if provider not in PROVIDERS or not model:
            print(f"[Jarvis] Ignoring malformed brain chain entry: '{entry}'")
            continue
        brain = Brain(provider, model)
        if brain.usable:
            chain.append(brain)
    return chain


_chain = None


def chain() -> list:
    """The usable providers, built once per run — keys don't change mid-run."""
    global _chain
    if _chain is None:
        _chain = _build_chain()
    return _chain


# Once an entry is dead it is skipped entirely rather than re-probed on every later fall-forward,
# which would burn a wasted request and a timeout on each command for the rest of the run. Transient
# blips never mark an entry dead — see STICKY_STATUSES.
_idx = 0
_tier = "standard"     # how demanding this turn is (brain/tiers.py): which entries come first


def set_tier(tier: str) -> None:
    global _tier
    _tier = tier if tier in ("light", "standard", "heavy") else "standard"


def _order() -> list:
    """Chain indexes in the order this turn should try them: the tier's preferred entries
    first, then the rest in chain order."""
    c = chain()
    first = []
    from brain.tiers import preferred
    names = [str(b) for b in c]
    first = [names.index(w) for w in preferred(_tier) if w in names]
    return first + [i for i in range(len(c)) if i not in first]
_dead = set()

NO_BRAIN = (
    "I have no brain configured, sir. Add a free GROQ_API_KEY to jarvis/.env — "
    "one is issued instantly at console.groq.com/keys."
)
ALL_DOWN = "I'm having trouble reaching any of my models at the moment, sir."


# ── rate limits: wait, bench, or retire ──────────────────────────────────────
# A 429 used to retire the model for the rest of the session. Groq's own 429
# says otherwise: measured, it sent `retry-after: 3` — three SECONDS — with 995
# of the model's 1,000 daily requests still unused. The limit that fired was
# tokens-per-MINUTE, and it refills continuously. So one busy minute was costing
# the best model until restart, and every later turn ran on a weaker one.
#
# The response says how long to wait, so the chain now honours it:
SHORT_WAIT   = 10     # up to this: wait in place, keep the better model
COOLDOWN_MAX = 120    # up to this: bench it, fall forward, bring it back later
                      # beyond this: the DAY's quota — benched for as long as asked
# A daily-quota 429 used to retire the model until restart. Groq's daily window rolls, so the model
# is benched for the wait it names, or DAY_BENCH when it names none, and climbs back on its own.
DAY_BENCH    = 1800
FAIL_BENCH   = 120    # after an HTTP error from the provider itself (not 429)
BLIP_BENCH   = 45     # after a timeout, dropped connection or empty reply

_cooldown = {}        # chain index -> time.monotonic() when it is eligible again


def _retry_after(e: Exception):
    """Seconds the provider asked us to wait on a 429, or None."""
    if not (isinstance(e, requests.HTTPError) and e.response is not None
            and e.response.status_code == 429):
        return None
    try:
        return float(e.response.headers.get("retry-after"))
    except (TypeError, ValueError):
        return None


def _decide(e: Exception, idx: int, clean: bool, retried: set) -> tuple:
    """
    One failure, one decision, shared by the streaming and non-streaming paths:
      ("wait", seconds)            sleep, then retry the same entry
      ("retry",)                   retry the same entry immediately
      ("advance", sticky, bench)   fall forward; retire if sticky, else bench
    """
    if isinstance(e, NoRoom):
        if e.wait <= _worth_waiting(idx) and clean and idx not in retried:
            return ("wait", e.wait)
        return ("advance", False, e.wait)
    if isinstance(e, requests.exceptions.ReadTimeout):
        return ("advance", False, FAIL_BENCH)      # silent once is silent twice: never wait for it again
    ra = _retry_after(e)
    if ra is not None:
        if ra <= _worth_waiting(idx) and clean and idx not in retried:
            return ("wait", ra)
        return ("advance", False, ra)       # benched, never retired: it comes back
    if (isinstance(e, requests.HTTPError) and e.response is not None
            and e.response.status_code == 429):
        return ("advance", False, DAY_BENCH)
    if _is_too_large(e):
        return ("advance", False, 0, "size")   # not the model's fault: never retire it
    if clean and idx not in retried and _is_transient(e):
        return ("retry",)
    sticky = not _is_transient(e)
    rest = 0 if sticky else (FAIL_BENCH if isinstance(e, requests.HTTPError) else BLIP_BENCH)
    return ("advance", sticky, rest)


class NoRoom(RuntimeError):
    """This model has used up its minute (brain/lean.py keeps count), so asking it is a wasted trip."""

    def __init__(self, wait: float):
        super().__init__(f"free again in {wait:.0f}s")
        self.wait = wait


def _worth_waiting(idx: int) -> float:
    """Seconds worth waiting for this model. Hardly any while another good one is free: he hears silence."""
    now = time.monotonic()
    c = chain()
    others = [i for i in _order()[:4] if i < len(c) and i != idx and i not in _dead and _cooldown.get(i, 0) <= now]
    return SHORT_WAIT if not others else 6 if _tier == "heavy" else 2


def _check_room(brain, body: dict) -> dict:
    if brain.provider in TPM_LIMIT:
        from brain import lean
        wait = lean.wait_for(str(brain), estimate_tokens(body) * 0.88 + body.get("max_tokens", 0))
        if wait > 0:
            raise NoRoom(wait)
    return body


def _climb():
    """
    At the start of each new request, return to the best entry available —
    so a model benched for a minute is used again once the minute has passed,
    instead of the chain only ever moving downhill.
    """
    global _idx
    now = time.monotonic()
    for i in _order():
        if i not in _dead and _cooldown.get(i, 0) <= now:
            _idx = i
            return


def _current():
    """The entry to use now: the pointer, moved to the best live entry if the
    one it names has since died."""
    global _idx
    c = chain()
    if not c:
        return None
    if _idx >= len(c) or _idx in _dead:
        alive = [i for i in _order() if i not in _dead]
        if not alive:
            return None
        _idx = alive[0]
    return c[_idx]


def is_brain_alive() -> bool:
    """True if some provider in the chain has a key and actually answers."""
    global _idx
    for i, brain in enumerate(chain()):
        try:
            r = requests.get(f"{brain.base_url}/models", headers=brain.headers(), timeout=TIMEOUT)
            if r.ok:
                _idx = i          # start on the first provider that responded
                return True
        except Exception:
            continue
    return False


def budget(interface: str = "voice") -> int:
    """Output cap for this interface. Spoken replies stay short; read ones don't."""
    return MAX_TOKENS if interface == "voice" else MAX_TOKENS_TEXT


# Gemini rejects any tool call it did not generate itself: it demands its own
# thought_signature on every function call in the history. So when the chain
# fell forward to Gemini MID-TURN — after a Groq model had already called a tool
# — every request came back HTTP 400. The last fallback failed at exactly the
# moment it was needed. Gemini accepts a documented placeholder for calls that
# came from elsewhere; it is applied to a copy, only when talking to Gemini, so
# no other provider ever sees a field it does not recognise.
_GEMINI_FOREIGN_SIGNATURE = "skip_thought_signature_validator"


def _adapt(messages: list, brain: Brain) -> list:
    if brain.provider != "gemini":
        return messages
    out = []
    for m in messages:
        if m.get("role") == "assistant" and m.get("tool_calls"):
            calls = []
            for c in m["tool_calls"]:
                sig = ((c.get("extra_content") or {}).get("google") or {}).get("thought_signature")
                if not sig:
                    c = {**c, "extra_content": {"google": {
                        "thought_signature": _GEMINI_FOREIGN_SIGNATURE}}}
                calls.append(c)
            m = {**m, "tool_calls": calls}
        out.append(m)
    return out


def _payload(messages: list, with_tools: bool, stream: bool, brain: Brain,
             max_tokens: int = None) -> dict:
    body = {
        "model": brain.model,
        "messages": _adapt(messages, brain),
        "max_tokens": max_tokens or MAX_TOKENS,
        "stream": stream,
    }
    if with_tools:
        # A list means "only these" — the per-turn selection from toolsets.py.
        # Sending all 44 schemas cost ~4,600 tokens a request against an 8,000
        # tokens-per-minute free tier, which made every tool-using turn 429.
        body["tools"] = with_tools if isinstance(with_tools, list) else OPENAI_TOOLS
        body["tool_choice"] = "auto"
    if "gpt-oss" in brain.model:
        # Default "medium" reasoning made a searched answer take 16 s and spent
        # the minute's tokens thinking. "low" is ample for an assistant's turns.
        body["reasoning_effort"] = "low"
    elif brain.provider == "openrouter":
        # OpenRouter's own form of the same setting. Nemotron spent a whole
        # turn's allowance thinking over three search results and returned
        # nothing at all.
        body["reasoning"] = {"effort": "low"}
    elif "hydrogen" in brain.model:
        # Its thinking is billed inside max_tokens: a searched answer stopped mid-sentence
        # and two others came back empty. Think less, and leave room to finish.
        body["reasoning_effort"] = "low"
        body["max_tokens"] += 2500
    limit = TPM_LIMIT.get(brain.provider)
    if limit:
        # Groq counts max_tokens against its 8,000 tokens-a-minute ceiling BEFORE answering. Fit the
        # allowance to what is left; if too little is left, this provider is skipped.
        room = limit - estimate_tokens(body) - 200
        if room < MIN_REPLY_TOKENS:
            # Before skipping the best free model (61 skips in the server log, each
            # one a slower, weaker answer), drop the oldest turns of the chat.
            body["messages"] = _drop_old_turns(
                body["messages"], int((MIN_REPLY_TOKENS - room) * 3.6) + 200)
            room = limit - estimate_tokens(body) - 200
        if room < MIN_REPLY_TOKENS:
            body["messages"] = _trim_tool_result(
                body["messages"], int((MIN_REPLY_TOKENS - room) * 3.6) + 200)
            room = limit - estimate_tokens(body) - 200
        if room < MIN_REPLY_TOKENS:
            raise RequestTooLarge(f"{brain} needs ~{limit - room} tokens of {limit}")
        body["max_tokens"] = min(body["max_tokens"], room)
    return body


TOOL_RESULT_MIN = 1800     # a result cut shorter than this no longer answers anything


def _trim_tool_result(messages: list, chars: int) -> list:
    """Cut `chars` characters from the end of the longest tool results, longest first."""
    out = [dict(m) for m in messages]
    while chars > 0:
        big = max((m for m in out if m.get("role") == "tool" and isinstance(m.get("content"), str)),
                  key=lambda m: len(m["content"]), default=None)
        spare = len(big["content"]) - TOOL_RESULT_MIN if big else 0
        if spare <= 0:
            break
        cut = min(spare, chars)
        big["content"] = big["content"][:len(big["content"]) - cut]
        chars -= cut
    return out


def _drop_old_turns(messages: list, chars: int) -> list:
    """Remove whole old turns (a user message and what followed it) from the middle
    of the request, oldest first, until about `chars` characters are saved. The
    system prompt and the current turn, with its tool calls, are never touched."""
    if len(messages) < 3 or messages[0].get("role") != "system":
        return messages
    last_user = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=0)
    starts = [i for i in range(1, last_user) if messages[i].get("role") == "user"]
    drop, saved = set(), 0
    for n, st in enumerate(starts):
        if saved >= chars:
            break
        end = starts[n + 1] if n + 1 < len(starts) else last_user
        for i in range(st, end):
            drop.add(i)
            saved += len(json.dumps(messages[i], ensure_ascii=False))
    return [m for i, m in enumerate(messages) if i not in drop] if drop else messages


# Per-request token ceilings on free tiers (prompt + max_tokens must fit).
TPM_LIMIT = {"groq": 8000}
MIN_REPLY_TOKENS = 700     # gpt-oss reasons inside max_tokens; less than this comes back empty


class RequestTooLarge(RuntimeError):
    """This request cannot fit the provider's per-request ceiling; skip the provider."""


def estimate_tokens(body: dict) -> int:
    """Rough token count of a request: ~3.6 characters a token for English + JSON."""
    size = len(json.dumps(body.get("messages", []), ensure_ascii=False))
    size += len(json.dumps(body.get("tools", []), ensure_ascii=False))
    return int(size / 3.6)


# ── message assembly ──────────────────────────────────────────────────────────
NEWS_HINT = ("\n\n[The full list is also on screen. In your reply give the top 3 to 5 "
             "headlines as short bullets: headline as written, publication, date in brackets. "
             "Nothing that is not in the items.]")

NEWS_SECTION_HINT = ("\n\n[The full list is also on screen. In your reply put a line '{0}:' "
                     "then the top 3 of these headlines as short bullets: headline as written, "
                     "publication, date in brackets. Keep the {0} items separate from any other "
                     "section. Nothing that is not in the items.]")
_NEWS_SECTIONS = {"india national news today": "National", "world news today": "International"}

HISTORY_CHARS = 7000     # ~1,900 tokens of earlier conversation, newest kept first
TURN_CHARS = 1200         # a long old reply (a news roundup) is cut to its opening


def _to_messages(history: list, user_input: str, interface: str, tools=None) -> list:
    msgs = [{"role": "system", "content": lean.prompt(get_system_prompt(interface), tools, user_input)}]  # fresh time every call
    kept, used = [], 0
    most = lean.HISTORY.get(_tier, HISTORY_CHARS) if tools is not None else HISTORY_CHARS
    for m in reversed(history):
        role = "assistant" if m["role"] == "assistant" else "user"
        text = m["content"] or ""
        if len(text) > TURN_CHARS:
            text = text[:TURN_CHARS] + " […]"
        if used + len(text) > most and len(kept) >= 2:       # what was just said is always there
            break
        kept.append({"role": role, "content": text})
        used += len(text)
    older = history[:len(history) - len(kept)]
    if older:
        from brain import summary
        note = summary.current(older)
        if note:
            msgs[0]["content"] += f"\n\nEarlier in today's conversation (summary): {note}"
        summary.refresh(older)
    msgs.extend(reversed(kept))
    msgs.append({"role": "user", "content": user_input})
    return msgs


def _accumulate_tool_calls(acc: dict, deltas: list) -> None:
    """
    Streamed tool calls arrive fragmented: the name in one chunk, the JSON
    arguments dribbled out across several more, each tagged with its `index`.
    Stitch them back together per index.
    """
    for tc in deltas:
        slot = acc.setdefault(tc.get("index", 0),
                              {"id": "", "name": "", "args": "", "extra": {}})
        if tc.get("id"):
            slot["id"] = tc["id"]
        fn = tc.get("function") or {}
        if fn.get("name"):
            slot["name"] += fn["name"]
        if fn.get("arguments"):
            slot["args"] += fn["arguments"]
        # Some providers hang opaque state off a tool call that must be echoed
        # back verbatim on the next turn — Gemini rejects the whole request with
        # HTTP 400 if its `extra_content.google.thought_signature` is dropped.
        # Carry through every key we don't own rather than special-casing one
        # provider; anything unrecognised is the provider's business, not ours.
        for key, value in tc.items():
            if key not in ("index", "id", "type", "function"):
                slot["extra"][key] = value


def _finish_tool_calls(acc: dict) -> list:
    """Turn the accumulator into OpenAI tool_call dicts, in arrival order."""
    calls = []
    for i in sorted(acc):
        slot = acc[i]
        if not slot["name"]:
            continue
        call = {
            "id": slot["id"] or f"call_{i}",
            "type": "function",
            "function": {"name": slot["name"], "arguments": slot["args"] or "{}"},
        }
        call.update(slot["extra"])          # provider state, echoed back untouched
        calls.append(call)
    return calls


# ── tool calls written as text ────────────────────────────────────────────────
# Some models (Qwen/Llama-style) occasionally emit a tool call as plain content —
# `<tool_call><function=list_dir><parameter=path>x</parameter></function></tool_call>`
# — instead of through the API's tool_calls field. Streamed straight through,
# that XML reached the screen and the tool never ran (msgs 540, 544). Text from
# the first marker onward is held back, then parsed into a real call.
_TEXT_CALL_MARKERS = ("<tool_call", "<function=")
_FUNCTION_RE = re.compile(r"<function=([\w.\-]+)\s*>(.*?)</function>", re.S)
_PARAM_RE = re.compile(r"<parameter=([\w.\-]+)\s*>(.*?)</parameter>", re.S)


def _safe_cut(text: str) -> int:
    """Index up to which `text` is safe to show: stops at a tool-call marker, and
    also withholds a trailing fragment that might be the start of one ("<tool_")."""
    cut = len(text)
    for marker in _TEXT_CALL_MARKERS:
        i = text.find(marker)
        if i != -1:
            cut = min(cut, i)
    for marker in _TEXT_CALL_MARKERS:
        for n in range(min(len(marker) - 1, cut), 0, -1):
            if text[:cut].endswith(marker[:n]):
                cut -= n
                break
    return cut


def _parse_text_calls(text: str) -> list:
    """OpenAI-style tool_calls recovered from textual `<function=...>` blocks."""
    calls = []
    for n, (name, body) in enumerate(_FUNCTION_RE.findall(text)):
        args = {k: v.strip() for k, v in _PARAM_RE.findall(body)}
        calls.append({"id": f"text_call_{n}", "type": "function",
                      "function": {"name": name, "arguments": json.dumps(args)}})
    return calls


# ── the network calls, with fall-forward across the chain ─────────────────────
def _advance(failed_idx: int, tried: set, why: str, sticky: bool = False,
             bench: float = 0, size: bool = False) -> bool:
    """
    Move to the best entry not yet tried on this call. Returns False when the
    chain is exhausted. A `sticky` failure (key rejected, day's quota gone)
    retires the entry for the session; a `bench` only sets it aside until the
    provider's stated wait has passed. A `size` failure skips every entry of the
    same provider for this call: they share one ceiling, so trying the next
    Groq model with the same oversized request only adds a wasted round trip.
    """
    global _idx
    tried.add(failed_idx)
    prov = chain()[failed_idx].provider
    if size and prov in TPM_LIMIT:
        tried.update(i for i, b in enumerate(chain()) if b.provider == prov)
    if sticky:
        _dead.add(failed_idx)
    elif bench:
        _cooldown[failed_idx] = time.monotonic() + bench
    now = time.monotonic()
    open_ = [i for i in _order() if i not in tried and i not in _dead]
    # Prefer entries that are not themselves benched; fall back to them only if
    # nothing else is left, since a bench may well have expired in practice.
    ready = [i for i in open_ if _cooldown.get(i, 0) <= now]
    candidates = ready or open_
    if not candidates:
        return False
    failed, _idx = chain()[failed_idx], candidates[0]
    note = (" (retired for this session)" if sticky
            else f" (benched {bench:.0f}s — will be used again after)" if bench else "")
    print(f"[Jarvis] '{failed}' failed ({why}){note} — switching to '{_current()}'.")
    return True


def _why(e: Exception) -> str:
    if isinstance(e, requests.HTTPError) and e.response is not None:
        return f"HTTP {e.response.status_code}"
    return type(e).__name__


# Failures that say "this entry is finished for today" — no point retrying it.
# Everything else (a malformed tool call the provider rejected, a 5xx, a dropped
# connection) is a blip: Groq was measured emitting an occasional
# "Failed to parse tool call arguments as JSON" 400 roughly once in a dozen
# calls on an otherwise perfect model. Falling forward permanently on one of
# those would strand the whole session on a weaker model, so those get one
# immediate retry on the same entry first.
STICKY_STATUSES = {401, 402, 403, 404, 429}


class EmptyCompletion(RuntimeError):
    """
    The provider answered 200 and said nothing — no text, no tool call.

    Not hypothetical: Groq's gpt-oss models are reasoners whose chain of thought
    is billed against max_tokens, so a long enough deliberation hits the cap and
    returns finish_reason='length' with content=''. Measured directly — at
    max_tokens=30 the reasoning consumed all 30 and the content came back empty;
    at 300 the same prompt answered fine.

    Treated as a failure because that is what it is. The alternative is what used
    to happen: sir asks a question and gets a completely blank reply, with no
    error anywhere to explain it.
    """


def _is_too_large(e: Exception) -> bool:
    """HTTP 413, or our own pre-check: over the model's per-request token ceiling."""
    return isinstance(e, RequestTooLarge) or (
        isinstance(e, requests.HTTPError) and e.response is not None
        and e.response.status_code == 413)


def _is_transient(e: Exception) -> bool:
    if isinstance(e, EmptyCompletion):
        return True          # worth one retry, then the next provider
    if isinstance(e, requests.HTTPError) and e.response is not None:
        return e.response.status_code not in STICKY_STATUSES
    return True          # timeouts and connection errors are worth one retry


def _stream_model(messages, with_tools, max_tokens=None, _tried=None, _retried=None):
    """
    Stream from the current provider. Yields:
      ('text',  str)          - an incremental text delta, forward immediately
      ('done',  (txt, calls)) - the finished turn: full text + any tool calls
      ('error', str)          - every provider in the chain failed
    On any failure, falls forward to the next provider — a fresh quota bucket is
    worth trying immediately, whereas re-hitting a rate-limited one rarely helps.
    A failure after partial text has already streamed is rare (errors surface
    before content in practice) and is not specially reconciled: the next
    provider's output simply continues.
    """
    if _tried is None:
        _climb()            # a benched model returns once its wait has passed
    _tried = _tried if _tried is not None else set()
    _retried = _retried if _retried is not None else set()
    brain = _current()
    if brain is None:
        yield ("error", ALL_DOWN if chain() else NO_BRAIN)
        return

    full_text = ""
    shown = 0                    # characters of full_text already yielded
    tool_acc = {}
    asked_at = time.monotonic()
    try:
        with requests.post(
            f"{brain.base_url}/chat/completions",
            headers=brain.headers(),
            json=_check_room(brain, _payload(messages, with_tools, True, brain, max_tokens)),
            stream=True,
            timeout=_patience(brain),
        ) as r:
            lean.note(str(brain), getattr(r, "headers", None))
            r.raise_for_status()
            # requests follows RFC 2616 and assumes ISO-8859-1 for any text/*
            # response that does not name a charset — and SSE never does. The
            # payload is UTF-8, so every em dash, rupee sign and curly quote in
            # a streamed reply was arriving mangled ("sir â target year").
            # The persona uses em dashes constantly, so this corrupted most
            # replies in every interface at once.
            r.encoding = "utf-8"
            for line in r.iter_lines(decode_unicode=True):
                if not full_text and not tool_acc and time.monotonic() - asked_at > _patience(brain)[1]:
                    # Nemotron streamed its thinking for a minute, then nothing: bytes are not an answer.
                    raise requests.exceptions.ReadTimeout(f"{brain} has said nothing yet")
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                text = delta.get("content")
                if text:
                    full_text += text
                    cut = _safe_cut(full_text)
                    if cut > shown:
                        yield ("text", full_text[shown:cut])
                        shown = cut
                if delta.get("tool_calls"):
                    _accumulate_tool_calls(tool_acc, delta["tool_calls"])
        calls = _finish_tool_calls(tool_acc)
        cut = _safe_cut(full_text)
        if cut == len(full_text) and len(full_text) > shown:
            yield ("text", full_text[shown:])        # a harmless trailing "<"
        if cut < len(full_text):                      # a textual tool call
            calls = calls or _parse_text_calls(full_text[cut:])
            full_text = full_text[:cut]
        if not full_text.strip() and not calls:
            raise EmptyCompletion(f"{brain} returned no content")
        yield ("done", (full_text, calls))
    except Exception as e:
        idx = chain().index(brain)
        # Retrying is only safe if nothing has been emitted yet — re-running the
        # stream after partial output would duplicate it on screen.
        clean = not full_text and not tool_acc
        act = _decide(e, idx, clean, _retried)
        if act[0] in ("wait", "retry"):
            _retried.add(idx)
            if act[0] == "wait":
                print(f"[Jarvis] '{brain}' is rate-limited for {act[1]:.0f}s — waiting "
                      f"rather than dropping to a weaker model.")
                time.sleep(act[1] + 0.25)
            else:
                print(f"[Jarvis] '{brain}' hiccuped ({_why(e)}) — retrying once.")
            yield from _stream_model(messages, with_tools, max_tokens, _tried, _retried)
            return
        if not clean:
            # Text already reached the screen. Letting the next model carry on
            # spliced two models' half-answers into one reply (msg 538), so stop
            # here and say so; the next turn starts fresh on a working model.
            _advance(idx, set(_tried), _why(e), sticky=act[1], bench=act[2])
            yield ("error", " … my connection to the model dropped there, sir. "
                            "Please ask again.")
            return
        if _advance(idx, _tried, _why(e), sticky=act[1], bench=act[2], size=len(act) > 3):
            yield from _stream_model(messages, with_tools, max_tokens, _tried, _retried)
            return
        yield ("error", ALL_DOWN)


def _call_model(messages, with_tools, max_tokens=None, _tried=None, _retried=None):
    """Non-streaming completion. Returns (text, error_message_or_None)."""
    if _tried is None:
        _climb()            # a benched model returns once its wait has passed
    _tried = _tried if _tried is not None else set()
    _retried = _retried if _retried is not None else set()
    brain = _current()
    if brain is None:
        return "", (ALL_DOWN if chain() else NO_BRAIN)
    try:
        r = requests.post(
            f"{brain.base_url}/chat/completions",
            headers=brain.headers(),
            json=_payload(messages, with_tools, False, brain, max_tokens),
            timeout=TIMEOUT,
        )
        r.raise_for_status()
        text = r.json()["choices"][0]["message"].get("content") or ""
        if not text.strip():
            raise EmptyCompletion(f"{brain} returned no content")
        return text, None
    except Exception as e:
        idx = chain().index(brain)
        act = _decide(e, idx, True, _retried)       # nothing emitted: always clean
        if act[0] in ("wait", "retry"):
            _retried.add(idx)
            if act[0] == "wait":
                print(f"[Jarvis] '{brain}' is rate-limited for {act[1]:.0f}s — waiting "
                      f"rather than dropping to a weaker model.")
                time.sleep(act[1] + 0.25)
            else:
                print(f"[Jarvis] '{brain}' hiccuped ({_why(e)}) — retrying once.")
            return _call_model(messages, with_tools, max_tokens, _tried, _retried)
        if _advance(idx, _tried, _why(e), sticky=act[1], bench=act[2], size=len(act) > 3):
            return _call_model(messages, with_tools, max_tokens, _tried, _retried)
        return "", ALL_DOWN


# ── the agent loop ────────────────────────────────────────────────────────────
def call_specific(brain: Brain, messages: list, max_tokens: int = None, wait: float = 0) -> tuple:
    """
    One non-streaming call to a NAMED entry, bypassing the chain entirely.
    The council needs this: it polls several specific models deliberately, so
    silently falling forward to a different one would defeat the whole point.
    Returns (text, error_or_None); never raises.
    """
    try:
        r = requests.post(
            f"{brain.base_url}/chat/completions",
            headers=brain.headers(),
            json=_payload(messages, False, False, brain, max_tokens),   # low thinking, fits limits
            timeout=(5, wait) if wait else TIMEOUT,
        )
        r.raise_for_status()
        return (r.json()["choices"][0]["message"].get("content") or "").strip(), None
    except Exception as e:
        return "", _why(e)


def _agent_stream(user_input: str, history: list, on_tool=None, interface: str = "voice",
                  on_tool_result=None):
    """
    Core agent loop, with real token-by-token streaming from the model.
    Yields ('meta', tool_name) when a tool runs and ('token', text) for
    incremental answer text. Shared by run_agent and stream_final.
    `interface` ("voice" or "text") controls response style — voice replies stay
    short and spoken-friendly; text interfaces (CLI, web) get properly detailed,
    structured answers, since they're read rather than heard.
    """
    cards.clear()
    # Only the tools this request could plausibly need — see brain/toolsets.py
    # for the measurement that made this necessary.
    from brain.toolsets import select, schemas_for, forced_tools, turn_hint
    turn_tools = schemas_for(select(user_input, history), OPENAI_TOOLS) or OPENAI_TOOLS
    messages = _to_messages(history, user_input, interface, turn_tools)
    room = lean.reply_room(user_input, _tier, budget(interface))
    hint = turn_hint(user_input, history=history) + lean.length(user_input, _tier)
    if hint and messages and messages[-1].get("role") == "user" \
            and isinstance(messages[-1].get("content"), str):
        messages[-1] = {**messages[-1], "content": messages[-1]["content"] + hint}
    forced = [{"id": f"forced_{i}", "type": "function",
               "function": {"name": n, "arguments": json.dumps(a)}}
              for i, (n, a) in enumerate(forced_tools(user_input, history))]
    have = {t["function"]["name"] for t in turn_tools}
    turn_tools = turn_tools + [t for t in OPENAI_TOOLS if t["function"]["name"] in
                               {c["function"]["name"] for c in forced} - have]

    used_tools = False
    answered = ""          # a full answer already spoken this turn, if any
    for hop in range(MAX_TOOL_HOPS):
        text, calls, spoke = "", [], False
        held = []          # this hop's words, held back while a repeat is possible
        if hop == 0 and forced:
            calls = forced      # rates, prices, news, screen: look first, then answer
            # Already done for this turn. Left on offer, the model answered
            # "good morning", called a tool again and answered a second
            # time: the greeting came out twice. Searches stay, since a
            # second search with a sharper query can genuinely help.
            done = {c["function"]["name"] for c in forced} - {"web_search", "news_search"}
            turn_tools = [t for t in turn_tools if t["function"]["name"] not in done] or False
        else:
            for kind, payload in _stream_model(messages, turn_tools, room):
                if kind == "text":
                    spoke = spoke or bool(payload.strip())
                    if answered:
                        held.append(payload)
                    else:
                        yield ("token", payload)
                elif kind == "done":
                    text, calls = payload
                elif kind == "error":
                    yield ("token", payload)
                    return
            if held:
                again = "".join(held)
                # A model that answered, called one more tool and answered
                # again spoke both: "You are viewing the Jarvis desktop... The
                # screen displays the Jarvis dashboard...". A second
                # answer is spoken only if it adds something new.
                if _same_answer(answered, again):
                    print("[Jarvis] dropped a second answer that repeated the first")
                else:
                    yield ("token", ("\n\n" if not again.startswith("\n") else "") + again)
            elif spoke and calls and len((text or "").strip()) >= 80:
                answered = text

        if not calls:
            if spoke or (text or "").strip() or not used_tools:
                return  # plain text was already streamed above — turn complete
            break
        used_tools = True

        # record the model's tool-call turn, then run each tool
        messages.append({"role": "assistant", "content": text or None, "tool_calls": calls})
        for call in calls:
            name = call["function"]["name"]
            try:
                args = json.loads(call["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {}
            if on_tool:
                on_tool(name, args)
            yield ("meta", name)
            result = execute_tool(name, args)
            if name == "web_search" and "[READ]" in result and _tier != "heavy" and turn_tools:
                # Pages were read: answer from them. A second and third search made one answer take 26 s.
                turn_tools = [t for t in turn_tools if t["function"]["name"] not in ("web_search", "news_search")] or False
            # Tool output lives in the context for the rest of the turn, and the
            # free tier is 8,000 tokens a minute. Two default-sized file reads
            # pushed one turn past the per-request ceiling (HTTP 413). Cap it,
            # and say so, so the model asks for a narrower slice instead of
            # assuming it saw everything.
            if len(result) > TOOL_RESULT_MAX:
                result = (result[:TOOL_RESULT_MAX]
                          + f"\n\n[Truncated at {TOOL_RESULT_MAX} characters to stay inside "
                          f"the token budget. If you need more, request a narrower range — "
                          f"do not assume you have seen the rest.]")
            if name == "web_search":
                from tools import web_search as _ws
                result += _ws.summary_rule() + lean.length(user_input, _tier)    # last, where the model weighs it most

            # Two channels. Any card the tool queued goes straight to the
            # screen WITHOUT passing through the model — a table of real figures
            # must never be re-typed by a language model on its way to the
            # display, because that is precisely where numbers get altered. The
            # model is then told the detail is already visible, so its reply
            # stays a spoken headline instead of duplicating the card.
            for card in cards.drain():
                yield ("card", card)
                # News is the exception: Read out a few.
                if card.get("kind") == "news":
                    # "national and international news" runs two feeds; the
                    # reply blended them into one short list. Label each.
                    section = _NEWS_SECTIONS.get(str((args if isinstance(args, dict) else {}).get("query", "")).lower())
                    result += (NEWS_SECTION_HINT.format(section) if section else NEWS_HINT)
                else:
                    result += cards.SPOKEN_HINT

            if on_tool_result:
                # The council shares one set of tool results across every member,
                # so the tools run once rather than once per model.
                on_tool_result(name, args, result)
            messages.append({
                "role": "tool",
                "tool_call_id": call["id"],
                "name": name,
                "content": result,
            })

    # hop cap — stream a final answer with no tools available
    held = []
    for kind, payload in _stream_model(messages, False, room):
        if kind == "text":
            if answered:
                held.append(payload)
            else:
                yield ("token", payload)
        elif kind == "error":
            yield ("token", payload)
            return
    if held and not _same_answer(answered, "".join(held)):
        yield ("token", "\n\n" + "".join(held))


# Models trained on retrieval-augmented data invent citation markers when
# summarising tool output — gpt-oss emits things like 【1†L1-L4】 even though
# tools/web_search.py returns nothing of the sort. They are noise on screen and
# unspeakable gibberish through edge-tts, so they are stripped from the stream.
_CITE_OPEN, _CITE_CLOSE = "【", "】"
_CITE_MAX = 200          # give up holding a marker open after this much text


def strip_citation_markers(text: str) -> str:
    """
    Remove 【...】 markers from a finished string.

    The streaming filter below only protects the chat channel. Anything
    generated through complete() — prepared artifacts, drafted documents —
    bypassed it, and gpt-oss sprinkled 【1】【2】 through a work product that was
    going to be read as a finished document.
    """
    out, buf = [], text or ""
    while True:
        i = buf.find(_CITE_OPEN)
        if i == -1:
            out.append(buf)
            break
        j = buf.find(_CITE_CLOSE, i)
        if j == -1:
            out.append(buf)
            break
        out.append(buf[:i])
        buf = buf[j + 1:]
    return "".join(out)


def _strip_citations(stream):
    """Filter ('token', ...) events, dropping 【...】 spans that straddle chunks."""
    buf = ""
    for kind, payload in stream:
        if kind != "token":
            yield kind, payload
            continue
        buf += payload
        out = ""
        while True:
            i = buf.find(_CITE_OPEN)
            if i == -1:                       # nothing pending — emit it all
                out, buf = out + buf, ""
                break
            j = buf.find(_CITE_CLOSE, i)
            if j == -1:                       # marker still open across chunks
                out, buf = out + buf[:i], buf[i:]
                if len(buf) > _CITE_MAX:      # not a marker after all — release it
                    out, buf = out + buf, ""
                break
            buf = buf[:i] + buf[j + 1:]       # drop it, keep scanning
        if out:
            yield ("token", out)
    if buf:
        yield ("token", buf)


# The phone and the voice show/speak that literally. Only text INSIDE math delimiters is rewritten,
# so Windows paths (C:\Users\...) and prices ("$5 and $10") pass through untouched.
_TEX_SYMBOLS = {
    "Omega": "Ω", "omega": "ω", "mu": "µ", "pm": "±", "mp": "∓", "times": "×",
    "cdot": "·", "div": "÷", "infty": "∞", "approx": "≈", "neq": "≠", "ne": "≠",
    "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥", "ll": "≪", "gg": "≫", "to": "→",
    "rightarrow": "→", "Rightarrow": "⇒", "leftarrow": "←", "degree": "°", "circ": "°",
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "Delta": "Δ",
    "theta": "θ", "lambda": "λ", "pi": "π", "phi": "φ", "varphi": "φ", "tau": "τ",
    "sigma": "σ", "Sigma": "Σ", "epsilon": "ε", "varepsilon": "ε", "eta": "η",
    "rho": "ρ", "partial": "∂", "sum": "Σ", "int": "∫", "angle": "∠",
    "parallel": "∥", "propto": "∝", "ldots": "…", "dots": "…", "cdots": "…",
    "sqrt": "√", "%": "%", "log": "log", "ln": "ln", "sin": "sin", "cos": "cos",
    "sim": " ~ ", "simeq": "≃", "cong": "≅", "equiv": "≡", "longrightarrow": "→", "implies": "⇒", "iff": "⇔",
    "Leftrightarrow": "⇔", "leftrightarrow": "↔", "mapsto": "↦", "uparrow": "↑", "downarrow": "↓",
    "Gamma": "Γ", "Theta": "Θ", "Lambda": "Λ", "Pi": "Π", "Phi": "Φ", "Psi": "Ψ", "psi": "ψ", "xi": "ξ",
    "zeta": "ζ", "kappa": "κ", "nu": "ν", "chi": "χ", "prod": "Π", "oint": "∮", "iint": "∬", "nabla": "∇",
    "in": " ∈ ", "notin": " ∉ ", "subset": " ⊂ ", "subseteq": " ⊆ ", "cup": " ∪ ", "cap": " ∩ ", "forall": "∀ ",
    "exists": "∃ ", "emptyset": "∅", "oplus": "⊕", "otimes": "⊗", "ast": "*", "star": "*", "bullet": "•",
    "prime": "′", "ell": "ℓ", "hbar": "ħ", "Re": "Re", "Im": "Im", "perp": "⊥", "therefore": "∴", "because": "∵",
    "vdots": "…", "colon": ":", "mid": " | ", "vert": "|", "lvert": "|", "rvert": "|", "Vert": "‖", "langle": "⟨",
    "rangle": "⟩", "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉", "displaystyle": "", "textstyle": "",
    "limits": "", "nolimits": "", "boxed": "", "tan": "tan", "exp": "exp", "max": "max", "min": "min", "lim": "lim",
}
_TEX_SPAN = re.compile(r"\\\((.+?)\\\)|\\\[(.+?)\\\]|\$\$(.+?)\$\$|\$([^$\n]{1,120}?)\$", re.S)
_TEX_OPENERS = ("\\(", "\\[", "$")
_TEX_HOLD_MAX = 800


def _tex_to_plain(expr: str) -> str:
    s = expr
    s = re.sub(r"\\(?:left|right|(?:big|Big|bigg|Bigg)[lrm]?)(?![A-Za-z])\s*(\\?[()\[\]|.{}/]|(?=\\))",
               lambda m: {".": "", "\\{": "(", "\\}": ")", "\\|": "‖"}.get(m.group(1), m.group(1)), s)
    s = re.sub(r"(\\[A-Za-z]+)(?=\\(?:text|math\w+|operatorname)\b)", r"\1 ", s)
    s = re.sub(r"\\begin\{\w*\*?\}(?:\{[lcr|]*\})?|\\end\{\w*\*?\}", " ", s)
    s = re.sub(r"\s*\\\\\s*(?:\[[^\]]*\])?\s*", "\n", s).replace("&", " ")
    s = s.replace("\\{", "(").replace("\\}", ")")
    s = re.sub(r"\\(?:,|;|:|!|quad|qquad)|\\ ", " ", s)
    for _ in range(4):                      # innermost first; nesting is shallow
        s = re.sub(r"\\(?:text|mathrm|mathbf|mathit|operatorname|textbf|mathsf|textit|mathcal|mathscr|mathbb|boldsymbol|bm|boxed)\s*\{([^{}]*)\}", r"\1", s)
        s = re.sub(r"\\(hat|bar|overline|tilde|vec|dot|ddot)\s*\{([^{}]*)\}",
                   lambda m: _paren(m.group(2)) + {"hat": "\u0302", "bar": "\u0304", "overline": "\u0304", "tilde": "\u0303",
                                                   "vec": "\u20d7", "dot": "\u0307", "ddot": "\u0308"}[m.group(1)], s)
        s = re.sub(r"\\[dt]?binom\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"C(\1,\2) ", s)
        # an arrow with words over it, as in "converges in distribution"
        s = re.sub(r"\\x(?:right|left)arrow\s*(?:\[[^\]]*\])?\s*\{([^{}]*)\}",
                   lambda m: f" →({m.group(1).strip()}) " if m.group(1).strip() else " → ", s)
        s = re.sub(r"\\(?:over|under)(?:set|brace|line)\s*\{([^{}]*)\}(?:\s*\{([^{}]*)\})?",
                   lambda m: m.group(2) or m.group(1), s)
        s = re.sub(r"\\sqrt\s*\[([^\]]*)\]\s*\{([^{}]*)\}", lambda m: f"({m.group(2)})^(1/{m.group(1)})", s)
        s = re.sub(r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}",
                   lambda m: f"{_paren(m.group(1))}/{_paren(m.group(2))}", s)
        s = re.sub(r"\\sqrt\s*\{([^{}]*)\}", lambda m: f"√{_paren(m.group(1))}", s)
        s = re.sub(r"([\^_])\{([^{}]*)\}", lambda m: m.group(1) + _paren(m.group(2)), s)
    s = re.sub(r"\^\s*\\circ|\^\s*°", "°", s)
    s = re.sub(r"\\binom\s*(\w)\s*(\w)", r"C(\1,\2) ", s)          # the short form, \binom nk
    s = re.sub(r"\\([A-Za-z]+|%)", lambda m: _TEX_SYMBOLS.get(m.group(1), m.group(1)), s)
    s = s.replace("{", "").replace("}", "")
    return re.sub(r"[ \t]{2,}", " ", s).strip()


def _paren(x: str) -> str:
    x = x.strip()
    return f"({x})" if re.search(r"[\s+\-*/=]", x) and not (x.startswith("(") and x.endswith(")")) else x


def _delatex(text: str) -> str:
    def repl(m):
        inner = next(g for g in m.groups() if g is not None)
        if m.group(4) is not None and not re.search(r"[\\^_{}]", inner):
            return m.group(0)               # "$5 and $10" is money, not maths
        return _tex_to_plain(inner)
    return _TEX_SPAN.sub(repl, text)


def _plain_math(stream):
    """Filter ('token', ...) events: LaTeX spans become plain text. A line is held
    only from its first math opener to its end (or until a display block closes),
    so ordinary text still streams as it arrives. Code blocks are left alone."""
    held = ""            # a math span (and the rest of its line) being collected
    bs = False           # a backslash seen last; is it opening \( or \[ ?
    line = ""            # the current line so far, for spotting ``` fences
    in_code = False
    for kind, payload in stream:
        if kind != "token":
            yield kind, payload
            continue
        out = []
        for ch in payload:
            if held:
                held += ch
                if ch == "\n":
                    unclosed = (held.count("\\[") > held.count("\\]")
                                or held.count("$$") % 2 == 1)
                    if not unclosed or len(held) > _TEX_HOLD_MAX:
                        out.append(_delatex(held))
                        held, line = "", ""
                continue
            if bs:
                bs = False
                if ch in "([":
                    held = "\\" + ch
                    continue
                out.append("\\")
                line += "\\"
            if ch == "\n":
                if line.lstrip().startswith("```"):
                    in_code = not in_code
                out.append(ch)
                line = ""
                continue
            if not in_code and ch == "\\":
                bs = True
                continue
            if not in_code and ch == "$":
                held = ch
                continue
            out.append(ch)
            line += ch
        if out:
            yield ("token", "".join(out))
    tail = held + ("\\" if bs else "")
    if tail:
        yield ("token", _delatex(tail))


def run_agent(user_input: str, history: list, on_tool=None, interface: str = "voice") -> str:
    """Full agent loop, returns the final assistant text."""
    return "".join(t for kind, t in stream_final(user_input, history, on_tool, interface)
                   if kind == "token").strip()


OFFER = "Shall I open "


def _offer_pages(asked: str, said: str) -> str:
    """After a search: which page would he like? Not after a plain figure such as a
    price or a time, where the answer is complete, nor when the reply already asks something."""
    from tools import web_search as ws
    from brain.toolsets import _LIVE_RE
    names = [p[0] for p in ws.CHOICES["pages"][:2]]
    if (len(names) < 2 or len(said.strip()) < 160 or said.rstrip().endswith("?")
            or _LIVE_RE.search(asked) or re.search(r"\b(?:what time|sunset|sunrise|how old|when (?:is|was|did))\b", asked, re.I)):
        return ""
    return f"\n\nGoogle's results are on your screen, sir. {OFFER}{names[0]} or {names[1]}?"


def _lights_and_no_more(said: str, results: list) -> str:
    """"I have set the volume to 50%, opened YouTube, and the lights are now following", when only the lights
    had been touched. What was done, and that the rest was not; '' when the reply is true."""
    from tools import wled
    ran = " ".join(n for n, _ in results)
    said = said.replace("\u2019", "'")
    opened = re.search(r"\b(?:i(?:'ve| have)? |, |and |^)(?:now |just )?opened\b|\bis (?:now )?open(?:ing)?\b|\bopening\b", said, re.I)
    volume = re.search(r"\bvolume\b[^.]{0,20}\b(?:at|to)\b|\b(?:set|turned|changed)\b[^.]{0,20}\bvolume\b", said, re.I)
    if (opened and not re.search(r"open|music|search|shell|code|command", ran)) or (volume and not re.search(r"volume|control|shell|code|command", ran)):
        lit = next((str(r) for n, r in reversed(results) if n == "light_strip"), "")
        return wled.spoken(lit) + " I haven't done the rest of it, sir." if lit else "I haven't done that yet, sir. Please say it once more."
    return ""


def stream_final(user_input: str, history: list, on_tool=None, interface: str = "voice", _guest: bool = False):
    """Every interface's way in: one turn, inside the limits brain/guard.py sets for it."""
    if _guest:                                  # a line of the show, inside a turn that has begun already
        yield from _stream_turn(user_input, history, on_tool, interface, True)
        return
    from brain import guard
    user_input = guard.mask(user_input or "")
    guard.begin(user_input, history)
    try:
        yield from _stream_turn(user_input, history, on_tool, interface)
    finally:
        guard.end()


def _stream_turn(user_input: str, history: list, on_tool=None, interface: str = "voice", _guest: bool = False):
    """
    Generator for every interface: ('meta', name) status lines + ('token', text).
    Routes to the council when the question earns it (see brain/council.py);
    otherwise this is the ordinary single-model path.
    """
    from brain import demo, fastpath, heard
    from tools import power as _power
    if _power.counting():                   # before anything else can take his words for something else
        yield ("meta", "power")
        yield ("token", _power.reply(_power.wanted(user_input or "stop")))
        return
    user_input = heard.fix(user_input)      # "cloud code" -> "Claude Code"
    if not _guest and (demo.active() or demo.starts(user_input)):      # showing him off to friends and family
        yield from demo.turn(user_input, lambda text, said: stream_final(text, said, on_tool, interface, True), history)
        return
    guest = _guest and not demo.scripted()  # the show's own lines may open a page, work an app, set the volume
    from tools.shell import note_turn
    note_turn(user_input)            # may Jarvis run code it wrote? Only on sir's word
    from tools.windows import note_turn as note_close_turn
    from tools.office import note_turn as note_office_turn
    note_office_turn(user_input)
    note_close_turn(user_input)
    from brain.tiers import classify
    set_tier(classify(user_input, history, interface))
    _climb()
    print(f"[Jarvis] {_tier} turn -> starts on {_current()}")
    from tools import web_search as _ws
    _ws.note_turn(user_input)
    last = next((str(m.get("content", "")) for m in reversed(history or [])
                 if m.get("role") == "assistant"), "")
    page = _ws.pick(user_input, OFFER in last)
    if page:                         # "the second one": a page from the search he was just shown
        if on_tool:
            on_tool("open_app_or_folder", {"target": page[1]})
        yield ("meta", "open_app_or_folder")
        ok = _ws._show(page[1], page[2])
        yield ("token", f"Opening {page[0]}, sir." if ok or not _ws.OPEN_SITES
               else f"I couldn't open {page[0]}, sir.")
        return
    from tools import routines
    plan = None if _guest else routines.wanted(user_input, history)
    if plan:                         # "party time": every step done in code, and only what happened is said
        if on_tool:
            on_tool("routine", {"what": plan[0]})
        yield ("meta", "routine")
        if plan[0] == "run":
            for bit in routines.live(plan[2]):
                yield ("token", bit)
        else:
            yield ("token", routines.reply(plan))
        return
    from brain import myself
    brain_is = myself.wanted(user_input, history)
    if brain_is:                     # "what does your brain consist of?": from the settings, never made up
        yield ("token", myself.reply(brain_is))
        return
    from tools import codefile
    program = None if _guest else codefile.wanted(user_input, history)
    if program:                      # "write a program to ... and open VS Code": a real file, opened there
        if on_tool:
            on_tool("write_file", {"what": program[0]})
        yield ("meta", "write_file")
        made = codefile.reply(program)
        try:
            from tools.activity import record
            record("program", {"what": program[0]}, made[-200:])
        except Exception:
            pass
        yield ("token", made)
        return
    from tools import webpage
    about = None if guest else webpage.wanted(user_input, history)
    if about:                        # "open a web page about him": found and opened in code
        if on_tool:
            on_tool("open_app_or_folder", {"target": about[0]})
        yield ("meta", "open_app_or_folder")
        yield ("token", webpage.reply(about))
        return
    from tools import voice_id
    about = "" if _guest else voice_id.reply(user_input)
    if about:                        # "learn my voice": set up in code, never claimed by a model
        yield ("token", about)
        return
    from tools import ask_claude
    claude = None if _guest else ask_claude.wanted(user_input)
    if claude:                       # "ask Claude ...", "tell Claude Code to ... in ATLAS"
        if on_tool:
            on_tool("ask_claude", {"what": claude[0]})
        yield ("meta", "ask_claude")
        said = ask_claude.reply(claude)
        try:
            from tools.activity import record
            record("ask_claude", {"what": claude[0], "text": " | ".join(claude[1:])[:200]}, said[:300])
        except Exception:
            pass
        yield ("token", said)
        return
    from tools import chat_app, pilot
    chat = None if _guest else chat_app.wanted(user_input)
    if chat:                         # "type a message in WhatsApp saying ...": typed in code, sent only on his yes
        if on_tool:
            on_tool("pilot", {"task": "WhatsApp"})
        yield ("meta", "pilot")
        said = chat_app.reply(chat)
        try:
            from tools.activity import record
            record("whatsapp", {"what": chat[0]}, said[:300])
        except Exception:
            pass
        yield ("token", said)
        return
    from tools import clocks
    clock = None if _guest else clocks.wanted(user_input)
    if clock:                        # a stopwatch, a timer of any length, or both at once
        if on_tool:
            on_tool("timer", {"what": str(clock)})
        yield ("meta", "timer")
        yield ("token", clocks.reply(clock))
        return
    job = "" if guest else pilot.wanted(user_input)
    if job:                          # "use Calculator to add 12 and 30": done in the app itself
        if on_tool:
            on_tool("pilot", {"task": job})
        yield ("meta", "pilot")
        done = pilot.fly(job)
        try:
            from tools.activity import record
            record("pilot", {"task": job[:200]}, done)
        except Exception:
            pass
        yield ("token", done)
        return
    from tools import music, player, wled
    light = wled.wanted(user_input, history)
    clock_too = None if light else re.match(r"(.{4,80}?[.?!,]|.{4,80}? and) *((?:what(?:'s|\u2019s| is)?|tell me) (?:that |the )?time(?: is it| now)?)\W*$", user_input, re.I)
    if clock_too:                    # "Change the lights. What's that time?": both, or a model says the first was done
        light = wled.wanted(re.sub(r"\W*(?: and)?$", "", clock_too[1]), history)
    if light:                        # the light strip: done in code, then read back from the strip
        if on_tool:
            on_tool("light_strip", {"action": light[0], "value": light[1]})
        yield ("meta", "light_strip")
        lit = wled.reply(*light)
        if clock_too:
            from datetime import datetime
            lit = f"It's {datetime.now():%I:%M %p}, sir. ".replace("It's 0", "It's ") + lit
        try:
            from tools.activity import record
            record("light_strip", {"action": light[0], "value": light[1]}, lit)
        except Exception:
            pass
        yield ("token", lit)
        return
    act = player.wanted(user_input)
    said = player.reply(act, player.seek_wanted(user_input)) if act else ""
    if said:                         # pause, resume, skip: done by Windows and checked, never just claimed
        if on_tool:
            on_tool("music_control", {"action": act})
        yield ("meta", "music_control")
        try:
            from tools.activity import record
            record("music_control", {"action": act}, said)
        except Exception:
            pass
        yield ("token", said)
        return
    from tools import youtube
    trend = youtube.wanted(user_input)
    if trend:                        # "the most trending video": it read out news headlines
        if on_tool:
            on_tool("youtube_videos", {"query": "trending " + trend[0]})
        yield ("meta", "youtube_videos")
        yield ("token", youtube.reply(trend))
        return
    song = music.wanted(user_input)
    if song:                         # named, or on his screen: found and played in code
        if on_tool:
            on_tool("play_music", {"query": str(song[1])})
        yield ("meta", "play_music")
        reply = music.reply(*song)
        try:
            from tools.activity import record
            record("play_music", {"query": str(song[1])}, reply)
        except Exception:
            pass
        yield ("token", reply)
        return
    from tools import briefing, browser, calendar_google, clipboard, controls, laptop, office, power, reminders, tidy, weather
    for name, how in (("power", power), ("laptop", tidy), ("brief", briefing), ("open_app_or_folder", office), ("browser", browser), ("calendar", calendar_google), ("clipboard", clipboard), ("reminder", reminders), ("weather", weather), ("laptop", laptop), ("controls", controls)):
        asked = None if (guest if name == "controls" else _guest) and name != "weather" else how.wanted(user_input)
        if asked:                    # measured, not searched for: no model
            if on_tool:
                on_tool(name, {"what": str(asked[0])})
            yield ("meta", name)
            yield ("token", how.reply(asked))
            return
    quick = fastpath.handle(user_input)
    if quick:                        # time, date, "open Chrome": no model needed
        reply, tool = quick
        if tool:
            if on_tool:
                on_tool(tool, {"target": user_input})
            yield ("meta", tool)
        yield ("token", reply)
        return
    from brain import comedy
    if comedy.asked(user_input):     # "it's not actually funny": jokes get their own writer
        told = comedy.joke(user_input, history)
        if told:
            yield ("token", told)
            return
    # Imported lazily — council imports llm, so a module-level import is circular.
    from brain.council import should_deliberate, deliberate
    from brain.toolsets import forced_tools
    spoke = acted = False
    forced = forced_tools(user_input, history)
    if forced and all(name == "news_search" for name, _ in forced):
        # Headlines are read straight from the feed. Asked for "the headlines
        # and what the news is", the model added a hijack note, an airport and
        # a safe deplaning that no item contained. No model, no extras.
        yield from _news_reply(forced, on_tool)
        return
    if len(forced) == 1 and forced[0][0] == "check_inbox":
        # The inbox is told in code: a model invented three emails.
        from tools.gmail_inbox import spoken_reply
        name, args = forced[0]
        if on_tool:
            on_tool(name, args)
        yield ("meta", name)
        reply = spoken_reply(args.get("count", 8), args.get("unread_only", True),
                             args.get("search", ""))
        try:
            from tools.activity import record
            record(name, args, reply)
        except Exception:
            pass
        yield ("token", reply)
        return
    noted = []
    searched, said_all, ran = [], [], []

    def tool_seen(name, args):
        ran.append(name)
        if name == "web_search":
            searched.append(1)
        if name == "remember_about_me" and isinstance(args, dict):
            noted.append(str(args.get("value", "")).strip())
        if on_tool:
            on_tool(name, args)

    results = []                     # (tool, what it returned), for a turn that ends silent

    def make_stream():
        if forced and forced[0][0] == "web_search":
            # A price, rate, score or weather: checked against the pages before a
            # word is spoken (see _checked_figures).
            return _checked_figures(user_input, history, tool_seen, interface)
        if should_deliberate(user_input, interface, history):
            return deliberate(user_input, history, tool_seen, interface)
        return _agent_stream(user_input, history, tool_seen, interface,
                             on_tool_result=lambda n, a, r: results.append((n, r)))

    def lights_checked():
        """Talking of his lights, a reply is held until it is known to be true:"""
        nonlocal user_input
        asked = user_input
        for again in (False, True):
            held = list(_retry_all_down(make_stream))
            changed = any(n == "light_strip" and not str(r).startswith("NOT") for n, r in results)
            if changed or not wled.claims("".join(p for k, p in held if k == "token")):
                break
            if again:
                held = [("token", "I haven't managed to change the lights, sir. Tell me a colour, a brightness or an effect.")]
            else:
                user_input = asked + ("\n\n[Your last answer said the lights changed, but light_strip was not used, so "
                                      "nothing happened. Call light_strip now: a colour needs a name or a hex code.]")
        user_input = asked
        text = "".join(p for k, p in held if k == "token").strip()
        if re.match(r"(?:NOT )?(?:DONE|IN RANGE): ", text):       # the tool's own words, read out
            held = [h for h in held if h[0] != "token"] + [("token", wled.spoken(text))]
        elif not forced:
            only = _lights_and_no_more(text, results)
            if only:
                held = [h for h in held if h[0] != "token"] + [("token", only)]
        yield from held

    def opening_checked():
        """"Opening the Wikipedia page, sir", with nothing opened."""
        held = list(_retry_all_down(make_stream))
        said = "".join(p for k, p in held if k == "token")
        if not results and re.match(r"\W*(?:opening|opened|launching|i(?:'ve| have) opened)\b", said, re.I):
            held = [h for h in held if h[0] != "token"] + [("token", "I haven't opened anything yet, sir. Which page or app would you like?")]
        yield from held

    def closing_checked():
        """"I've closed YouTube Music ... volume at 40", with neither done."""
        held = list(_retry_all_down(make_stream))
        said = "".join(p for k, p in held if k == "token")
        ran = " ".join(n for n, _ in results)
        if ((re.search(r"\b(?:i(?:'ve| have)?|have been|is|are|now) (?:just )?closed\b|^\W*closed\b", said.replace("\u2019", "'"), re.I)
             and not re.search(r"close|shell|code|command|python", ran))
                or (re.search(r"\b(?:volume|brightness) (?:is |has been |now |set )*(?:at|to)\b", said, re.I) and not re.search(r"shell|code|command|python", ran))):
            held = [h for h in held if h[0] != "token"] + [("token", "I haven't managed all of that, sir. Ask me for one thing at a time and I will do each.")]
        elif not ran and re.search(r"\b(?:(?:shut ?down|restart|reboot) command|shutting down|restarting|(?:will|going to) (?:now |shortly )?(?:power off|shut down|restart|switch off))\b", said, re.I):
            held = [h for h in held if h[0] != "token"] + [("token", "Nothing has been switched off, sir. Say \"shut down the laptop\" by itself and I will ask before doing it.")]
        yield from held

    def reminders_checked():
        """Never said again."""
        held = list(_retry_all_down(make_stream))
        real = any(n in ("set_reminder", "cancel_reminder") and not str(r).startswith("NOT") for n, r in results)
        if not real and reminders.claims("".join(p for k, p in held if k == "token")):
            held = [h for h in held if h[0] != "token"] + [("token", (
                "Nothing has been changed yet, sir. Tell me what and when, like \"remind me to call home at 6 PM\"."))]
        yield from held

    def chat_checked(stream):
        """"I've entered it into the open WhatsApp conversation", three times over, with nothing typed."""
        held = list(stream)
        if not results and chat_app.claims("".join(p for k, p in held if k == "token"), history + [{"role": "user", "content": user_input}]):
            held = [h for h in held if h[0] != "token"] + [("token", (
                "I haven't typed or sent anything, sir. Say: type in WhatsApp, and then the message."))]
        yield from held

    def made_checked():
        """"The draft document is ready, sir": it was, but not what it was called, where it was or that it was open."""
        from tools import office as _office
        held = list(_retry_all_down(make_stream))
        made = [_office.spoken(str(r)) for n, r in results if n in ("create_document", "create_presentation")]
        if any(made):
            held = [h for h in held if h[0] != "token"] + [("token", " ".join(m for m in made if m))]
        yield from held

    near_chat = re.search(r"\bwhats ?app\b", " ".join(str(m.get("content") or "")[:400] for m in history[-4:]) + " " + user_input, re.I)
    from brain import honest
    from tools import office as _docs
    for kind, payload in honest.kept((chat_checked if near_chat else iter)(made_checked() if _docs._asked_for_it() and re.search(r"\b(?:make|create|write|prepare|generate|build)\b", user_input, re.I)
                          else lights_checked() if any(wled.near(history + [{"role": "user", "content": user_input}]))
                          else reminders_checked() if re.search(r"\bremind", user_input, re.I)
                          and not any(n == "check_reminders" for n, _ in forced or [])
                          else opening_checked() if re.match(r"\W*(?:jarvis\W+)?(?:please )?(?:can you |could you )?(?:open|launch|show me)\b", user_input, re.I)
                          and not forced
                          else closing_checked() if re.search(r"\b(?:close|volume|brightness|shut ?down|restart|reboot|power off|switch off)\b", user_input, re.I) and len(user_input) < 160
                          else _retry_all_down(make_stream)), user_input, lambda: bool(ran or results)):
        if kind == "token" and results and all(n == "set_reminder" for n, _ in results):
            # The model's own wording of a reminder left out the time, or gave one that was
            # not what got saved. The sentence below is built from the saved row.
            from tools.reminders import confirmation
            said = [confirmation(r) for _, r in results]
            if all(said):
                continue
        if kind == "token":
            # gpt-oss writes "7:40 AM", "30 min", "per $1 (source": odd
            # spaces that read and speak strangely. Plain spaces only.
            payload = _ODD_SPACES.sub(" ", payload)
        if kind == "token" and payload.strip():
            spoke = True
        elif kind == "meta":
            acted = True
        if kind == "token":
            said_all.append(payload)
        yield kind, payload
    if searched and spoke and _ws._shown_this_turn and not _guest:
        offer = _offer_pages(user_input, "".join(said_all))
        if offer:
            yield ("token", offer)
    if not spoke and any(noted):
        # Say what was actually noted.
        yield ("token", f"Noted, sir: {[n for n in noted if n][-1].rstrip('.')}.")
    elif not spoke and results and all(n == "set_reminder" for n, _ in results):
        from tools.reminders import confirmation
        yield ("token", " ".join(confirmation(r) or _said(r) for _, r in results))
    elif not spoke and results:
        # Say it.
        yield ("token", _said(results[-1][1]))
    elif not spoke:
        # A turn must never end blank:
        yield ("token", "Done, sir." if acted else
               "I'm afraid I produced no answer to that, sir. Could you say it again?")


# The tool runs in the same turn either way, so the announcement is never worth hearing.
_NARRATION = re.compile(
    r"(?:^|(?<=[.!?] ))[^.!?\n]*\b(?:let me|i'll|i will|allow me to)\s+(?:quickly\s+|just\s+)?"
    r"(?:check|look up|look|search|find|pull up|fetch)\b[^.!?\n]*[.!?:]\s*", re.I | re.M)


def _drop_narration(stream):
    """Pass the stream through, minus sentences announcing a lookup."""
    buf = ""
    for kind, payload in stream:
        if kind != "token":
            if buf:
                yield ("token", _NARRATION.sub("", buf))
                buf = ""
            yield kind, payload
            continue
        buf += payload
        cut = max(buf.rfind(". "), buf.rfind("! "), buf.rfind("? "), buf.rfind("\n"))
        if cut >= 0:
            head, buf = buf[:cut + 1], buf[cut + 1:]
            head = _NARRATION.sub("", head)
            if head:
                yield ("token", head)
    if buf:
        buf = _NARRATION.sub("", buf)
        if buf:
            yield ("token", buf)


def _retry_all_down(make_stream):
    """The cleaned stream; if every model refused before a word was said, wait a moment and run the turn
    once more."""
    for attempt in range(2):
        said = False
        for kind, payload in _plain_math(_drop_narration(_fold_tables(_strip_citations(
                make_stream())))):
            if (attempt == 0 and not said and kind == "token"
                    and payload.strip() == ALL_DOWN):
                break
            if kind == "token" and payload.strip() or kind == "meta":
                said = True
            yield kind, payload
        else:
            return
        print("[Jarvis] every model refused at once; trying the turn again in 6 s.")
        time.sleep(6)


def _said(result: str) -> str:
    """A tool's own result as a one-line reply ("Opening acmeflow." -> "Opening
    acmeflow, sir."; "NOT FOUND: no app called 'x'..." -> "No app called 'x'...")."""
    text = re.sub(r"^(?:NOT FOUND|NOT CLOSED|OPENED[^:]*|ERROR)\s*:\s*", "", str(result).strip())
    first = re.split(r"(?<=[.!?])\s+|\n", text, maxsplit=1)[0].strip().rstrip(".!")
    if not first:
        return "Done, sir."
    return first[:1].upper() + first[1:240] + ", sir."


def _news_reply(forced: list, on_tool=None):
    """"no need to tell me which website ... just give me the headlines"), one labelled group per feed."""
    from tools.web_search import headlines
    per = 5 if len(forced) == 1 else 4
    parts = []
    for name, args in forced:
        if on_tool:
            on_tool(name, args)
        yield ("meta", name)
        query = str(args.get("query", ""))
        rows = headlines(query, args.get("days", 7))
        for card in cards.drain():
            yield ("card", card)
        if isinstance(rows, str):
            body = ("I couldn't reach the news feed just now, sir; try again in a minute."
                    if rows.startswith("News search failed") else rows)
        else:
            body = "\n".join(f"- {t}" for _, _, t in rows[:per])
        if not isinstance(rows, str):
            from tools import web_search as _ws
            _ws.offer((_ws.CHOICES["pages"] if parts else []) + list(_ws.LINKS[:per]))     # "open the first one" is the first of these
        label = _NEWS_SECTIONS.get(query.lower())
        if label and len(forced) > 1:
            parts.append(f"{label}:\n{body}")
        else:
            parts.append(body)
    yield ("token", "\n\n".join(parts))


_ODD_SPACES = re.compile(r"[  -   　]")


def _said_once(reply: str) -> str:
    """"...toward modern rail travel.Richard Trevithick's...": a model wrote its answer
    twice in one breath. The seam is a full stop with no space after it; keep the first."""
    m = re.search(r"(?<=[a-z0-9)”\"][.!?])(?=[A-Z“\"])", reply)
    if m and m.start() >= 60 and _same_answer(reply[:m.start()], reply[m.start():]):
        return reply[:m.start()].strip()
    return reply


def _same_answer(first: str, second: str) -> bool:
    """Whether [second] mostly repeats [first] (shared content words)."""
    def words(t):
        return {w for w in re.findall(r"[a-z0-9.]+", (t or "").lower()) if len(w) >= 4}
    a, b = words(first), words(second)
    if not a or not b:
        return False
    return len(a & b) / min(len(a), len(b)) >= 0.5


# The model was told to use the pages and did not, so it is checked in code: for these asks the
# reply is held back until every figure in it is found on the pages that were read. One strict
# retry; then an honest "not confirmed". A number ends where no digit (or ",digit") follows, so
# "₹2,420, sir" still reads as 2,420.
_NUM = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{2,3})+(?:\.\d+)?(?!\d|,\d)"
                  r"|(?<![\w.,])\d+\.\d+(?!\d)"
                  r"|(?<![\w.,])\d{4,}(?!\d|,\d)")


def _numbers(text: str) -> list:
    out = []
    for m in _NUM.finditer(text or ""):
        raw = m.group(0)
        try:
            out.append((raw, float(raw.replace(",", ""))))
        except ValueError:
            pass
    return out


def _supported(value: float, raw: str, source_values: list) -> bool:
    places = len(raw.split(".")[1]) if "." in raw else 0
    for v in source_values:
        if abs(v - value) < 1e-9 or round(v, places) == value:
            return True
    return False


def _unconfirmed(reply: str, sources: str, question: str) -> list:
    """Figures in the reply that no page shows (years and the question's own
    numbers excepted)."""
    have = [v for _, v in _numbers(sources)]
    asked = {v for _, v in _numbers(question)}
    bad = []
    for raw, v in _numbers(reply):
        if v in asked or (raw.isdigit() and 1900 <= v <= 2100):
            continue
        if not _supported(v, raw, have):
            bad.append(raw)
    return bad


def _checked_figures(user_input, history, on_tool, interface):
    results = []
    held, events = [], []
    for kind, payload in _agent_stream(user_input, history, on_tool, interface,
                                       on_tool_result=lambda n, a, r: results.append(r)):
        if kind == "token":
            held.append(payload)
        else:
            events.append((kind, payload))
    for e in events:
        yield e
    reply = _said_once("".join(held).strip())
    sources = "\n".join(results)
    if not reply or not sources:
        yield ("token", reply)
        return
    bad = _unconfirmed(reply, sources, user_input)
    if not bad:
        yield ("token", reply)
        return
    print(f"[Jarvis] figure check: {bad} not on any page read — retrying strictly")
    retry = complete(
        "You answer one question from web search results. Use ONLY figures that appear "
        "in the results, exactly as written there, and name the site each comes from. "
        "If the results do not show the figure asked for, say: \"I couldn't find a current "
        "figure for that on the pages I read, sir.\" Two or three sentences, no markdown.",
        f"Question: {user_input}\n\nSearch results:\n{sources[:9000]}\n\n"
        f"An earlier answer gave {', '.join(bad)}, which is not in these results.",
        interface)
    if retry and not _unconfirmed(retry, sources, user_input):
        yield ("token", retry)
        return
    print(f"[Jarvis] figure check failed twice: {_unconfirmed(retry, sources, user_input)}")
    yield ("token", "I couldn't confirm a current figure for that on the pages I read, sir, "
                    "so I won't give you a number I can't stand behind. Ask me to try again, "
                    "or name a site to check.")


def _row_to_bullet(line: str) -> str:
    """'| a | b |' -> '• a · b'; a '|---|---|' divider row -> ''."""
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    if all(re.fullmatch(r":?-{2,}:?", c) or not c for c in cells):
        return ""
    return "• " + " · ".join(c for c in cells if c)


def _fold_tables(stream):
    """Markdown table rows in the token stream become bullets. Only a line that STARTS with '|' is held
    until its newline; every other line streams through untouched."""
    pending, mode = "", None            # mode: None = line not started, "pass", "table"
    for kind, payload in stream:
        if kind != "token":
            yield kind, payload
            continue
        out = []
        for ch in payload:
            if mode is None:
                pending += ch
                if ch == "\n":
                    out.append(pending)
                    pending = ""
                elif ch.strip():
                    mode = "table" if ch == "|" else "pass"
                    if mode == "pass":
                        out.append(pending)
                        pending = ""
            elif mode == "pass":
                out.append(ch)
                if ch == "\n":
                    mode = None
            elif ch == "\n":            # end of a table row
                bullet = _row_to_bullet(pending)
                if bullet:
                    out.append(bullet + "\n")
                pending, mode = "", None
            else:
                pending += ch
        if out:
            yield ("token", "".join(out))
    if pending:
        yield ("token", _row_to_bullet(pending) if mode == "table" else pending)


def complete(system: str, user: str, interface: str = "text", max_tokens: int = None) -> str:
    """
    One focused generation under a CALLER-SUPPLIED system prompt, with no tools
    and none of the Jarvis persona.

    `chat()` always prepends get_system_prompt(), which is right for conversation
    and wrong for a tool that needs the model to do one narrow job. Asked to
    draft a job application through chat(), the model received the butler persona
    and its standing "record durable facts about sir" instruction alongside the
    drafting brief, and emitted `remember_about_me(key="cgpa", ...)` as literal
    text into the application. A tool doing focused generation wants a clean
    slate, so this gives it one.
    """
    text, err = _call_model(
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        False, max_tokens or budget(interface),
    )
    return err if err else text.strip()


def chat(user_input: str, history: list, interface: str = "voice") -> str:
    """Plain completion — no tools. Used by tool modules that need raw generation."""
    text, err = _call_model(_to_messages(history, user_input, interface), False, budget(interface))
    return err if err else text.strip()
