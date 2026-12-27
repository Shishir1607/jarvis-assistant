#
# The strip may be in another place than he is, so "is it in range" is the first thing to know: in range
# means it answers on the network this laptop is on. It is found by asking the network for
# "_wled._tcp" (mDNS, one packet; no address by address scan, which other people's networks may
# mind), and the answer must say it is WLED before anything is sent to it.
#
# When it comes into range it takes DEFAULT, once: a colour sir picks afterwards stays.
# The phone does the same by itself (phone/lib/wled.dart). Keep wanted() in step with it.
import ipaddress
import json
import os
import re
import socket
import struct
import threading
import time
import urllib.request
from http.client import HTTPException

FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "wled.json")
AWAY = 600                  # gone this long and back again counts as coming into range
TRIES = 3                   # safe to repeat: every message says what to be, never "a bit more"
IDLE = 10                   # minutes without a change before the lights go off by themselves
AMBER = [255, 110, 10]
# The look the strip starts with, and "default". Change it to your own (and phone/lib/wled.dart to match).
DEFAULT = {"fx": "Colorwaves", "col": [[255, 160, 70], [0, 0, 0], [0, 0, 0]], "sx": 128, "ix": 128, "pal": 0}
# As in his app: gold on near black with bands of blue. Palette 5 keeps the colours apart; blended,
# amber into blue goes grey. It draws well under half the current of Flow, which matters: see
# CLAUDE.md on power.
JARVIS = {"fx": "Plasma", "col": [[255, 70, 0], [255, 170, 45], [0, 20, 110]], "sx": 150, "ix": 128, "pal": 5}
COLOURS = {
    "red": [255, 0, 0], "green": [0, 255, 0], "blue": [0, 0, 255], "white": [255, 255, 255],
    "warm white": [255, 160, 70], "cool white": [200, 220, 255], "yellow": [255, 190, 0],
    "orange": [255, 80, 0], "amber": AMBER, "gold": [255, 140, 20], "purple": [140, 0, 255],
    "violet": [110, 0, 255], "pink": [255, 40, 110], "magenta": [255, 0, 200], "cyan": [0, 255, 255],
    "teal": [0, 180, 130], "turquoise": [0, 220, 170], "lime": [130, 255, 0], "indigo": [50, 0, 200],
}

_lock = threading.RLock()
_wake = threading.Event()
_open = False                # is his app on screen anywhere?
_now = {"ip": "", "name": "", "on": False, "seen": 0.0, "ver": "", "state": None}      # ip is "" when it is not in range


def _load() -> dict:
    try:
        with open(FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(**new) -> None:
    d = {**_load(), **new}
    with open(FILE, "w", encoding="utf-8") as f:
        json.dump(d, f)


def _http(ip: str, path: str, body: dict | None = None):
    req = urllib.request.Request(f"http://{ip}{path}", data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json"})
    for left in range(TRIES - 1, -1, -1):
        try:
            with urllib.request.urlopen(req, timeout=2) as r:
                return json.loads(r.read(200_000))
        except (OSError, HTTPException, ValueError):        # its Wi-Fi is weak: 1 in 4 went missing
            if not left:
                raise
            time.sleep(0.3)


# ── finding it ────────────────────────────────────────────────────────────────
def query() -> bytes:
    name = b"".join(bytes([len(p)]) + p for p in (b"_wled", b"_tcp", b"local")) + b"\0"
    return struct.pack(">6H", 0, 0, 1, 0, 0, 0) + name + struct.pack(">2H", 12, 0x8001)


def _ask_network(wait: float = 1.5) -> list[str]:
    """Addresses that say they are WLED, on every network this laptop is on."""
    socks, found = [], []
    try:
        mine = {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        mine = set()
    for ip in mine:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
            s.bind((ip, 0))
            s.setblocking(False)
            s.sendto(query(), ("224.0.0.251", 5353))
            socks.append(s)
        except OSError:
            continue
    end = time.monotonic() + wait
    while time.monotonic() < end and socks:
        for s in socks:
            try:
                data, (ip, _) = s.recvfrom(4096)
                if b"_wled" in data and ip not in found:
                    found.append(ip)
            except OSError:
                pass
        time.sleep(0.05)
    for s in socks:
        s.close()
    return found


def _info(ip: str) -> dict | None:
    """What the strip says about itself; None if it is not a WLED or not on a home network."""
    try:
        if not ipaddress.ip_address(ip).is_private:
            return None
        j = _http(ip, "/json/info")
        return j if j.get("brand") == "WLED" else None
    except Exception:
        return None


def look(now: float | None = None) -> bool:
    """Is it in range? Tries where it was, then asks the network. Greets it if it is newly here."""
    now = now or time.time()
    with _lock:
        d = _load()
        for find in (lambda: [d["ip"]] if d.get("ip") else [], _ask_network):
            for ip in find():
                info = _info(ip)
                if not info or (d.get("mac") and info.get("mac") != d["mac"] and find is not _ask_network):
                    continue
                try:
                    state = _http(ip, "/json/state")
                except Exception:
                    continue
                boot = now - float(info.get("uptime") or 0)
                new = (now - d.get("seen", 0) > AWAY or abs(boot - d.get("boot", 0)) > 120
                       or info.get("mac") != d.get("mac"))
                _now.update(ip=ip, name=info.get("name") or "WLED", on=bool(state.get("on")), seen=now,
                            ver=f"{info.get('mac')} {info.get('ver')}", state=state)
                _save(ip=ip, mac=info.get("mac"), seen=now, boot=boot)
                # a strip he has switched off stays off, and a colour he picked stays
                # and while LedFx, HyperHDR or anything else is driving it ("live"), hands off
                if state.get("on") and not info.get("live") and new:
                    try:
                        wear(DEFAULT, state)
                    except Exception:
                        pass
                return True
        _now["ip"] = ""
        return False


def watch() -> None:
    """Look for it now and then, for as long as the server runs. Never raises."""
    if os.getenv("JARVIS_WLED", "1") == "0":
        return

    def run():
        while True:
            try:
                look()
            except Exception as e:
                print(f"[WLED] {type(e).__name__}: {e}"[:160], flush=True)
            if _wake.wait(20):
                _wake.clear()

    threading.Thread(target=run, daemon=True, name="jarvis-wled").start()


def app_open(is_open: bool) -> None:
    """His app came on screen somewhere, or left the last one: look for the strip at once."""
    global _open
    if is_open != _open:
        _open = is_open
        _wake.set()


def status() -> dict:
    return {"in_range": bool(_now["ip"]), "on": bool(_now["ip"]) and _now["on"], "name": _now["name"]}


# ── changing it ───────────────────────────────────────────────────────────────
def _set(body: dict) -> dict:
    """Send it, then read the strip again: what it says now is what is reported.

    Every change starts the strip's own timer again, so it goes dark after IDLE minutes left
    alone even with the laptop and the phone off. "Keep the lights on" stops it."""
    if "nl" not in body and body.get("on"):
        _http(_now["ip"], "/json/state", {"nl": {"on": False}})
        time.sleep(0.3)             # the strip looks every 0.1 s; sooner, and the old timer runs on
        body = {**body, "nl": {"on": True, "dur": IDLE, "mode": 0, "tbri": 0}}
    _http(_now["ip"], "/json/state", body)
    state = _http(_now["ip"], "/json/state")
    _now["on"] = bool(state.get("on"))
    return state


def _effect(name: str) -> tuple[int, str] | None:
    # A long answer that weak Wi-Fi kept losing, and always the same one: asked once for each WLED version
    kept = _load()
    names = kept.get("effects") if kept.get("effects_of") == _now["ver"] else None
    if not names:
        names = _http(_now["ip"], "/json/effects")
        _save(effects=names, effects_of=_now["ver"])
    want = name.lower().strip()
    hit = [(i, n) for i, n in enumerate(names) if n.lower() == want] or \
          [(i, n) for i, n in enumerate(names) if n.lower().startswith(want)] or \
          [(i, n) for i, n in enumerate(names) if want in n.lower()]
    return hit[0] if hit and want else None


def _usual(state: dict) -> bool:
    """Is it wearing the default look already?"""
    seg = (state.get("seg") or [{}])[0]
    names = _load().get("effects") or []
    return seg.get("pal") == DEFAULT["pal"] and DEFAULT["fx"] in names and seg.get("fx") == names.index(DEFAULT["fx"])


def wear(what: dict, before: dict | None = None) -> dict:
    before = before or _http(_now["ip"], "/json/state")
    if not _usual(before):                             # what sir had, for "put the lights back"
        _save(before={"bri": before.get("bri", 128), "seg": [
            {k: s[k] for k in ("id", "col", "fx", "sx", "ix", "pal") if k in s} for s in before.get("seg") or []]})
    fx = _effect(what["fx"]) or (0, "")
    return _set({"on": True, "transition": 10, "seg": {**what, "fx": fx[0]}})


def control(action: str, value: str = "") -> str:
    """Do it, look again, and say only what was seen."""
    value = str(value or "").strip()
    if action == "effect":
        if not value:                                         # "change the effect": the AI made up a name
            return f"NOT DONE: he named no effect. Ask him: {WHICH}"
        if value.lower() in USUAL:
            action = "default"
    with _lock:
        if not look():
            if action in ("status", "following"):
                from tools import lightapps
                on = lightapps.running()                      # a lost answer, mid-film, is not "out of range"
                if on:
                    return f"DONE: the lights are set to follow the {on}, but the strip isn't answering me just now; its Wi-Fi is weak."
            seen = _load().get("seen")
            last = time.strftime(" It last answered on %d %B at %I:%M %p.", time.localtime(seen)) if seen else ""
            return f"NOT IN RANGE: the WLED strip is not answering on this network.{last}"
        try:
            from tools import lightapps
            if action in ("music", "video"):
                was = _http(_now["ip"], "/json/info").get("live")
                state = _set({"on": True, "nl": {"on": False}})      # no going dark in the middle of a film
                if not was:                                  # HyperHDR dims it; put back afterwards
                    _save(bright=state.get("bri", 128))
                wrong = lightapps.start(action, _now["ip"], value if action == "music" else "")
                end = time.monotonic() + 25
                while not wrong:
                    try:
                        if _http(_now["ip"], "/json/info").get("live"):
                            break
                    except (OSError, HTTPException, ValueError):
                        pass                                 # a lost answer says nothing about the colours
                    if time.monotonic() > end:
                        wrong = "no colours reached the strip"
                    elif action == "video":
                        lightapps.again()
                    time.sleep(0.5)
                if wrong:
                    lightapps.stop()
                    _set({"on": True})
                    return f"NOT DONE: the lights are not following the {action}: {wrong}."
                return "DONE: the lights are following " + ("the music." if action == "music" else "the middle of your screen.")
            if action == "following":
                on = lightapps.running()
                if on and _http(_now["ip"], "/json/info").get("live"):
                    return "DONE: the lights are following " + ("the music." if on == "music" else "the middle of your screen.")
                return f"DONE: the lights are not following anything{', though the program for it is open' if on else ''}."
            if action == "unfollow" or action not in ("status", "brightness"):
                was = lightapps.stop()
                if action == "unfollow":
                    # and its 10 minutes start now
                    _set({"on": True, **({"bri": _load().get("bright", 128)} if was else {})})
                    return "DONE: the lights have stopped following." if was else "NOT DONE: they were not following anything."
                if was:
                    _now["state"] = None                     # what it showed a moment ago is no longer true
                    _http(_now["ip"], "/json/state", {"bri": _load().get("bright", 128)})
                    time.sleep(2.7)                          # the strip lets go shortly after the last colours
            if action == "status":
                s = _http(_now["ip"], "/json/state")
                on = lightapps.running()
                return (f"IN RANGE: it is {'on' if s.get('on') else 'off'}, brightness {round(s.get('bri', 0) / 2.55)}%"
                        f"{', following the ' + on if on else ''}.")
            if action in ("on", "off"):
                return f"DONE: the lights are {'on' if _set({'on': action == 'on'}).get('on') else 'off'}."
            if action == "stay":
                nl = _set({"on": True, "nl": {"on": False}}).get("nl") or {}
                return "NOT DONE: the timer is still running." if nl.get("on") else "DONE: the lights will stay on until you turn them off."
            if action == "jarvis":
                wear(JARVIS, _now["state"])
                return "DONE: the lights are in Jarvis's colours."
            if action == "default":
                wear(DEFAULT, _now["state"])
                return "DONE: the lights are back on their default look."
            if action == "restore":
                old = _load().get("before")
                if not old:
                    return "NOT DONE: there is no earlier look saved."
                _set({"on": True, **old})
                return "DONE: the lights are back as they were."
            if action == "brightness":
                bri = _http(_now["ip"], "/json/state").get("bri", 128)
                step = {"up": bri + 51, "down": bri - 51}.get(value.lower())
                want = step if step is not None else float(re.sub(r"[^\d.]", "", value)) * 2.55
                got = _set({"on": True, "bri": int(max(3, min(255, round(want))))})
                return f"DONE: brightness is {round(got.get('bri', 0) / 2.55)}%."
            if action == "colour":
                hexed = re.fullmatch(r"#?([0-9a-fA-F]{6})", value)
                rgb = list(bytes.fromhex(hexed[1])) if hexed else COLOURS.get(value.lower())
                if not rgb:
                    return f"NOT DONE: no colour called {value}. A name like teal, or a hex code, works."
                got = _set({"on": True, "seg": {"col": [rgb], "fx": 0, "pal": 0}})
                ok = (got.get("seg") or [{}])[0].get("col", [[]])[0][:3] == rgb
                return f"DONE: the lights are {value.lower()}." if ok else "NOT DONE: the strip kept its colour."
            if action == "effect":
                fx = _effect(value)
                if not fx:
                    return f"NOT DONE: the strip has no effect called {value}."
                # In its own colours: on Jarvis's palette "Rainbow" came out gold and blue
                _set({"on": True, "seg": {"fx": fx[0], "pal": 0}})
                return f"DONE: the lights are running {fx[1]}."
        except (ValueError, OSError, HTTPException, KeyError, IndexError, TypeError) as e:
            return f"NOT DONE: the strip did not take that ({type(e).__name__})."
    return "NOT DONE: say status, on, off, stay, default, jarvis, restore, brightness, colour, effect, music, video or unfollow."


WHICH = "Which effect would you like for the lights, sir? Rainbow, Plasma and Color Clouds are good ones."
USUAL = ("default", "usual", "normal", "original", "standard")
_LEAD = (r"^(?:(?:hey|ok|okay|now|and|so)[ ,]+)*(?:jarvis[ ,]+)?(?:(?:can|could|will|would) you )?"
         r"(?:please )?(?:just )?")
_L = (r"(?:the |my |our )?(?:room |strip |led )*(?:w[ -]?l[ -]?e[ -]?d|led strips?|leds?|light strips?|strip|lights?)"
      r"(?: strips?| lights?)?")
_END = r"(?: (?:now|please|jarvis|for me|in my room))*[ .!?]*$"
_SET = r"(?:set|change|turn|make|switch|put) "
_NAMES = "|".join(sorted(COLOURS, key=len, reverse=True))
_HEARD = r"(?:the |my |this )?(?:music|songs?|sound|audio|beat|track)"
_SEEN = r"(?:the |my |this )?(?:(?:top|middle|cent(?:re|er))(?: part)? of (?:the |my )?)?(?:videos?|screen|movie|film|picture)"
_STOP = r"(?:stop (?:" + _L + r" (?:from )?)?following " + r"(?:" + _HEARD + "|" + _SEEN + r")(?:,| and| then|\.)* )"
_BARE = _STOP + r"?(?:(?:start|begin|keep|resume) )?follow(?:ing)? "
_FOLLOW = (r"(?:" + _BARE + r"|(?:make |let |have |get |set |change |turn |switch |put )?" + _L + r" (?:to )?(?:start )?(?:follow(?:ing)?|sync (?:to|with)|match|react to|dance to|go with|move with) "
           r"|(?:sync|match) " + _L + r" (?:to|with) )")
_SAID = [
    ("music", re.compile(_LEAD + _FOLLOW + _HEARD + _END, re.I)),
    ("video", re.compile(_LEAD + _FOLLOW + _SEEN + _END, re.I)),
    ("off", re.compile(_LEAD + _STOP + r"(?:turn|switch) (?:(?:it|them|" + _L + r") )?off(?: (?:it|them|" + _L + r"))?" + _END, re.I)),
    ("following", re.compile(_LEAD + r"(?:are|is) (?:you|it|they|" + _L + r") (?:still |now |currently )?(?:following|synced (?:to|with)) (?:" + _HEARD + "|" + _SEEN + ")" + _END, re.I)),
    ("unfollow", re.compile(_LEAD + r"(?:stop (?:" + _L + r" (?:from )?)?(?:following|syncing|matching)(?: " + _L + r")?(?: (?:to |with )?(?:the |my )?(?:music|song|video|screen|movie))?"
                            r"|(?:un-?sync|stop syncing) " + _L + r")" + _END, re.I)),
    ("status", re.compile(_LEAD + r"(?:(?:is|are) " + _L + r" (?:in range|within range|connected|online|on|off|nearby|available|working|reachable|there)"
                          r"|(?:can you (?:see|find|reach)|find|check) " + _L + r"|" + _L + r" status)" + _END, re.I)),
    ("stay", re.compile(_LEAD + r"(?:(?:keep|leave) " + _L + r" on|do ?n[o']?t turn off " + _L + r"|do ?n[o']?t turn " + _L + r" off)" + _END, re.I)),
    ("off", re.compile(_LEAD + r"(?:(?:turn|switch|put) (?:off " + _L + r"|" + _L + r" off)|" + _L + r" off)" + _END, re.I)),
    ("on", re.compile(_LEAD + r"(?:(?:turn|switch|put) (?:on " + _L + r"|" + _L + r" on)|" + _L + r" on)" + _END, re.I)),
    ("jarvis", re.compile(_LEAD + r"(?:" + _SET + _L + r" (?:back )?(?:to|in|into) (?:your|jarvis|jarvis's|the jarvis) (?:own )?(?:colou?rs?|theme|look)"
                          r"|jarvis (?:colou?rs|theme|lights))" + _END, re.I)),
    ("default", re.compile(_LEAD + _SET + _L + r" (?:back )?(?:to |on )?(?:the |its |their |your )?(?:default|usual)(?: (?:colou?rs?|look|theme|effect|mode))?" + _END, re.I)),
    ("default", re.compile(_LEAD + r"(?:(?:set|put|play|start|use|show|go back to|switch to|change to) )?(?:the |your )?(?:default|usual|normal) (?:colou?rs? |look |theme |effect |mode )?(?:back )?(?:on )?(?:(?:on|for|of|to) )?" + _L + _END, re.I)),
    ("default", re.compile(_LEAD + r"(?:start |play )?" + _L + r" (?:back )?(?:to |on )?(?:the )?(?:default|usual|normal)(?: (?:colou?rs?|look|theme|effect|mode))?" + _END, re.I)),
    ("effect", re.compile(_LEAD + r"(?:change|switch|set) (?:the )?(?:effect|mode|animation|pattern) (?:of|on|for) " + _L + _END, re.I)),
    ("effect", re.compile(_LEAD + r"(?:change|switch) " + _L + r"(?:'s)? (?:effect|mode|animation|pattern)" + _END, re.I)),
    ("restore", re.compile(_LEAD + r"(?:put|set|change|turn) " + _L + r" back(?: (?:to )?(?:normal|(?:how|as|the way) (?:it|they) (?:was|were)))?" + _END, re.I)),
    ("brightness", re.compile(_LEAD + r"(?:" + _SET + r")?" + _L + r"(?:'s)? (?:brightness )?(?:to |at )?(\d{1,3}) ?(?:%|percent)(?: brightness)?" + _END, re.I)),
    ("brightness", re.compile(_LEAD + r"(?:" + _SET + r")?(?:the )?brightness of " + _L + r" (?:to |at )?(\d{1,3})(?: ?(?:%|percent))?" + _END, re.I)),
    ("down", re.compile(_LEAD + r"(?:dim " + _L + r"|" + _SET + _L + r" (?:dimmer|less bright|darker))" + _END, re.I)),
    ("up", re.compile(_LEAD + r"(?:brighten " + _L + r"|" + _SET + _L + r" brighter)" + _END, re.I)),
    ("colour", re.compile(_LEAD + r"(?:" + _SET + _L + r" (?:colou?r )?(?:to )?(" + _NAMES + r")|(" + _NAMES + r") lights)" + _END, re.I)),
    ("effect", re.compile(_LEAD + r"(?:" + _SET + r"|play |start )?" + _L + r" (?:to |on |in )?(?:the |a )?([a-z][a-z 0-9]{2,20}) (?:effect|mode)" + _END, re.I)),
]


_ABOUT = re.compile(r"\b(?:(?:the|my) lights|wled|led strip|light strip|(?:the|my) strip|brightness is|colou?r (?:named|called))\b", re.I)
_IT = re.compile(r"\b(?:it|them|that|the colou?r)\b(?! (?:is|was)\b)", re.I)
# A reply that says the lights changed.
_CLAIM = re.compile(r"\b(?:lights?|strip|leds?|colou?rs?|brightness|them|they|hex)\b", re.I), \
         re.compile(r"\b(?:I(?:'ve|\u2019ve| have)(?: now| just)? (?:set|changed|switched|turned|put|made|adjusted|dimmed|brightened|restored|reset)"
                    r"|(?:lights?|strip|leds?|they|colou?rs?|brightness)(?: (?:is|are|has been|have been|have|has)|'re|\u2019re) "
                    r"(?:following|stopped|started|now |all |back |set |on |off|at |in |changed|glowing|a |the )|^done)", re.I)


def near(history: list) -> tuple[bool, bool]:
    """(were the lights in the last exchange, in the one before it): his words or the reply."""
    said = [str(m.get("content") or "")[:300] for m in (history or []) if m.get("role") in ("user", "assistant")]
    return any(_ABOUT.search(t) for t in said[-2:]), any(_ABOUT.search(t) for t in said[-4:-2])


def claims(reply: str) -> bool:
    return all(rx.search(reply or "") for rx in _CLAIM)


def wanted(text: str, history: list | None = None):
    """One exchange further back, "it" still means them for a colour, but not for on and off: that may be
    the song."""
    text = (text or "").strip()
    if len(text) > 90:
        return None
    plain = _match(text)
    if plain:                     # "Stop following the screen", said right after the lights, was missed
        return plain
    last, earlier = near(history or [])
    if (last or earlier) and not re.search(_L, text, re.I):
        text, meant = _IT.subn("the lights", text, count=1)
        if not meant:                                         # "play the default effect"
            text = text.rstrip(" .!?") + " on the lights"
        got = _match(text)
        return got if last or (got and got[0] not in ("on", "off", "stay")) else None
    return None


def _match(text: str):
    for action, rx in _SAID:
        m = rx.match(text)
        if m:
            value = next((g for g in m.groups() if g), "")
            return ("brightness", action) if action in ("up", "down") else (action, value.lower())
    return None


def reply(action: str, value: str = "") -> str:
    return spoken(control(action, value))


def spoken(result: str) -> str:
    """What control() found, as he should hear it."""
    kind, _, what = result.partition(": ")
    if kind == "NOT IN RANGE":
        return f"The WLED isn't in range, sir.{what.partition('.')[2]}"
    if kind == "IN RANGE":
        return f"The WLED is in range, sir; {what}"
    if kind == "DONE":
        return what[0].upper() + what[1:-1] + ", sir."
    return WHICH if WHICH in what else f"I couldn't do that, sir: {what}"
