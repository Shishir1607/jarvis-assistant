# brain/toolsets.py
# Send the model only the tools a request could plausibly need.
#
# WHY THIS EXISTS — MEASURED, NOT ASSUMED
#
# By the time Jarvis had files, commands, cards, a ledger and a job-application
# agent, it was sending 44 tool schemas with every request: ~4,600 tokens, on
# top of a ~2,200-token system prompt. Groq's free tier allows 8,000 tokens per
# minute per model — read from its own x-ratelimit headers, not assumed.
#
# So a single request spent 86% of the minute before sir had said a word, and a
# tool-using turn (two or three requests) was guaranteed to exceed it. That is
# the exact pattern every live test showed: the first call worked, the follow-up
# 429'd, and the fall-forward chain retired model after model. The assistant had
# outgrown its own budget one feature at a time.
#
# HOW IT ROUTES
#
# Keyword triggers per toolset, matched against what sir just said AND the last
# thing Jarvis said — so "undo that" or "send it" still reach the toolset the
# previous turn used. Deliberately generous: a needless tool costs ~100 tokens,
# a missing one costs a wrong answer. Small talk gets the core only, which is
# also the right behaviour — "a person who happens to have tools, not a search
# box with a voice".
import re
from config import OWNER, OWNER_CITY

# Always offered. Small, and needed regardless of topic.
CORE = ("web_search", "news_search", "remember_about_me", "recall_about_me")

TOOLSETS = {
    "vault": {
        "tools": ("search_brain", "vault_stats"),
        "triggers": ("my files", "my notes", "my project", "my work", "vault", "indexed",
                     "document", "datasheet", "report", "readme", "what did i",
                     "what does my", "my design", "esp32",
                     "stm32", "kicad", "pcb", "firmware",
                     "according to"),
    },
    "files": {
        "tools": ("read_file", "list_dir", "write_file", "edit_file", "delete_file",
                  "move_file", "undo_file_change", "filesystem_scope"),
        "triggers": ("file", "folder", "directory", "read ", "edit", "change",
                     "write", "create", "delete", "remove", "rename", "move", "undo",
                     "revert", "restore", "save", ".py", ".md", ".txt", ".json", ".c",
                     ".h", ".js", ".jsx", "line ", "code", "fix", "refactor", "bug",
                     "config", "scope", "where can you"),
    },
    "office": {
        "tools": ("create_document", "create_presentation", "open_slide_maker"),
        "triggers": ("word doc", "docx", "document", "report", "essay", "letter", "powerpoint",
                     "power point", "ppt", "presentation", "slides", "slide", "deck", "seminar",
                     "gamma", "canva"),
    },
    "shell": {
        "tools": ("run_command", "command_scope"),
        "triggers": ("run", "execute", "git", "commit", "test", "pytest", "npm", "build",
                     "script", "status", "diff", "branch", "log", "command", "terminal",
                     "install", "pip"),
    },
    "email": {
        "tools": ("draft_email", "list_email_drafts", "read_email_draft",
                  "revise_email_draft"),
        "triggers": ("email", "mail", "draft", "write to", "reply", "message to",
                     "send", "letter", "professor"),
    },
    "reminders": {
        "tools": ("set_reminder", "check_reminders", "cancel_reminder"),
        "triggers": ("remind", "reminder", "alarm", "in an hour", "at ", "tomorrow",
                     "tonight", "minutes", "o'clock", "pm", "am "),
    },
    "apps": {
        "tools": ("open_app_or_folder", "close_app_or_window", "list_open_windows"),
        "triggers": ("open", "launch", "start ", "chrome", "spotify", "vs code",
                     "downloads", "website", "browser", "close", "quit", "exit", "shut",
                     "tabs", "running", "windows"),
    },
    "media": {
        "tools": ("play_music", "music_control", "youtube_videos", "open_in_maps"),
        "triggers": ("youtube", "music", "song", "pause", "unpause", "skip", "rewind", "fast forward", "put on", "video", "videos", "watch", "play ", "map", "maps",
                     "near me", "nearby", "around me", "directions", "restaurant",
                     "cafe", "hotel", "shop near", "route"),
    },
    "lights": {
        "tools": ("light_strip",),
        "triggers": ("wled", "led strip", "light strip", "the lights", "my lights", "lights to",
                     "lights on", "lights off", "strip light"),
    },
    "screen": {
        "tools": ("analyse_screen",),
        "triggers": ("my screen", "on my screen", "stuck in", "stuck with", "this error",
                     "this page", "help me with this", "what am i looking at", "this app",
                     "this website", "this message", "what does this", "what is this",
                     "looking at", "screenshot", "screen share", "the screen",
                     "see my screen", "see what i", "look at my", "my laptop",
                     "what my laptop", "displaying", "on my laptop"),
    },
    "research": {
        "tools": ("research_in_background",),
        "triggers": ("research", "look into", "report back", "deep dive", "dig into",
                     "find out everything", "in the background", "compare"),
    },
    "inbox": {
        "tools": ("check_inbox",),
        "triggers": ("inbox", "email", "emails", "e-mail", "mail", "mails", "gmail",
                     "replied", "reply from", "wrote to me", "message from"),
    },
    "digest": {
        "tools": ("summarize_folder", "find_on_laptop"),
        "triggers": ("folder", "directory", "what's in", "whats in", "what is in",
                     "inside", "summarise", "summarize", "find the document",
                     "find the file", "find my", "where is", "where's", "locate",
                     "search my", "scan my", "on my laptop", "my projects", "my resume",
                     "projects i", "cross-reference", "cross reference"),
    },
    "activity": {
        "tools": ("activity_log",),
        "triggers": ("what did you do", "what have you done", "what you did",
                     "did you open", "did you do", "activity", "your log", "actions"),
    },
    "profile": {
        "tools": ("forget_about_me",),
        "triggers": ("forget", "remove what you know", "delete what you"),
    },
}


def _trigger_re(triggers) -> re.Pattern:
    # A trigger must start a word: "plan" no longer matches "explain", nor "at "
    # "that ". Each false match used to add a whole toolset's schemas to the
    # request. Triggers like ".py" or "#" have no word to start, so match anywhere.
    parts = [(r"(?<![a-z0-9])" if t[0].isalnum() else "") + re.escape(t) for t in triggers]
    return re.compile("|".join(parts))


_TRIGGERS = {name: _trigger_re(ts["triggers"]) for name, ts in TOOLSETS.items()}


def select(user_input: str, history: list = None) -> list:
    """Tool names for this turn: core, plus every toolset whose triggers appear."""
    recent = ""
    for m in reversed(history or []):
        if m.get("role") == "assistant":
            recent = (m.get("content") or "")[:300]
            break
    hay = f"{user_input or ''}\n{recent}".lower()

    chosen = list(CORE)
    offered = re.search(r"\?\s*$|\b(?:shall i|want me to|would you like)\b", recent, re.I)
    for name, ts in TOOLSETS.items():
        if _TRIGGERS[name].search(hay if name != "apps" or offered else (user_input or "").lower()):
            for tool in ts["tools"]:
                if tool not in chosen:
                    chosen.append(tool)
    from tools.wled import near
    if any(near(history)) and "light_strip" not in chosen:
        chosen.append("light_strip")
    return chosen


# For these the tool runs FIRST and the model answers from its result.
_SCREEN_RE = re.compile(
    r"\b(?:screenshot|screen ?shot|(?:look at|see|check|read|scan|analy[sz]e) (?:my|the) screen|"
    r"(?:look at|see|check|scan|analy[sz]e) (?:my |the )?screen again|"
    r"what'?s on (?:my|the) screen|what (?:am i|i'?m|i am) (?:seeing|viewing|looking at))\b",
    re.I)
# Live figures: searched first (the page-reading search), never recalled.
_LIVE_RE = re.compile(
    r"\b(?:price of|prices? (?:of|for|today)|share price|stock price|gold rate|silver rate|"
    r"share value|stock value|trading at|market price|(?:nse|bse) price|"
    r"petrol price|diesel price|sensex|nifty|bitcoin|exchange rate|"
    r"(?:dollar|rupee|euro|pound|usd|inr|eur|gbp|dirham|yen)s? (?:rate|value|(?:to|in|against|vs) (?:the |indian |us )?(?:dollar|rupee|euro|pound|usd|inr|eur|gbp|dirham|yen))|"
    r"(?:value|rate) of (?:the )?(?:dollar|rupee|euro|pound)|convert \d+|"
    r"weather (?:in|today|tomorrow)|who won|live score|score of)\b", re.I)
# The open windows and every browser tab are read in code.
_OPEN_NOW_RE = re.compile(
    r"\b(?:how many|which|what|list (?:the |my |all )?)\s*(?:chrome |browser )?"
    r"(?:tabs?|windows?|apps?|applications?|programs?|folders?)\b.*\b(?:open|running)\b|"
    r"\bwhat(?:'s| is| all is)? (?:open|running)\b|\bopen tabs\b", re.I)
# Always look it up.
_OFFICE_RE = re.compile(
    r"\bwho(?:'s| is| are| was)\s+(?:the\s+)?(?:current\s+|present\s+|new\s+|now\s+)?"
    r"(?:chief minister|cm|deputy chief minister|prime minister|pm|president|vice president|"
    r"governor|ceo|chairman|chairperson|captain|coach|(?:\w+\s)?minister|speaker|mayor|"
    r"chief justice|head coach|leader of the opposition|chief election commissioner|"
    r"director|vice chancellor|principal|owner)\b", re.I)
# "Research X (and report back)" — a model once SAID it had started this without calling the tool.
# Started in code, it cannot be a false claim. Asked to search, he searches. "Look up my notes on
# filters" is not one of these: that may be his own files.
_SEARCH_FOR_RE = re.compile(
    r"^\W*(?:(?:hey|ok|okay|jarvis|please|can you|could you)[, ]+)*(?:search (?:on |in |up )?(?:the )?"
    r"(?:web|internet|online|google|net)|google)\b(?: for| and tell me| about)?[\s,:-]+(.{4,})$", re.I | re.S)
# "Tell me about the Statue of Unity" was left to the model: looked up one day, from memory the next.
_ABOUT_RE = re.compile(r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:please )?(?:(?:can|could|will) you )?(?:please )?"
                       r"tell me (?:something |more |a (?:little|bit) )?about (.{3,120})$", re.I)
# His own things, Jarvis himself, and what other tools know better.
_HIS_OWN_RE = re.compile(r"\b(?:me|my|mine|you|your|yourself|us|our|it|this|that|these|those|him|her|them|jarvis|project|resume|"
                         r"reminders?|weather|news|headlines|plans?|schedule|calendar|lights?|screen|laptop|phone|battery|files?|day)\b", re.I)
_RESEARCH_RE = re.compile(
    r"^(?:(?:hey |ok )?jarvis[, ]+)?(?:please |can you |could you )?(?:research|look into|dig into|"
    r"do (?:some |a )?(?:deep )?research (?:on|into)|deep dive into)\b|\breport back\b", re.I)
# It is the day's Indian news.
_OPEN_VERB_RE = re.compile(
    r"^\W*(?:(?:hey|ok|okay|please|now|and)[ ,]+)*(?:jarvis[ ,]+)?(?:please[ ,]+)?"
    r"(?:open|launch|start|go to|take me to|bring up)\b", re.I)
# "Open an AI tool to make a presentation": the site comes from a fixed list (tools/office.py).
_SLIDE_SITE_RE = re.compile(
    r"\bopen\b.{0,40}\b(?:ai|gamma|canva|copilot|slidesgo|beautiful)\b.{0,60}"
    r"\b(?:ppt|powerpoint|presentations?|slides?|decks?)\b|"
    r"\bopen\b.{0,30}\b(?:ppt|powerpoint|presentations?|slides?)\b.{0,30}\bai\b", re.I)
_NEWS_RE = re.compile(r"\b(?:news|headlines?|newsreader|trending)\b", re.I)
# "What's my plan today": the day's reminders are fetched in code. The 20b fallback answered "good
# morning" with an invented plan.
_GREET_RE = re.compile(
    r"\b(?:what'?s|what is|whats) (?:my|the) plan(?: for)? today\b|\btoday'?s plan\b|"
    r"\bwhat(?:'?s| is) on (?:for )?today\b|\bwhat do i have today\b", re.I)
# "Any new emails?" is read from the inbox, never answered from memory.
_INBOX_RE = re.compile(
    r"(?:\b(?:check|read|any|new|unread|latest|recent)\s+(?:my\s+|the\s+)?(?:new\s+|unread\s+|latest\s+)?"
    r"(?:e-?mails?|mails?|inbox|gmail)\b|\bmy inbox\b)"
    r"(?!\s*(?:drafts?|settings?|setup|signature|filters?|app)\b)|"
    r"\bdid (?:\w+ ){1,3}(?:reply|respond|email|mail|write back)\b",
    re.I)
_WHO_MAILED_RE = re.compile(
    r"\bdid (?:(?:anyone|anybody|someone|somebody) (?:from|at) )?(?:the |my )?((?:\w+ ){0,2}\w+) "
    r"(?:reply|respond|email|mail|write back)", re.I)
# "What did you do today?" is read from the activity log, not recalled.
_ACTIVITY_RE = re.compile(
    r"\bwhat (?:did|have) you (?:do|done|been doing)\b|\bwhat you did\b|\byour activity\b|"
    r"\bactivity log\b", re.I)
_NEWS_FILLER = re.compile(
    r"\b(?:what'?s|what is|whats|the|latest|recent|news|jarvis|please|tell me|give me|"
    r"any|updates?|headlines?|newsreader|about|on|hey|today|in|trending|now|right)\b", re.I)


# Words that only say WHICH news, or are filler around it.
_NEWS_SCOPE = re.compile(
    r"\b(?:international|world|global|worldwide|abroad|national|india|indian|domestic|country|"
    r"both|and|going|around|happening|like|tell|me|recent|the|is|are|what|whats|what's|"
    r"of|all|some|give|top|main|big|biggest|stories|story|across)\b", re.I)


_CHAT_WORDS = set("""a an the and or but so if then than that this these those there here it its it's
i i'm i've i'd me my we our you your he she they them his her what what's whats who whom which when
where why how is are was were be been being am do does did have has had will would can could should
about above after again all also any as at because before both by for from get got going gone happening
happen happens heard hear hearing in into just kind know like lot lots many more most much news no not
now of on one only other out over pretty quite really right same say some still such tell telling than
to today tonight too very want well with without yes yesterday latest recent recently things thing
something anything everything especially different interesting actually basically anyway please
jarvis sir hey hi hello ok okay good morning evening afternoon give show let lets let's see tell
update updates headlines headline trending top big main stories story across around week month
stop wait hold pause cancel enough quiet listen sorry anyway instead new next first then also again
thank thanks thankyou cheers
read play speak aloud loud out-loud show open bring check some
today's tonight's yesterday's week's morning's evening's days day's
""".split())
_GEO = {"india", "indian", "usa", "us", "u.s.", "america", "american", "world", "global", "international",
        "national", "domestic", "country", "worldwide", "abroad"}


def _news_topic(text: str) -> str:
    """The subject of a chatty news question: its proper nouns and acronyms
    ("Acme CEO"), else its few content words. Places only say where, so they
    are dropped unless nothing else is left."""
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9.&'-]*", text)
    keep = [w.strip(".'-") for w in words
            if w.lower().strip(".'-") not in _CHAT_WORDS and len(w.strip(".'-")) > 1]
    specific = [w for w in keep if w.lower() not in _GEO]
    caps = [w for w in specific if w[0].isupper() or w.isupper()]
    chosen = caps or specific
    if not chosen:
        chosen = keep
    seen, out = set(), []
    for w in chosen:
        if w.lower() not in seen:
            seen.add(w.lower())
            out.append(w)
    return " ".join(out[:4])


_AGAIN_RE = re.compile(r"\b(?:are you sure|you sure|check again|look again|re-?check|"
                       r"double[- ]?check|is that right|really\?)", re.I)


def _last_user(history) -> str:
    for m in reversed(history or []):
        if m.get("role") == "user":
            return str(m.get("content") or "")
    return ""


def _last_was_screen(history) -> bool:
    return bool(_SCREEN_RE.search(_last_user(history)))


_TODAY_FACT_RE = re.compile(
    r"\b(?:something|anything|a fact|fun fact|one thing)\b[^.?!]{0,30}\b(?:interesting|fun|cool|new)\b"
    r"[^.?!]{0,30}\b(?:today|this day)\b|\bon this day\b|\bwhat happened (?:on|this day|today)\b|"
    r"\btoday in history\b", re.I)


# Comparisons of AI tools and developer products are searched first, and the answer rests on the
# results.
_TECH_WORDS = (r"claude(?: code)?|gemini|gpt|chatgpt|codex|copilot|cursor|windsurf|llama|"
               r"deepseek|grok|mistral|anti[- ]?gravity|cloud code|perplexity|flutter|react native|"
               r"kotlin|swift|rust|esp32|arduino|raspberry pi|stm32")
_COMPARE_TECH_RE = re.compile(
    rf"\b(?:which (?:is|one is|would be) (?:better|best)|better|vs\.?|versus|compare|difference between)\b"
    rf"[^.?!]{{0,80}}\b(?:{_TECH_WORDS})\b|\b(?:{_TECH_WORDS})\b[^.?!]{{0,60}}"
    rf"\b(?:or|vs\.?|versus)\b[^.?!]{{0,40}}\b(?:{_TECH_WORDS})\b", re.I)
COMPARE_HINT = ("\n\n[Give your take from the search results only: name what the sources "
                "say, never claim benchmarks, accuracy or features they do not show, and never "
                "assume tools or services he uses unless his profile says so. If the results are "
                "thin, say so and give a judgement by fit, marked as your take.]")

_OWN_MODELS_RE = re.compile(
    r"\b(?:what|which|list|tell me)\b.{0,40}\b(?:models?|llms?|ai|brains?)\b.{0,40}\b(?:you|your|jarvis)\b"
    r"|\byour (?:brain|models?|llms?)\b|\bwhat (?:powers|runs|drives) you\b"
    r"|\bwhat are you (?:running|built|made) (?:on|with|of)\b", re.I)


_WHO_RE = re.compile(
    r"\b(?:about yourself|about you jarvis|who are you|what are you|introduce yourself|"
    r"what can you do|are you (?:chat ?gpt|gpt|claude|gemini|an ai))\b", re.I)
WHO_HINT = ("\n\n[He is asking about YOU. You are Jarvis, the assistant that runs on his own laptop "
            "and phone. You are not one model: you use several free ones in turn (mostly OpenAI's "
            "open gpt-oss models on Groq, then Gemini, Nemotron or Qwen). NEVER say you are GPT-4, "
            "ChatGPT, or built on any single model. What you really do: talk and listen, search "
            "and read the web, open and close apps and sites, see his screen, find and read his "
            "files, check his inbox (read only), set reminders, write code, draft but never send. "
            "Answer in two to four sentences with some character, picking what matters to him.]")

_GREETING_RE = re.compile(
    r"^\W*(?:(?:hey|hi|hello|yo|okay|ok)[ ,!.]*)*(?:jarvis[ ,!.]*)?"
    r"(?:good (?:morning|afternoon|evening)|morning|evening|hi|hey|hello|yo|namaste)?"
    r"[ ,!.]*(?:jarvis|there|buddy|sir)?\W*$", re.I)


def _greeting_hint(text: str) -> str:
    """"Good morning, sir." and nothing else felt like a machine, and the day before,
    a greeting got the previous answer repeated. Give the model something real to say."""
    from datetime import datetime
    now = datetime.now()
    part = ("late at night" if now.hour < 5 else "morning" if now.hour < 12 else
            "afternoon" if now.hour < 17 else "evening" if now.hour < 22 else "late at night")
    facts = []
    try:
        from tools.reminders import due_today
        due = due_today()
        facts.append("STILL AHEAD of him today, not done yet: " + "; ".join(f"{t} at {c}" for t, c in due[:3])
                     if due else "no reminders left today (do not mention that unless useful)")
    except Exception:
        pass
    return (f"\n\n[This is ONLY a greeting; it is {part}. Do not repeat or refer to your last "
            f"answer. Reply in two short, warm sentences: greet him back in your own words, "
            f"working in this if it helps ({' '.join(facts)}), then ask ONE natural question "
            f"that opens the conversation: how he slept, how the day is going, or what you can "
            f"take off his hands. Choose a different one from your recent greetings. Never just "
            f"'Good morning, sir.' Invent no plans, weather or events.]")


# "ESP32 or STM32?": the right part depends on the project, so ask what it is for
# before recommending. Only for engineering choices, and only when he has not already said.
_PART = (r"(?:esp ?-?32\w*|esp ?-?8266|stm ?-?32\w*|arduino\w*|raspberry ?pi\w*|pico|nrf ?5\d+|teensy|"
         r"msp ?430|fpgas?|asics?|jetson\w*|microcontrollers?|mcus?|li-?ion|li-?po|lifepo4|"
         r"i2c|spi|uart|can bus|lora|zigbee|ble|bluetooth|wi-?fi|nb-?iot|mosfets?|bjts?|relays?|ldos?|"
         r"buck|boost|servos?|steppers?|bldc|lidar|radar|ultrasonic|oled|e-?ink|tft|freertos|zephyr|"
         r"kicad|altium|eagle|verilog|vhdl)")
_CHOICE_RE = re.compile(rf"\b{_PART}\b.{{0,40}}\b(?:or|vs\.?|versus)\b.{{0,25}}\b{_PART}\b", re.I)
_PURPOSE_RE = re.compile(
    r"\b(?:for \w+ing|for (?:my|a|an|the|our|this|building|making|reading|controlling|driving|low|high)|project|"
    r"building|making|to (?:build|make|control|read|drive|measure|send|run|power|use)|because|need(?:s)? to|"
    r"battery|difference|differ|explain|what (?:is|are)|how (?:do|does|is))\b", re.I)
ASK_PURPOSE_HINT = (
    "\n\n[He asks which to choose but has not said what it is for, and the answer depends on it. Do "
    "NOT recommend one yet, do not list specifications and do not answer 'it depends' at length. "
    "Reply with ONE short, natural question, in this order: what is he building or using it for, "
    "then the single detail that would settle it. For example: 'What are you building, sir, and "
    "does it have to run on a battery?' If one of his known projects seems likely, ask whether it "
    "is for that one.]")

# "it should know the specifics to give the answer"). Whether something decisive is missing takes
# judgement, so the model judges, under a strict rule. News, facts, figures, how-to and commands
# never get this: those are simply answered.
_ADVICE_RE = re.compile(
    r"\b(?:should i|shall i|which .{0,60}\b(?:should|to (?:buy|get|choose|pick|use|take|learn|do)|is (?:better|best)|"
    r"would you)|what .{0,40}\b(?:should i|to (?:buy|get|choose|pick|gift|wear|cook|learn))|recommend|suggest|"
    r"help me (?:choose|pick|decide|plan)|(?:a )?good .{1,40} for me|is it worth|worth (?:buying|it)|"
    r"plan (?:a|my|me)|best .{1,50} (?:to (?:buy|get|learn|use|visit)|for me))\b", re.I)
SPECIFICS_HINT = (
    "\n\n[He wants a choice or advice. First check what you already know: his message, this "
    "conversation, his profile. Is ONE fact missing that would change your answer (its purpose, "
    "budget, deadline, place, level, who it is for)? If yes, reply with only that: one short, "
    "sharp question that shows you understand his situation, asking for the one or two details that "
    "decide it, and no recommendation yet. If he already gave enough, or it is a matter of taste, "
    "small or easily undone, do NOT ask anything: choose, and give the reason. Never ask for "
    "something he has told you, and never ask just to be polite.]")


def just_asked(history: list = None) -> bool:
    """Jarvis's last reply was a question, so this message is the answer: decide now."""
    for m in reversed(history or []):
        if m.get("role") == "assistant":
            return str(m.get("content", "")).rstrip().endswith("?")
    return False


_BUY_RE = re.compile(r"\b(?:buy|purchase|budget|rupees|rs\.?|price|laptop|phone|headphones?|earbuds|"
                     r"monitor|tablet|camera|bike|scooter|flight|hotel)\b|\u20b9", re.I)


def pending_choice(history: list = None) -> str:
    """The choice he asked about, when Jarvis's last reply was the question about it; else ''."""
    if not just_asked(history):
        return ""
    for m in reversed(history or []):
        if m.get("role") == "user":
            q = str(m.get("content", ""))
            return q if _ADVICE_RE.search(q) or _CHOICE_RE.search(q) or _COMPARE_TECH_RE.search(q) else ""
    return ""


def asks_choice_without_purpose(text: str, history: list = None) -> bool:
    text = text or ""
    tech = _COMPARE_TECH_RE.search(text) and re.search(r"\b(?:or|better|vs\.?|versus)\b", text, re.I)
    if not (_CHOICE_RE.search(text) or tech) or _PURPOSE_RE.search(text) or just_asked(history):
        return False
    before = [str(m.get("content", "")) for m in (history or [])[-6:] if m.get("role") == "user"]
    return not any(re.search(r"\b(?:project|building|making|for (?:my|a|the) )\b", b, re.I) for b in before)


REMINDER_DOUBT_RE = re.compile(
    r"\b(?:why (?:don'?t|didn'?t|did not|do not) you remind|(?:didn'?t|did not|never|forgot to) "
    r"remind(?:ed)? me|you (?:missed|forgot) (?:my|the|a) reminder|reminder (?:didn'?t|did not|never) "
    r"(?:ring|come|go off|work))\b", re.I)
REMINDER_DOUBT_HINT = (
    "\n\n[He says a reminder did not reach him. Look at the reminder status: compare its time "
    "with the time NOW. If it is already past, never say it 'will fire'. Apologise plainly in one "
    "sentence for the missed one, naming it and its time, say the likely cause only if the "
    "status shows one (otherwise say you do not know), and offer to set it again or daily.]")


def _own_models_hint() -> str:
    """The real model list."""
    import config
    names = ", ".join(e.replace(":", " / ") for e in config.BRAIN_CHAIN)
    return ("\n\n[Answer from this list only; do not name any model or component that is not "
            f"in it. Jarvis's brain tries these models in order and falls to the next when one "
            f"is out of free quota: {names}. Speech: Microsoft edge-tts (Ryan/Thomas British "
            f"voice); vision: Gemini. Say which one "
            f"usually answers (the first that is available) and that it varies with free quotas.]")


TODAY_HINT = ("\n\n[Pick ONE event, birth or fact that appears in the search results (one that Google's summary "
              "names, when there is one), give its "
              "year exactly as written, and say it in a sentence or two with a natural reaction. "
              "If the results show none, say you could not find one: never invent one.]")


# "You have seen my current resume, right?": he wrote one from memory, with a wrong
# project description and folder paths in it. The file is read first.
_MY_RESUME_RE = re.compile(r"\b(?:my|the) (?:\w+ )?(?:resume|cv|curriculum vitae)\b", re.I)
RESUME_HINT = ("\n\n[Work from his resume in the search results: use its facts exactly, never add a "
               "technology, date or role that is not there or in what you know about him, and never put "
               "folder paths in it. If the resume was not found, say so in one line. No joke.]")


def forced_tools(user_input: str, history: list = None) -> list:
    """(tool_name, args) to run before the model answers; usually empty. At most one."""
    text = (user_input or "").strip()
    if not text or len(text) > 300:
        return []
    if _OPEN_NOW_RE.search(text):
        return [("list_open_windows", {})]
    if _SLIDE_SITE_RE.search(text):
        site = re.search(r"(?i)gamma|canva|copilot|slidesgo|beautiful", text)
        return [("open_slide_maker", {"site": site.group(0) if site else ""})]
    if _OPEN_VERB_RE.match(text):
        return []
    if REMINDER_DOUBT_RE.search(text):
        return [("check_reminders", {})]
    choice = pending_choice(history)
    if choice and _BUY_RE.search(choice + " " + text) and len(text.split()) > 1:
        # What is on sale, and for how much, is looked up.
        return [("web_search", {"query": re.sub(r"\s+", " ", f"{choice} {text}").strip(" ?.")[:200]
                                + " India price"})]
    if asks_choice_without_purpose(text, history):
        return []                       # one question back first; nothing to look up yet
    from brain.heard import about_dev_tool
    if about_dev_tool(text) and not _COMPARE_TECH_RE.search(text):
        query = re.sub(r"(?i)\b(?:hey|jarvis|please|tell me)\b[ ,]*", "", text)
        return [("web_search", {"query": re.sub(r"\s+", " ", query).strip(" ?.,")})]
    if _COMPARE_TECH_RE.search(text) and not _LIVE_RE.search(text):
        return [("web_search", {"query": re.sub(r"\s+", " ", re.sub(r"(?i)\b(?:jarvis|hey|which is better|which one is better|tell me)\b[ ,?]*", " ", text)).strip(" ?.,") + " comparison review"})]
    if _TODAY_FACT_RE.search(text):
        from datetime import datetime
        d = datetime.now()
        return [("web_search", {"query": f"What happened on {d:%B} {d.day} this day in history"})]
    # "Click Save skills" then, asked "are you sure?", "you need to select at
    # least one skill first", from memory, contradicting itself. When
    # the last question was about the screen, doubt means look again.
    if _AGAIN_RE.search(text) and _last_was_screen(history):
        return [("analyse_screen", {"question": f"{_last_user(history)} (sir now asks: {text})"})]
    if _SCREEN_RE.search(text):
        return [("analyse_screen", {"question": text})]
    asked = _SEARCH_FOR_RE.match(text)
    if asked and not _NEWS_RE.search(text):
        return [("web_search", {"query": asked.group(1).strip(" ?.,:")[:200]})]
    about = _ABOUT_RE.match(text)
    if about and not _HIS_OWN_RE.search(about[1]):
        return [("web_search", {"query": about[1].strip(" ?.,")})]
    if _RESEARCH_RE.search(text):
        return [("research_in_background", {"topic": text})]
    if _LIVE_RE.search(text) or _OFFICE_RE.search(text):
        return [("web_search", {"query": text})]
    if _MY_RESUME_RE.search(text):
        return [("search_brain", {"query": f"{OWNER} resume"})]
    if _NEWS_RE.search(text):
        low = text.lower()
        world = re.search(r"\b(?:international|world|global|worldwide|abroad)\b", low)
        home = re.search(r"\b(?:national|india|indian|domestic|country)\b", low)
        topic = re.sub(r"\s+", " ", _NEWS_FILLER.sub(" ", _NEWS_SCOPE.sub(" ", text))).strip(" ?.,!")
        # A chatty sentence ("I heard things were pretty different especially with
        # Acme...") left its leftover words as the query and found nothing.
        if len(topic.split()) > 3 or re.search(r"[?']", topic):
            topic = _news_topic(text)
            if topic:
                world = home = None
        if topic and all(w.strip(".,!'-").lower() in _CHAT_WORDS for w in topic.split()):
            topic = ""                  # only chatter left ("Okay stop"): ask for the day's news
        if re.search(r"\b(?:local|nearby|near me|around me|my (?:city|area|town)|in my area)\b", low) \
                and not world:
            return [("news_search", {"query": f"{OWNER_CITY or 'India'} local news today", "days": 2})]
        if world and home:
            return [("news_search", {"query": "india national news today", "days": 2}),
                    ("news_search", {"query": "world news today", "days": 2})]
        if home and not topic and re.search(r"\b(?:national|domestic)\b", low):
            return [("news_search", {"query": "india national news today", "days": 2})]
        for section in ("business", "technology", "sports", "science", "entertainment"):
            if topic.lower() in (section, "tech" if section == "technology" else section):
                return [("news_search", {"query": f"{section} news today", "days": 2})]
        if len(topic) >= 3:
            return [("news_search", {"query": f"{topic} news", "days": 2})]
        return [("news_search", {"query": "world news today" if world else "India top news today",
                                 "days": 2})]
    if _ACTIVITY_RE.search(text):
        low = text.lower()
        return [("activity_log", {"day": "yesterday" if "yesterday" in low else "today"})]
    if _INBOX_RE.search(text):
        # "Did the library reply?" searches for them; anything else is
        # the newest unread mail.
        who = _WHO_MAILED_RE.search(text)
        if who:
            return [("check_inbox", {"search": who.group(1), "unread_only": "false", "count": 5})]
        return [("check_inbox", {})]
    if _GREET_RE.search(text):
        return [("check_reminders", {})]
    return []


_QUIZ_RE = re.compile(r"\b(?:mcqs?|quiz|multiple[- ]choice|questions? on|practice questions?)\b", re.I)
_ATTEMPT_RE = re.compile(r"\b(?:one at a time|let me (?:attempt|try|answer)|without (?:the )?answers?|"
                         r"don'?t (?:give|show|reveal)|no answers?|hide the answers?)\b", re.I)
# "The lights are on the default colour now, sir": they were still blue, and no tool had run.
LIGHTS_HINT = ("\n\n[If sir wants his lights changed, call light_strip and say what it reports. Never say they "
               "changed unless it reported DONE in this very turn.]")
QUIZ_HINT = ("\n\n[Give every question asked for in this one reply, numbered, then an "
             "ANSWER KEY at the end. Maths in plain text, no LaTeX.]")


_STANDING_RE = re.compile(r"\b(?:from now on|going forward|from today on|in future|"
                          r"next time|never again|don'?t ever|stop (?:saying|giving|telling|"
                          r"adding|calling))\b", re.I)
# Corrections were acknowledged and not saved:
_CORRECTION_RE = re.compile(
    r"\b(?:correction|that'?s (?:wrong|not right|incorrect)|not correct|(?:was|is)n'?t part of|"
    r"(?:was|is) not part of|renamed|same project|update (?:your|the) memory|"
    r"remember (?:that|this)|note (?:that|this) down|keep in mind)\b", re.I)
_QUESTION_RE = re.compile(r"\?\s*$|^\s*(?:so\s+|and\s+|okay\s+|jarvis,?\s+)*(?:what|which|who|"
                          r"how|when|where|why|is|are|do|does|did|can|could|will|tell me)\b", re.I)
STANDING_HINT = ("\n\n[If sir is stating a lasting preference, or a fact about himself, or "
                 "correcting one, call remember_about_me now (when correcting, reuse the "
                 "existing key, e.g. 'projects'), then say in one line what you noted.]")

# "Be sarcastic and funny now and then ... like my friend". Left to the
# prompt alone, a model jokes every time or never; a dice roll keeps it "now
# and then", and never on bad news, health or a live figure.
# 0.3 came out as a joke in half the replies of a 20-turn chat, most of them
# the same jab; the persona also joked off-roll. 0.2, a
# fresh target each time, and an explicit "no joke" on the other turns.
WIT_CHANCE = 0.2
_NO_JOKES_RE = re.compile(
    r"\b(?:no (?:more )?(?:jokes?|sarcasm)|without (?:any )?jokes|leave (?:the )?jokes|"
    r"(?:don'?t|do not|stop|quit) (?:make |making |crack |cracking |tell |telling |with )?"
    r"(?:any |the |your |those )?(?:jokes?|joking|sarcasm)|stop (?:being )?(?:funny|sarcastic)|"
    r"be serious|enough (?:of )?(?:the )?jokes|not (?:in the|in a) mood for jokes)\b", re.I)
NO_JOKE_HINT = ("\n\n[No joke, sarcasm or playful closing line in this reply: stop when the answer "
                "is complete.]")
_CODE_ONLY_RE = re.compile(r"\bcode only\b|\bonly (?:the )?code\b|\bjust (?:the )?code\b|\bno explanation\b", re.I)
CODE_ONLY_HINT = ("\n\n[Reply with one fenced code block (```language) and nothing before or after it.]")
# On ordinary turns "no sarcasm" also flattened his manner into any chatbot's.
_SUBJECT_RE = re.compile(r"\b(?:laplace|fourier|z[- ]transform|derive|derivation|proof of|prove)\b", re.I)
SUBJECT_HINT = ("\n\n[He is an electronics student: take the meaning from signals, circuits, control or "
                "communication (Laplace = the Laplace transform, its definition and properties, unless he says "
                "probability), and say in a few words which you took. Write maths as plain text with round "
                "brackets, e^(-st), never curly ones. No heading "
                "called 'Next step'.]")
PLAIN_HINT = ("\n\n[No joke added to this reply. Keep your own voice: calm, exact, courteous, a "
              "British aide. Reply only to what he just said. Never list facts about him: mention one "
              "only if this answer depends on it.]")
_ASK_JOKE_RE = re.compile(r"\b(?:tell|crack|say|give) (?:me |us )?(?:a |another |one more |some )?"
                          r"(?:funny )?jokes?\b|\bmake me laugh\b|\bsomething funny\b", re.I)
_SERIOUS_RE = re.compile(r"\b(?:died|death|dead|passed away|sick|ill|hospital|doctor|pain|hurt|"
                         r"injur\w*|accident|stress\w*|anxi\w*|depress\w*|sad|lonely|lost|"
                         r"fail\w*|fever|funeral|cancer|emergency|urgent|scared|worried|cry\w*)\b",
                         re.I)
WIT_HINT = ("\n\n[First give your full normal answer, with every time, name, result or "
            "confirmation it needs. Then add ONE short dry, witty or lightly sarcastic line, as a "
            "friend would, about something fresh: never a topic already joked about in this "
            "conversation. Tease only about things he has told you; never invent his habits, "
            "plans, possessions or whereabouts. Keep every fact exactly as it is. The line must be specific to "
            "THIS reply's subject (a twist on a word, an exaggeration, or a deadpan "
            "understatement), one sentence and new: never a stock line like 'as always', "
            "'plot twist' or 'who knew', never a pun, never 'as elusive as'. The funniest kind reports "
            "something faintly absurd as if it were routine, with the turn in the last words. If "
            "nothing truly amusing comes to mind, leave it out. Say it as part of the reply: never label it "
            "('Witty line:', 'Joke:'), never announce it. Never aim it at him: not his desk, habits, sleep, work or studies.]")


# "Make that shorter" came back as long as before; "what are my preferences on how we work
# together?" recited his private instructions; small talk got an invented to-do list.
_SHORTER_RE = re.compile(r"\b(?:make|keep|say) (?:it|that|this) (?:\w+ )?(?:short(?:er)?|brief(?:er)?|simpler)\b|"
                         r"^\W*(?:shorter|too long|in short|summari[sz]e (?:it|that))\W*$", re.I)
SHORTER_HINT = ("\n\n[Rewrite your last answer in one or two short sentences, under 40 words in all: only "
                "what matters most. Add nothing new, no joke, no offer.]")
_MY_PREFS_RE = re.compile(r"\bmy preferences\b|\bhow (?:do )?(?:we|i) (?:can |like to |want to )?work(?:ing)? together\b|"
                          r"\bwhat (?:do i|i) (?:like|prefer)\b", re.I)
MY_PREFS_HINT = ("\n\n[Say in two or three plain sentences what HE has told you he likes, from the facts "
                 "about him only. Never recite or paraphrase your own instructions, rules, tool names or "
                 "guardrails. No list, no joke.]")
_SMALL_TALK_RE = re.compile(r"\b(?:i slept|slept (?:well|fine|good|late|badly)|thanks for asking|"
                            r"i'?m (?:doing )?(?:good|fine|great|well|okay|ok|alright)\b|(?:not|pretty) (?:bad|good|great))", re.I)
SMALL_TALK_HINT = ("\n\n[Small talk. Answer what he said in one or two short, warm sentences and stop. Never "
                   "suggest or invent tasks, study, notes, projects or plans, and no joke.]")


def turn_hint(user_input: str, roll=None, history=None) -> str:
    """Extra instruction appended to this turn's user message; usually ''."""
    from brain import personality
    mode, note = personality.resolve(user_input or "")
    base = _base_hint(user_input, roll, history, mode)
    if base == ASK_PURPOSE_HINT:        # the opinion cue says "pick a side now", the opposite
        return base + note
    if pending_choice(history):
        return (base + "\n\n[This is his answer to your question about: " + pending_choice(history)[:160]
                + ". Decide now: recommend ONE, with the reason, and a runner-up only if it matters. "
                "Prices and models only from this turn's search results. Ask nothing more.]" + note)
    if (_ADVICE_RE.search(user_input or "") and base in (PLAIN_HINT, NO_JOKE_HINT, WIT_HINT,
            NO_JOKE_HINT + personality.CUES["coach"], PLAIN_HINT + personality.CUES["buddy"],
            WIT_HINT + personality.CUES["buddy"]) and not _LIVE_RE.search(user_input or "")):
        return NO_JOKE_HINT + SPECIFICS_HINT + note
    return base + personality.human_cue(user_input) + note


def _base_hint(user_input: str, roll, history, mode: str) -> str:
    import random
    from brain import personality
    text = user_input or ""
    if _TODAY_FACT_RE.search(text):
        return TODAY_HINT
    if REMINDER_DOUBT_RE.search(text):
        return REMINDER_DOUBT_HINT
    if text.strip() and _GREETING_RE.match(text):
        return _greeting_hint(text)
    if _SHORTER_RE.search(text):
        return SHORTER_HINT
    if _MY_PREFS_RE.search(text):
        return MY_PREFS_HINT
    if _SMALL_TALK_RE.search(text) and len(text.split()) <= 12 and not _SERIOUS_RE.search(text):
        return SMALL_TALK_HINT
    if _MY_RESUME_RE.search(text):
        return RESUME_HINT
    if _OWN_MODELS_RE.search(text):
        return _own_models_hint()
    if _WHO_RE.search(text):
        return WHO_HINT
    if asks_choice_without_purpose(text, history):
        return ASK_PURPOSE_HINT
    from tools.wled import near
    if any(near(history)):
        return LIGHTS_HINT
    if _COMPARE_TECH_RE.search(text):
        return COMPARE_HINT
    if _SUBJECT_RE.search(text) and not _QUIZ_RE.search(text):
        return SUBJECT_HINT
    if _QUIZ_RE.search(text) and not _ATTEMPT_RE.search(text):
        return QUIZ_HINT
    if _INBOX_RE.search(text):
        return INBOX_HINT
    if _CORRECTION_RE.search(text) or (_STANDING_RE.search(text)
                                       and not _QUESTION_RE.search(text)):
        return STANDING_HINT
    if _SERIOUS_RE.search(text):
        # Never again.
        return KIND_HINT
    if _CODE_ONLY_RE.search(text):
        return CODE_ONLY_HINT
    if _LIVE_RE.search(text) or _NEWS_RE.search(text):
        return NO_JOKE_HINT
    if _ASK_JOKE_RE.search(text):
        return ""
    # "Leave the jokes aside" holds for the rest of the conversation.
    asked = [m.get("content", "") for m in (history or [])[-30:] if m.get("role") == "user"]
    if _NO_JOKES_RE.search(text) or any(_NO_JOKES_RE.search(str(a)) for a in asked):
        return NO_JOKE_HINT
    cue = personality.CUES.get(mode, "")
    if mode == "coach":
        return NO_JOKE_HINT + cue
    if mode == "roaster":
        return personality.CUES["roaster"] + "\n" + personality.CRAFT
    if roll is None and len(text.split()) < 6:
        return PLAIN_HINT + cue
    if (roll if roll is not None else random.random()) < WIT_CHANCE:
        return WIT_HINT + cue
    return PLAIN_HINT + cue


INBOX_HINT = ("\n\n[Sir means his INBOX (mail he received), not drafts. From the check_inbox "
              "result: say how many are unread, then name at most three that look personal or "
              "important (people, college, jobs, bills) by sender and subject in plain words; "
              "lump obvious newsletters and promotions together in one clause. No joke.]")

KIND_HINT = ("\n\n[He may be having a hard time. Reply as a kind, warm friend in 2-3 sentences: "
             "no jokes, no teasing, no sarcasm.]")


def schemas_for(names: list, all_schemas: list) -> list:
    """Filter the full OpenAI-format schema list down to `names`, in order."""
    wanted = set(names)
    return [s for s in all_schemas if s["function"]["name"] in wanted]


def groups_for(names: list) -> list:
    """Which toolsets a selection drew on — for logging and the doctor."""
    s = set(names)
    return [g for g, ts in TOOLSETS.items() if s & set(ts["tools"])]
