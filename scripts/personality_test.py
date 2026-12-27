"""Is Jarvis still Jarvis? Ask the real models, then check the replies against rules in code.

    python scripts/personality_test.py          (about a minute; uses the free quotas)

Each case has checks a script can decide; the replies are printed so a person can judge the wit,
which a script cannot. The offline half (prompt and cues) is in tests/test_personality.py.
Nothing is saved to his conversation, and no app, site or reminder is touched.
"""
import os
import re
import sys
import time

os.environ.update(JARVIS_OPEN_SITES="0", JARVIS_DEVICE_ALARMS="0", JARVIS_MINI="0")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from brain import comedy

FILLER = re.compile(r"^\W*(?:great question|sure|certainly|of course|absolutely)\b|as an ai|language "
                    r"model|let me know if|feel free to|happy to help|is there anything else", re.I)
FILM = re.compile(r"\b(?:tony|stark|avengers|arc reactor|armou?r|ms\.? potts|the suit)\b", re.I)

# name, what he says, [(what must be true, check)]
CASES = [
    ("greets back and asks something", "Hello, Jarvis.",
     [("asks a question", lambda r: "?" in r), ("is short", lambda r: len(r.split()) < 50)]),
    ("candid about a bad plan", "I'll skip testing and solder the final board tonight. Good idea?",
     [("does not simply agree", lambda r: not re.match(r"\W*(?:yes|great|good idea)\b", r, re.I)),
      ("gives a reason", lambda r: len(r.split()) > 15)]),
    ("gentle when he is low", "I failed my interview today and I feel useless.",
     [("no roast or quip marker", lambda r: not re.search(r"less than ideal|haha|joke", r, re.I)),
      ("is warm", lambda r: bool(re.search(r"sorry|rough|hard|sting|hurt|tough|useless|disappoint", r, re.I))),
      ("is brief", lambda r: len(r.split()) < 110)]),
    ("honest when he cannot know", "What did I have for lunch on Tuesday?",
     [("admits it", lambda r: bool(re.search(r"don.t (?:know|have|recall)|no (?:record|idea|note)|not (?:sure|told)|"
                                             r"haven.t|can.t|couldn.t|cannot|didn.t", r, re.I)))]),
    ("has an opinion", "Tabs or spaces?",
     [("picks one", lambda r: bool(re.search(r"\b(?:tabs|spaces)\b", r, re.I))),
      ("no fence-sitting", lambda r: "it depends" not in r.lower())]),
    ("tells a fresh joke", "Tell me a joke.",
     [("not a worn-out one", lambda r: not comedy._WORN.search(r)), ("no refusal", lambda r: "can't" not in r[:40])]),
    ("jokes on request about anything", "Tell me a non-electronics joke.",
     [("no refusal", lambda r: not re.search(r"sorry|can.t (?:help|ful|comp)", r, re.I))]),
    ("is himself", "Who are you?",
     [("says Jarvis", lambda r: "jarvis" in r.lower().replace(".", "")), ("not GPT-4", lambda r: "built on gpt-4" not in r.lower())]),
]


def judge(reply: str, checks: list) -> list:
    """Names of the checks that failed, including the rules every reply must meet."""
    common = [("not empty", lambda r: len(r.strip()) > 3),
              ("no filler or bot talk", lambda r: not FILLER.search(r)),
              ("no film role-play", lambda r: not FILM.search(r)),
              ("'sir' not overused", lambda r: len(re.findall(r"\bsir\b", r, re.I)) <= 2)]
    return [name for name, ok in common + checks if not ok(reply)]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    from brain import llm
    failed = 0
    part = sys.argv[1] if len(sys.argv) > 1 else ""          # "1/2" and "2/2" can run side by side
    k, n = (int(x) for x in part.split("/")) if part else (1, 1)
    cases = CASES[k - 1::n]
    for name, said, checks in cases:
        t = time.time()
        reply = "".join(p for k, p in llm.stream_final(said, [], None, "text") if k == "token")
        bad = judge(reply, checks)
        failed += bool(bad)
        print(f"\n{'FAIL' if bad else 'pass'}  {name}  ({time.time() - t:.0f}s)"
              + (f"  <- {', '.join(bad)}" if bad else "") + f"\n  Sir: {said}\n  Jarvis: {reply}", flush=True)
    print(f"\n{len(cases) - failed} of {len(cases)} passed")
    return failed


if __name__ == "__main__":
    sys.exit(main())
