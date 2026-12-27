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
