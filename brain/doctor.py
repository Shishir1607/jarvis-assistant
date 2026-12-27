# brain/doctor.py
# Health check for the brain chain:  python -m brain.doctor
#
# Free model IDs get renamed, throttled and retired with little notice, and a
# stale entry in config.BRAIN_CHAIN fails silently — Jarvis just quietly falls
# forward to a weaker model. This prints exactly which providers hold a key,
# which models actually answer, and whether each one can call a tool, so a dead
# entry takes seconds to spot instead of a debugging session.
import os
import sys

import requests

from config import BRAIN_CHAIN, PROVIDERS
from brain.llm import Brain, OPENAI_TOOLS, TIMEOUT

PING = [
    {"role": "system", "content": "You are a test harness. Answer in one short sentence."},
    {"role": "user", "content": "Reply with the single word: online."},
]
# A prompt that should make any tool-capable model reach for web_search.
TOOL_PING = [
    {"role": "system", "content": "Use your tools when the question needs current information."},
    {"role": "user", "content": "What is the top technology news headline right now?"},
]


def _probe(brain: Brain, messages: list, with_tools: bool):
    """Returns (ok, detail). Never raises — a dead provider is a normal result."""
    body = {"model": brain.model, "messages": messages, "max_tokens": 64}
    if with_tools:
        body["tools"] = OPENAI_TOOLS
        body["tool_choice"] = "auto"
    try:
        r = requests.post(
            f"{brain.base_url}/chat/completions",
            headers=brain.headers(), json=body, timeout=TIMEOUT,
        )
    except Exception as e:
        return False, type(e).__name__
    if not r.ok:
        # Provider error bodies carry the useful part — quota, bad model ID, etc.
        try:
            msg = (r.json().get("error") or {}).get("message", "")
        except Exception:
            msg = r.text[:80]
        return False, f"HTTP {r.status_code}: {msg[:90]}"
    msg = r.json()["choices"][0]["message"]
    if with_tools:
        calls = msg.get("tool_calls") or []
        return bool(calls), (calls[0]["function"]["name"] if calls else "no tool call")
    return True, (msg.get("content") or "").strip().replace("\n", " ")[:40]


def main() -> int:
    print("\nJarvis brain check")
    print("=" * 74)

    keyed = [p for p, (_, env) in PROVIDERS.items() if env and os.getenv(env)]
    print("Providers with a key:", ", ".join(keyed) if keyed else "NONE")
    missing = [env for _, env in PROVIDERS.values() if env and not os.getenv(env)]
    if missing:
        print("Missing keys        :", ", ".join(missing))
    print("-" * 74)

    working = 0
    for entry in BRAIN_CHAIN:
        provider, _, model = entry.partition(":")
        if provider not in PROVIDERS or not model:
            print(f"  ?  {entry:<52} malformed chain entry")
            continue

        brain = Brain(provider, model)
        if not brain.usable:
            _, env = PROVIDERS[provider]
            print(f"  -  {entry:<52} skipped ({env} not set)")
            continue

        ok, detail = _probe(brain, PING, with_tools=False)
        if not ok:
            print(f"  X  {entry:<52} {detail}")
            continue

        tool_ok, tool_detail = _probe(brain, TOOL_PING, with_tools=True)
        working += 1
        mark = "OK " if tool_ok else "~  "
        note = f"tools: {tool_detail}" if tool_ok else f"NO TOOL CALL ({tool_detail})"
        print(f"  {mark}{entry:<52} {note}")

    # The council draws from a separate list, so report it separately.
    from config import COUNCIL_MODE, COUNCIL_MAX
    from brain.council import members
    from brain.llm import _current
    print("-" * 74)
    lead = _current()
    panel = members(exclude=str(lead) if lead else "")
    print(f"Council: mode={COUNCIL_MODE}, max={COUNCIL_MAX}")
    if lead and panel:
        print(f"  lead    {lead}")
        for m in panel:
            print(f"  member  {m}")
        print(f"  -> {len(panel) + 1} models deliberate, 1 answer comes out")
    else:
        print("  Not enough keyed members — Jarvis will answer with one model.")
        print("  Add GITHUB_TOKEN and/or NVIDIA_API_KEY for the smart free ones.")

    # The vault is what makes this Jarvis his rather than generic — report it.
    print("-" * 74)
    try:
        from tools.vault import stats as vault_stats
        print(vault_stats())
    except Exception as e:
        print(f"Vault: unavailable ({type(e).__name__}: {e})")

    print("-" * 74)
    if working:
        print(f"{working} of {len(BRAIN_CHAIN)} entries reachable. Jarvis will use the "
              f"topmost one and fall forward as quotas run out.")
        return 0

    print("No brain is reachable. Add a free key to jarvis/.env — GROQ_API_KEY from")
    print("https://console.groq.com/keys is issued instantly and needs no card.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
