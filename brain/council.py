# brain/council.py
# Several models answer the same question in parallel; one answer comes out.
#
# This is a mixture-of-agents: independent drafts from different model families,
# then a synthesis pass that reconciles them into a single reply in Jarvis's
# voice. It genuinely does beat any single free model on hard reasoning — a
# wrong answer from one member is usually outvoted by the others, and the
# synthesiser sees disagreement explicitly and has to resolve it.
#
# Three design decisions worth knowing, because they are what make it usable:
#
# 1. TOOLS RUN ONCE, NOT PER MEMBER. The lead runs the ordinary tool-calling
#    agent loop; its findings are handed to every member as shared context.
#    Letting five models each call tools would mean five web searches and — far
#    worse — five reminders actually set, five folders actually opened. Side
#    effects must happen exactly once.
# 2. MEMBERS ARE POLLED IN PARALLEL, and stragglers are abandoned at
#    COUNCIL_TIMEOUT. The council costs one round trip, not N.
# 3. DIVERSITY IS THE POINT. Members are drawn from different providers and
#    model families; three copies of one model would just agree with themselves.
import concurrent.futures
import re

from config import (
    COUNCIL_MEMBERS, COUNCIL_MAX, COUNCIL_MODE, COUNCIL_TIMEOUT,
    PROVIDERS, get_system_prompt,
)
from brain.llm import (
    Brain, budget, call_specific, _agent_stream, _current, _stream_model,
)

# Questions where a second and third opinion actually changes the answer.
# Deliberately narrow: for "open chrome" or "remind me at nine", polling five
# models is pure latency and quota burn for an identical result.
#
# Matched on WORD boundaries, not as substrings. Naive substring matching
# convened a three-model council for "I bought a logic analyser last week",
# because "analyse" sits inside "analyser" — a statement of fact, not a question.
_HARD_HINTS = (
    "derive", "prove", "explain why", "why does", "how does", "compare",
    "trade-off", "tradeoff", "design", "debug", "analyse", "analyze",
    "calculate", "solve", "circuit", "transfer function",
    "fourier", "laplace", "z-transform", "convolution", "nyquist", "bode",
    "mosfet", "op-amp", "opamp", "verilog", "rtl", "interrupt",
    "which is better", "what's the difference", "what is the difference",
    "review my", "is this correct", "algorithm", "complexity", "architecture",
)
# Stems that legitimately take a suffix ("optimising", "optimizes"). These need
# a boundary only on the left.
_HARD_STEMS = ("optimis", "optimiz", "deriv")

_HARD_RE = re.compile(
    "|".join([rf"\b{re.escape(h)}\b" for h in _HARD_HINTS]
             + [rf"\b{re.escape(s)}" for s in _HARD_STEMS])
)
# Exam topics get the quiz-first treatment from the persona: Jarvis asks one
# question before explaining anything. A council on that turn spends five models
# to produce a single quiz question, and — observed live — the synthesis pass
# flattens the rule and explains anyway. So a fresh exam question stays single;
# the council joins in on the follow-up, once sir has attempted an answer and
# actually wants the full explanation.
_STUDY_TOPICS = (
    "fourier", "laplace", "z-transform", "z transform", "signals and systems",
    "control system", "network theory", "analog circuit", "digital circuit",
    "emtl", "communication system", "op-amp", "opamp", "mosfet", "bjt",
    "convolution", "nyquist", "bode", "transfer function", "sampling theorem",
)
_QUIZ_MARKER = "before i explain"


def _is_fresh_study_question(text: str, history: list) -> bool:
    if not any(t in text for t in _STUDY_TOPICS):
        return False
    # Already mid-quiz? Then this turn is the explanation, and worth a council.
    for m in reversed(history or []):
        if m.get("role") == "assistant":
            return _QUIZ_MARKER not in (m.get("content") or "").lower()
    return True


# Explicit summons — these force the council on regardless of mode.
_SUMMON = ("think hard", "think carefully", "ask the council", "council",
           "deliberate", "second opinion", "double-check", "double check",
           "are you sure")


def summoned(user_input: str) -> bool:
    return any(p in (user_input or "").lower() for p in _SUMMON)


def should_deliberate(user_input: str, interface: str = "voice", history: list = None) -> bool:
    """Whether this particular question earns a council."""
    if COUNCIL_MODE == "off":
        return False
    text = (user_input or "").lower()
    if summoned(text):
        return True
    if COUNCIL_MODE == "summon":
        return False          # default: only when sir asks for it
    if _is_fresh_study_question(text, history):
        return False          # the reply is one quiz question; no council needed
    if COUNCIL_MODE == "always":
        return True
    # "auto" from here. Voice is held to a stricter bar: a spoken reply that
    # takes fifteen seconds to arrive feels broken no matter how good it is,
    # so voice councils only on an explicit summons (handled above).
    if interface == "voice":
        return False
    if len(text.split()) < 6:          # short commands are never deliberation
        return False
    if _HARD_RE.search(text):
        return True
    # A long, genuinely interrogative sentence is usually worth the extra minds.
    return text.strip().endswith("?") and len(text.split()) > 14


def members(exclude: str = "") -> list:
    """
    Configured members whose provider actually has a key, capped and deduped.
    `exclude` drops one entry by name — the lead already answers as itself, so
    polling the same model again spends a slot to hear the same opinion twice.
    """
    seen, out = {exclude}, []
    for entry in COUNCIL_MEMBERS:
        provider, _, model = entry.partition(":")
        if provider not in PROVIDERS or not model or entry in seen:
            continue
        brain = Brain(provider, model)
        if brain.usable:
            seen.add(entry)
            out.append(brain)
        if len(out) >= COUNCIL_MAX:
            break
    return out


def _member_prompt(user_input: str, findings: str) -> list:
    """
    Members are asked for substance, not persona — the synthesiser supplies the
    voice. Asking five models to each be Jarvis produces five competing butlers
    and wastes tokens on manners that get thrown away.
    """
    system = (
        "You are one of several expert advisors answering the same question "
        "independently. Give your best, most accurate answer. Be concise and "
        "concrete — no preamble, no pleasantries, no restating the question. "
        "If you are uncertain about something, say so explicitly rather than "
        "guessing; a flagged uncertainty is more useful than false confidence. "
        "Show the key step of any derivation or calculation."
    )
    if findings:
        system += ("\n\nTool results already gathered for this question — treat "
                   "them as ground truth and do not contradict them:\n" + findings)
    return [{"role": "system", "content": system},
            {"role": "user", "content": user_input}]


def _synthesis_prompt(user_input, history, drafts, findings, interface):
    """The synthesiser is the only member that speaks as Jarvis."""
    numbered = "\n\n".join(
        f"--- Advisor {i} ({name}) ---\n{text}" for i, (name, text) in enumerate(drafts, 1)
    )
    instruction = (
        "Several advisors answered the question below independently. Their drafts "
        "follow.\n\nProduce ONE final answer, in your own voice, as Jarvis:\n"
        "- Where they agree, state it with confidence.\n"
        "- Where they disagree, decide which is right and give only that. Never "
        "present a disagreement to sir as a menu of options.\n"
        "- Where one advisor caught something the others missed, keep it.\n"
        "- Discard anything you judge wrong, unsupported, or padding.\n"
        "- NEVER mention the advisors, the drafts, the council, or that more than "
        "one model was involved. Sir asked you a question; answer it.\n\n"
        f"Question from sir:\n{user_input}\n\n{numbered}"
    )
    if findings:
        instruction += f"\n\n--- Tool results (ground truth) ---\n{findings}"

    # The persona goes last as well as first. The advisor drafts are bulky and
    # written in a flat technical register; without this, the synthesiser copies
    # their voice instead of keeping its own and the reply comes back with no
    # "sir" in it at all — observed on the first live council run.
    instruction += (
        "\n\nWrite the final answer entirely as J.A.R.V.I.S. speaking to sir: "
        "address him as \"sir\", formal and understated, no filler, no preamble "
        "about what you are about to do. The drafts above are raw material in "
        "someone else's voice — the answer must be in yours, and every rule in "
        "your system prompt still binds you, including the quiz-first rule."
    )

    msgs = [{"role": "system", "content": get_system_prompt(interface)}]
    for m in history:
        msgs.append({"role": "assistant" if m["role"] == "assistant" else "user",
                     "content": m["content"]})
    msgs.append({"role": "user", "content": instruction})
    return msgs


def deliberate(user_input: str, history: list, on_tool=None, interface: str = "voice"):
    """
    Council run. Yields the same ('meta', str) / ('token', str) events as
    llm.stream_final, so every interface consumes it without changes.
    """
    lead = _current()
    panel = members(exclude=str(lead) if lead else "")
    if len(panel) < 1:
        # The lead plus nobody is not a council. Fall back rather than pretending.
        yield from _agent_stream(user_input, history, on_tool, interface)
        return

    # ── 1. lead pass: tools run exactly once, here ────────────────────────────
    findings, lead_draft = [], []
    yield ("meta", f"council of {len(panel) + 1}")   # the lead answers too
    for kind, payload in _agent_stream(
        user_input, history, on_tool, interface,
        on_tool_result=lambda n, a, r: findings.append(f"[{n}] {r}"),
    ):
        if kind == "meta":
            yield ("meta", payload)          # tool activity is still worth showing
        elif kind == "token":
            lead_draft.append(payload)       # captured, not shown — it is a draft

    findings_text = "\n".join(findings)[:6000]
    drafts = [("lead", "".join(lead_draft).strip())]

    # ── 2. the rest answer in parallel, no tools, shared findings ─────────────
    prompt = _member_prompt(user_input, findings_text)
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(panel)) as pool:
        futures = {pool.submit(call_specific, b, prompt, budget(interface)): b
                   for b in panel}
        try:
            done, pending = concurrent.futures.wait(futures, timeout=COUNCIL_TIMEOUT)
        except Exception:
            done, pending = set(), set()
        for fut in pending:
            fut.cancel()                     # a straggler must not hold up the reply
        for fut in done:
            brain = futures[fut]
            try:
                text, err = fut.result()
            except Exception as e:
                text, err = "", type(e).__name__
            if err or not text:
                print(f"[Jarvis] council member '{brain}' dropped ({err or 'empty'}).")
                continue
            drafts.append((str(brain), text))

    drafts = [(n, t) for n, t in drafts if t]
    if len(drafts) < 2:
        # Everyone else failed; the lead already has a complete answer.
        yield ("token", drafts[0][1] if drafts else
               "I could not reach enough of my models to answer properly, sir.")
        return

    # ── 3. synthesis, streamed ───────────────────────────────────────────────
    yield ("meta", f"synthesising {len(drafts)} answers")
    msgs = _synthesis_prompt(user_input, history, drafts, findings_text, interface)
    emitted = False
    for kind, payload in _stream_model(msgs, False, budget(interface)):
        if kind == "text":
            emitted = True
            yield ("token", payload)
        elif kind == "error":
            # Synthesis failed — the lead's draft is still a real answer.
            yield ("token", drafts[0][1])
            return
    if not emitted:
        # The synthesiser returned an empty completion — seen when a provider is being rate-limited
        # and closes the stream with no content. Fall back to the lead's draft.
        print("[Jarvis] synthesis came back empty — using the lead's answer.")
        yield ("token", drafts[0][1])
