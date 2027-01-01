# tools/youtube.py — real YouTube videos for any topic, and open one.
#
# This searches YouTube itself (yt-dlp, no key), reads each video's real upload date when "most
# recent" is wanted, and opens the actual video.
import concurrent.futures
import re
from datetime import datetime

_OPTS = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True}


def _search(query: str, n: int) -> list:
    import yt_dlp
    with yt_dlp.YoutubeDL(_OPTS) as ydl:
        info = ydl.extract_info(f"ytsearch{n}:{query}", download=False)
    return [e for e in (info.get("entries") or []) if e.get("id") and e.get("title")]


def _upload_date(video_id: str) -> str:
    import yt_dlp
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
            i = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}",
                                 download=False, process=False)
        return i.get("upload_date") or ""
    except Exception:
        return ""


_INDIC_SCRIPT = re.compile(r"[ऀ-ൿ]")       # Devanagari through Malayalam
_OTHER_LANGUAGE = re.compile(r"\b(hindi|tamil|telugu|kannada|malayalam|marathi|bengali)\b", re.I)


def _english(title) -> bool:
    t = title or ""
    return bool(t) and not _INDIC_SCRIPT.search(t) and not _OTHER_LANGUAGE.search(t)


def _mins(seconds) -> str:
    try:
        s = int(seconds)
    except (TypeError, ValueError):
        return ""
    return f"{s // 60} min" if s >= 60 else f"{s} s"


def videos(query: str, newest: bool = False, open_first: bool = False, count: int = 3) -> str:
    """Real videos for [query]; newest first if asked; optionally open the top one."""
    query = (query or "").strip()
    if not query:
        return "No topic was given for the YouTube search."
    count = max(1, min(int(count or 3), 6))
    try:
        found = [e for e in _search(query, 12) if _english(e.get("title"))]
    except Exception as e:
        return f"YouTube search failed ({type(e).__name__}); say so, and name no videos."
    if not found:
        return f"YouTube returned no English videos for '{query}'. Name no videos."
    if newest:
        pool = found[:8]
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            dates = list(ex.map(lambda e: _upload_date(e["id"]), pool))
        for e, d in zip(pool, dates):
            e["upload_date"] = d
        found = sorted((e for e in pool if e.get("upload_date")),
                       key=lambda e: e["upload_date"], reverse=True) or pool
    picked = found[:count]

    lines = []
    for e in picked:
        bits = [e.get("channel") or e.get("uploader") or ""]
        if e.get("upload_date"):
            bits.append("uploaded " + datetime.strptime(e["upload_date"], "%Y%m%d")
                        .strftime("%d %b %Y"))
        if _mins(e.get("duration")):
            bits.append(_mins(e.get("duration")))
        lines.append(f"- \"{e['title']}\" ({', '.join(b for b in bits if b)}) "
                     f"https://www.youtube.com/watch?v={e['id']}")

    head = (f"YouTube results for '{query}'" + (", newest first" if newest else "")
            + ". These are the real titles; name only these, exactly as written:")
    if open_first:
        from tools.files import open_url
        open_url(f"https://www.youtube.com/watch?v={picked[0]['id']}")
        head = (f"OPENED in Chrome: \"{picked[0]['title']}\". " + head)
    return head + "\n" + "\n".join(lines)


# "Play the most trending video on YouTube" read out news headlines. YouTube closed its own Trending page, so the
# video is the most watched upload of the past week, and the song is the top of YouTube's own weekly chart.
_TREND = re.compile(r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:please )?(?:(?:can|could|will) you )?(?:please )?(?P<do>play|open|put on|watch|start|show(?: me)?|find(?: me)?|what(?:'s|s| is| are))\b(?: me)? "
                    r"(?:some |any )?(?:the |a )?(?:(?:most|top|number one|no\.? ?1|currently|latest|current|first) )*(?:trending|popular|viral|watched|hottest|hit)(?: (?:right )?now| today)? "
                    r"(?P<what>youtube videos?|videos?|music videos?|songs?|music|tracks?)\b(?P<rest>.*)$", re.I)
_ON_YT = re.compile(r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:what(?:'s|s| is)) (?:trending|popular|viral)(?: (?:right )?now| today)? (?:on|in) youtube(?P<m> music)?(?: (?:right )?now| today)?\W*$", re.I)
_CHART = "https://www.youtube.com/playlist?list=PL4fGSI1pDJn4pTWyM3t61lOyZ6_4jcNOw"                     # Top 100 Songs India
_WEEK = "https://www.youtube.com/results?search_query=trending+video+india&sp=CAMSBAgDEAE%3D"           # by views, this week


def wanted(text: str):
    """('video' | 'music', play it?) for what is trending, or None."""
    text = (text or "").strip()
    if len(text) > 120 or re.search(r"\b(?:news|headlines?|spotify|instagram|twitter)\b", text, re.I):
        return None
    m = _ON_YT.match(text)
    if m:
        return ("music" if m["m"] else "video", False)
    m = _TREND.match(text)
    if not m or not re.fullmatch(r"(?:\W*\b(?:on|in|from|of|for|by|and|play it|the|my|youtube|yt|music|laptop|india|right|now|today|this|week|please|sir|jarvis|me)\b)*\W*", m["rest"], re.I):
        return None
    music = bool(re.search(r"song|music|track", m["what"] + " " + m["rest"], re.I))
    return ("music" if music else "video", not re.match(r"show|find|what", m["do"], re.I))


def _list(url: str, n: int) -> list:
    import yt_dlp
    with yt_dlp.YoutubeDL({**_OPTS, "playlistend": n, "socket_timeout": 8}) as ydl:
        info = ydl.extract_info(url, download=False)
    return [e for e in (info.get("entries") or []) if e and e.get("id") and e.get("title")]


def _short(title: str) -> str:
    t = re.sub(r"#\w+|[\u2600-\u27bf\ufe0f\U0001f000-\U0001faff]", "", title).strip(" |｜-")
    return re.split(r"\s+[|｜]\s*|\s*\((?:official|lyrical?|full)\b", t, flags=re.I)[0].strip(" -|.")[:80] or title[:80]


def _count(n) -> str:
    return "" if not n else f"{n / 1e7:.1f} crore views" if n >= 1e7 else f"{n / 1e5:.0f} lakh views" if n >= 1e5 else f"{n:,} views"


def reply(want) -> str:
    kind, play = want
    try:
        rows = _list(_CHART if kind == "music" else _WEEK, 10)
    except Exception as e:
        print(f"[Jarvis] trending: {type(e).__name__}")
        rows = []
    if kind == "video":
        rows = [r for r in rows if _english(r["title"])] or rows
    if not rows:
        return "YouTube isn't telling me what is trending just now, sir. Try me again in a minute."
    site = "https://music.youtube.com/watch?v=" if kind == "music" else "https://www.youtube.com/watch?v="
    from tools import web_search as ws
    ws.offer([(_short(r["title"]), site + r["id"], r["title"]) for r in rows[:5]])
    top = rows[0]
    if play:
        from tools import player
        from tools.files import open_url
        player.control("pause")                           # or the last one carries on under it
        open_url(site + top["id"])
        if kind == "music":
            return f"Playing {_short(top['title'])}, sir, number one on YouTube's chart for India this week."
        seen = _count(top.get("view_count"))
        return f"Playing {_short(top['title'])}, sir. YouTube has no trending page any more, so this is the most watched new video I can find this week{', with ' + seen if seen else ''}."
    return (("YouTube's top songs in India this week, sir:\n" if kind == "music" else "The most watched new videos I can find this week, sir:\n")
            + "\n".join(f"{i}. {_short(r['title'])}" for i, r in enumerate(rows[:5], 1)) + "\nSay \"open the first one\" to play one.")


def open_maps(query: str) -> str:
    """Google Maps search for [query] in Chrome ("vegetarian restaurants near me")."""
    import urllib.parse
    from tools.files import open_url
    query = (query or "").strip()
    if not query:
        return "No place or search was given for Maps."
    open_url("https://www.google.com/maps/search/" + urllib.parse.quote_plus(query))
    return (f"OPENED Google Maps in Chrome, searching '{query}' around his location. You "
            f"cannot see the map's results yourself: tell sir it is open to browse, and use "
            f"web_search if he wants names or prices from you.")
