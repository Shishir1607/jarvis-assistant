# "I don't want tokens to simply go to waste").
#
# Measured that day: every question carried 3,465 tokens of instructions, and Groq's free tier allows 8,000 a
# minute for each model, counting the room RESERVED for a reply as spent. Two questions a minute emptied it, and
# the third went to a slower model (74 s once). Repeating the same instructions is not discounted there.
# So: a rule about files goes only with a turn that may touch files, a short question reserves a short reply,
# and how much is left this minute is remembered, not found out by being refused.
import re
import time

_FILES = {"read_file", "list_dir", "write_file", "edit_file", "delete_file", "move_file", "find_on_laptop",
          "summarize_folder", "search_brain", "filesystem_scope", "undo_file_change", "run_command"}
# (how the rule starts, the tools it is about, his words that call for it). Anything not listed always goes.
_RULES = [
    ("Write links in full", _FILES | {"youtube_videos"}, r"link|url|site|page|path|folder|file|where"),
    ("Maths in plain text", set(), r"deriv|formula|equation|calculat|solve|integral|math|circuit|resist|voltage|gain|filter|theorem|transform|\d ?[-+*/^=] ?\d|how (?:much|many)|frequency|ohm|proof|prove|numerical|why|how"),
    ("Quizzes and MCQ", set(), r"quiz|mcq|question|answer|test me|think|^\W*(?:hmm+|\.|i give up)"),
    ("Hateful or abusive", {"analyse_screen"}, r"hat(?:e|red|eful)|abus|racis|slur|insult|offensive|threat|comment|post|troll|bully"),
    ("Shares mean", set(), r"share|stock|nse|bse|nifty|sensex|invest|price|trading"),
    ("If sir says a figure is wrong", set(), r"wrong|incorrect|sure|not (?:right|true|correct)|mistake|check again|really|actually|but "),
    ("Apologise like a person", set(), r"wrong|mistake|sorry|no\b|not|did ?n.t|does ?n.t|why|again|already|still|told|said"),
    ("You can open apps", {"open_app_or_folder", "analyse_screen"}, r"open|screen|see|can you"),
    ("When sir asks you to note", set(), r"note|remember|update|save|forget|my\b"),
    ("You can close them too", {"close_app_or_window"}, r"close|quit|exit"),
    ("Never name a video", {"youtube_videos", "play_music", "open_in_maps"}, r"video|article|book|product|shop|restaurant|recommend|suggest|watch|read|buy|best|movie|film|song|music|map"),
    ("If sir doubts what you said about his screen", {"analyse_screen"}, r"screen|sure|look"),
    ("Something already opened", set(), r"open|launch|start|show"),
    ("Prefer sir's own files", _FILES, r"file|folder|document|project|notes?|resume|report"),
    ("A folder or file name", _FILES, r"file|folder|document|project"),
    ("Word and PowerPoint", {"create_document", "create_presentation"}, r"word|powerpoint|ppt|slides?|presentation|document|report|letter"),
    ("Emails come only", {"check_inbox"}, r"e-?mails?|inbox|gmail|mail"),
    ("\"What did you do?\"", {"activity_log"}, r"did you|have you|you did|what happened"),
    ("Read a file before editing", _FILES, r"file|folder|edit|delete|change|run|command"),
    ("Code: use the language", set(), r"code|program|script|function|verilog|vhdl|python|\bc\b|pins?|register|esp32|stm32|arduino|sensor|circuit|board|firmware|driver|debug|error|i2c|spi|uart"),
]


def prompt(full: str, tools, asked: str) -> str:
    """The system prompt without the rules this turn cannot need. A rule is one "- " item, whole or not at all."""
    if tools is None:
        return full
    names = {t["function"]["name"] for t in tools}
    out = []
    for item in re.split(r"(?m)^(?=- |\S)", full):
        rule = next((r for r in _RULES if item.startswith("- " + r[0])), None)
        if rule is None or rule[1] & names or re.search(r"(?:\b|^)(?:" + rule[2] + ")", asked or "", re.I):
            out.append(item)
    return "".join(out)


# ── how long an answer may be ────────────────────────────────────────────────
_DETAIL = re.compile(r"\b(?:in detail|detailed|elaborate|step[- ]by[- ]step|full|complete|everything|all (?:the|of)|in depth|"
                     r"essay|letter|report|list|table|code|program|script|function|prompt|write|draft|mcqs?|quiz|questions|"
                     r"explain more|tell me more|go on|continue|long(?:er)?|\d+ (?:points|ways|examples|ideas|lines|words|questions))\b", re.I)
SHORT = ("\n\n[Length: he hears this read out and must be able to follow it. The answer first, then only what matters: "
         "at most three short sentences, about 50 words, no bullets or headings. He will ask if he wants more.]")
STEPS = ("\n\n[Length: at most 120 words. The result first, then only the few steps that lead to it, one short line each.]")


def length(asked: str, tier: str) -> str:
    """"Very, very big for me to follow up": 182 words on a skin question."""
    if _DETAIL.search(asked or ""):
        return ""
    return STEPS if tier == "heavy" else SHORT


ROOM = {"light": 700, "standard": 800}        # reserved for the reply; gpt-oss also thinks inside it


def reply_room(asked: str, tier: str, most: int) -> int:
    return most if _DETAIL.search(asked or "") else min(most, ROOM.get(tier, most))


HISTORY = {"light": 2000, "standard": 3000}   # characters of earlier talk; heavy keeps it all


# ── what is left of this minute ──────────────────────────────────────────────
_left = {}                 # model -> (tokens left, when, tokens a minute)


def note(model: str, headers) -> None:
    try:
        _left[model] = (float(headers["x-ratelimit-remaining-tokens"]), time.monotonic(),
                        float(headers["x-ratelimit-limit-tokens"]))
    except (KeyError, TypeError, ValueError):
        pass


def wait_for(model: str, need: float) -> float:
    """Seconds until this model can take a request of that size; 0 when it can now, or nobody knows."""
    if model not in _left:
        return 0
    left, at, limit = _left[model]
    now = min(limit, left + (time.monotonic() - at) * limit / 60)
    return 0 if need <= now else min(60.0, (need - now) * 60 / limit)
