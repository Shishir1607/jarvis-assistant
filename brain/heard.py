"""Names that speech recognition gets wrong, put right before anything reads the message."""
import re

_CLAUDE_CODE = re.compile(
    r"\b(?:lord|clawed|claud|clod|clode|clawd|cloud|cloud's|claude's|clot)[ -]code\b|"
    r"\bcloud (?:port|court|quote|coat)\b", re.I)
# "What's the difference between USB32 and STM32?": there is no USB32.
_ESP32 = re.compile(r"\b(?:usb|esb|asp|ysp|csp|yes ?p|es p)[ -]?32\b(?![ -]?(?:gb|gigs?|gigabytes?|bits?))", re.I)
_ANTIGRAVITY = re.compile(r"\banti[ -]?gravity\b", re.I)
_CODING = re.compile(r"\b(?:claude|code|coding|ide|editor|agent|gemini|cursor|copilot|install|"
                     r"extension|plugin|app|software|tool)\b", re.I)


# "Jarvis" has been written down as "Jeeves" and in Devanagari.
_JARVIS = re.compile(
    r"\b(?:jeeves|jervis|jarvish|jarvas|jarwis|javis|harvis|jarves|jarbis|gervis|jarvie|"
    r"jarvice|charvis|zarvis)\b|जार्विस|जर्विस|जार्विश|जार्वीस|जरविस", re.I)


# "I want you to tell me about X" is "tell me about X": every tool looks for the plain request.
_WANT_YOU = re.compile(r"^(\W*(?:(?:hey|ok|okay)[ ,]+)?(?:jarvis[ ,.!]+)?)i(?: want|'d like| would like| need) you to (?=\w)", re.I)


# "Set the light color to blue" was written down as "satellite color to blue".
_SATELLITE = re.compile(r"^(\W*(?:(?:hey|ok|okay)[ ,]+)?(?:jarvis[ ,.!]+)?)satellites? (?=colou?rs? to \w)", re.I)


def fix(text: str) -> str:
    text = _CLAUDE_CODE.sub("Claude Code", _JARVIS.sub("Jarvis", text or ""))
    text = _ESP32.sub("ESP32", text)
    text = _WANT_YOU.sub(r"\1", text)
    text = _SATELLITE.sub(r"\1set the light ", text)
    if _ANTIGRAVITY.search(text) and _CODING.search(_ANTIGRAVITY.sub("", text)):
        text = _ANTIGRAVITY.sub("Google Antigravity", text)
        text = re.sub(r"\bGoogle Google\b", "Google", text)
    return text


# His coding tools change monthly, so a question about using them is looked up, not remembered.
DEV_TOOL = re.compile(r"\b(?:claude code|google antigravity|codex|cursor|github copilot|gemini cli|"
                      r"windsurf|openrouter|vs ?code)\b", re.I)
HOW_TO = re.compile(r"\b(?:how (?:do|can|should|to)|best way|use .* (?:with|and|together)|set ?up|"
                    r"what(?:'s| is) new|difference|features?|tips?|worth)\b", re.I)


def about_dev_tool(text: str) -> bool:
    return bool(DEV_TOOL.search(text or "") and HOW_TO.search(text or ""))
