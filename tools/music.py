# tools/music.py: play a song on YouTube Music.
#
# "Play the first song that you see in my screen and open it in YouTube music" played a YouTube
# video instead, because the only tool that could play anything searched YouTube. This one
# searches YouTube Music's own songs and opens the song there. YouTube is used only if he says so.
import re

_NUM = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "last": -1}
_LEAD = (r"^(?:(?:hey|ok|okay|hi|so|now|and|then)[ ,]+)*(?:jarvis[ ,]+)?(?:(?:can|could|will|would) you )?"
         r"(?:please )?(?:play|put on)\s+")
_WHERE = re.compile(r"(?:[ ,]*(?:and )?(?:open it )?\b(?:on|in|from|and|using|with) (?:the |my )?(?:youtube|yt) music(?: website| app| site)?\b)"
                    r"|[ ,]+(?:for me|please|now|jarvis)(?=[ .!?]*$)", re.I)
_ON_SCREEN = re.compile(r"\b(?:(first|second|third|fourth|fifth|sixth|last|\d(?:st|nd|rd|th))\s+)?(?:song|music|track|one)\b.*"
                        r"\b(?:screen|you see|you can see|i(?: a|')m seeing|(?:there|shown|listed|showing) (?:on|in))\b", re.I)
_ORDINAL = re.compile(r"\b(first|second|third|fourth|fifth|sixth|last|\d(?:st|nd|rd|th))\s+(?:song|music|track)\b", re.I)
# The model picks and calls play_music.
_VAGUE = re.compile(r"^(?:it|that|this|that one|this one|them|(?:some|any|a|the|good|nice|new|more|other|another|"
                    r"different|random|upbeat|calm|relaxing|something|anything)?\s*(?:music|songs?|tracks?|tunes?|"
                    r"something|anything)(?: .*)?|(?:(?:the|a|good|nice|new|another|other|different|random) )?one(?: (?:(?:of|from|by|that|which|for|with|like|"
                    r"song|track|tune|in|on)\b.*|more(?: song| track)?))?|some .*|something .*|anything .*|(?:the )?next.*|(?:the )?previous.*)$", re.I)
_NOT_MUSIC = re.compile(r"\b(?:video|videos|game|games|chess|movie|film|trailer|episode|podcast|lecture|"
                        r"on youtube(?! music)|in youtube(?! music)|spotify|netflix|role|part|along)\b", re.I)


def wanted(text: str):
    """('song', name) or ('screen', which) for a request to play one exact thing, else None."""
    text = (text or "").strip()
    if not re.match(_LEAD, text, re.I) or len(text) > 160:
        return None
    if _NOT_MUSIC.search(text):
        return None
    what = re.sub(_LEAD, "", text, flags=re.I)
    m = _ON_SCREEN.search(what)
    o = _ORDINAL.search(what)
    if m or (o and re.search(r"\b(?:youtube|yt) music\b", text, re.I)):
        word = ((o.group(1) if o else None) or (m.group(1) if m else None) or "first").lower()
        return "screen", _NUM.get(word) or int(word[0])
    what = _WHERE.sub("", what).strip(" .,!?\"'")
    what = re.sub(r"^(?:the |a )?(?:song|track)(?: called| named)?\s+", "", what, flags=re.I).strip(" \"'")
    if not what or _VAGUE.match(what):
        return None
    return "song", what


def _find(query: str):
    """(video id, title) of the best matching song on YouTube Music, or None."""
    import urllib.parse
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True,
            "playlistend": 5, "socket_timeout": 6}
    with yt_dlp.YoutubeDL(opts) as y:
        info = y.extract_info("https://music.youtube.com/search?q=" + urllib.parse.quote_plus(query) + "#songs",
                              download=False)
        for e in info.get("entries") or []:
            if e.get("id") and e.get("title") and len(e["id"]) == 11:
                return e["id"], e["title"]
    return None


def play(query: str) -> str:
    query = (query or "").strip()
    if not query:
        return "No song was named. Ask sir which one."
    import threading
    from tools import player
    hush = threading.Thread(target=player.control, args=("pause",), daemon=True)
    hush.start()                            # or the last song carries on under the new one
    try:
        hit = _find(query)
    except Exception as e:
        return f"NOT PLAYED: YouTube Music could not be searched ({type(e).__name__})."
    if not hit:
        return f"NOT PLAYED: YouTube Music has no song called '{query}'."
    hush.join(6)
    from tools.files import open_url
    open_url(f"https://music.youtube.com/watch?v={hit[0]}")
    return f"PLAYING on YouTube Music: {hit[1]}"


def song_on_screen(which: int = 1) -> str:
    """'Title by Artist' of one song listed on his screen, or ''."""
    from tools.screen import read_screen
    place = "last" if which < 0 else {1: "first", 2: "second", 3: "third"}.get(which, f"{which}th")
    said = str(read_screen(
        f"This is a music page. Read the list of songs from top to bottom, left to right. Reply with ONLY "
        f"the {place} song as: SONG: title | artist. If no songs are listed, reply SONG: none"))
    m = re.search(r"SONG:\s*([^|\n]+?)\s*(?:\|\s*([^\n]+))?(?:\n|$)", said)
    if not m or m.group(1).strip(" .*\"'").lower() in ("none", "title", ""):
        return ""
    return " ".join(p.strip(" .*\"'") for p in m.groups() if p)


def reply(kind: str, what) -> str:
    if kind == "screen":
        name = song_on_screen(what)
        if not name:
            return "I can't make out a list of songs on your screen, sir. Tell me the name and I'll play it."
        what = name
    r = play(what)
    if r.startswith("PLAYING"):
        return f"Playing {r.split(': ', 1)[1]} on YouTube Music, sir."
    if "could not be searched" in r:
        return "YouTube Music isn't answering just now, sir. Try me again in a minute."
    return f"I couldn't find {what} on YouTube Music, sir."
