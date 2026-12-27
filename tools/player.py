# tools/player.py: pause, resume and skip whatever is playing on the laptop, songs and videos.
#
# Windows keeps a list of what is playing (the same one behind the volume pop-up), so this asks
# Windows, then looks again and reports what really happened.
#
# It runs one fixed PowerShell script. Only a word from ACTIONS and a whole number go into it.
import json
import re
import subprocess

ACTIONS = ("pause", "resume", "next", "previous", "status", "seek")

_SCRIPT = r"""
$act = '@ACT@'; $sec = @SEC@
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$as = ([System.WindowsRuntimeSystemExtensions].GetMethods() | ? { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-Op($o, $t) { $k = $as.MakeGenericMethod($t).Invoke($null, @($o)); [void]$k.Wait(4000); $k.Result }
$M = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime]
$P = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties,Windows.Media.Control,ContentType=WindowsRuntime]
$mgr = Wait-Op ($M::RequestAsync()) $M
function Read-All { @($mgr.GetSessions() | ? { $_.SourceAppUserModelId -notmatch 'jarvis|webview' } | % {
  $i = Wait-Op ($_.TryGetMediaPropertiesAsync()) $P
  $t = $_.GetTimelineProperties()
  @{ s = $_; pos = $t.Position.TotalSeconds; end = $t.EndTime.TotalSeconds; at = $t.LastUpdatedTime; app = $_.SourceAppUserModelId; state = "$($_.GetPlaybackInfo().PlaybackStatus)"; title = "$($i.Title)"; artist = "$($i.Artist)" } }) }
function Out-Row($r) { @{ app = $r.app; state = $r.state; title = $r.title; artist = $r.artist; pos = [int]$r.pos } }
$before = @(Read-All)
$on = @($before | ? { $_.state -eq 'Playing' })
$one = if ($on.Count) { $on[0] } else { @($before | ? { $_.state -eq 'Paused' })[0] }
$sent = $false
# Chrome shows Windows one tab at a time: pausing it can bring up another that is also playing
if ($act -eq 'pause') { foreach ($n in 1..4) {
  $go = @(Read-All | ? { $_.state -eq 'Playing' }); if (-not $go.Count) { break }
  foreach ($r in $go) { $sent = $true; [void](Wait-Op ($r.s.TryPauseAsync()) ([bool])) }
  Start-Sleep -Milliseconds 350 } }
elseif ($one -and $act -eq 'seek') {
  # the position is as of the last report; while it plays, add the time since
  $from = $one.pos; if ($on.Count) { $from += ([DateTimeOffset]::Now - $one.at).TotalSeconds }
  $to = [Math]::Max(0, $from + $sec); if ($one.end -gt 0) { $to = [Math]::Min($to, [Math]::Max(0, $one.end - 1)) }
  $sent = $true; $moved = Wait-Op ($one.s.TryChangePlaybackPositionAsync([long]($to * 10000000))) ([bool]) }
elseif ($one -and $act -eq 'resume' -and -not $on.Count) { $sent = $true; [void](Wait-Op ($one.s.TryPlayAsync()) ([bool])) }
elseif ($one -and $act -eq 'next') { $sent = $true; [void](Wait-Op ($one.s.TrySkipNextAsync()) ([bool])) }
elseif ($one -and $act -eq 'previous') { $sent = $true; [void](Wait-Op ($one.s.TrySkipPreviousAsync()) ([bool])) }
$after = $before
if ($sent) { foreach ($n in 1..12) {
  Start-Sleep -Milliseconds 250; $after = @(Read-All); $now = @($after | ? { $_.state -eq 'Playing' })
  if ($act -eq 'seek') { $same = @($after | ? { $_.title -eq $one.title })[0]; if ($same -and [Math]::Abs($same.pos - $to) -lt 5) { $landed = $true; break } }
  if ($act -eq 'pause' -and -not $now.Count) { break }
  if ($act -eq 'resume' -and $now.Count) { break }
  if ($act -in 'next','previous' -and $now.Count -and $now[0].title -and $now[0].title -ne $one.title) { break } } }
@{ landed = [bool]$landed; before = @($before | % { Out-Row $_ }); after = @($after | % { Out-Row $_ }) } | ConvertTo-Json -Depth 4 -Compress
"""


def _ask(action: str, seconds: int = 0):
    """(before, after): what was playing, and what is now. None if Windows did not answer."""
    if action not in ACTIONS:
        raise ValueError(action)
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                            _SCRIPT.replace("@ACT@", action).replace("@SEC@", str(int(seconds)))], capture_output=True, encoding="utf-8",
                           errors="replace", timeout=15, creationflags=0x08000000)
        d = json.loads(r.stdout)
        if action == "seek":
            return d.get("before") or [], (d.get("after") or []) if d.get("landed") else []
        return d.get("before") or [], d.get("after") or []
    except Exception:
        return None


def _name(row: dict) -> str:
    title, artist = (row.get("title") or "").strip(), (row.get("artist") or "").strip()
    # said aloud: no emoji, no hashtags, and a video's long title only up to its first break
    title = re.sub(r"\s+", " ", re.sub(r"#\w+|[\u2600-\u27bf\ufe0f\U0001f000-\U0001faff]", "", title)).strip(" .|-") or title
    if len(title) > 45:
        title = re.split(r"\s+[|–—-]\s+|(?<=[?!:])\s+", title)[0].rstrip(":")
    if len(title) > 70:
        title = title[:70].rsplit(" ", 1)[0]
    if artist.count(",") > 1 or len(artist) > 40:         # seven names were read out every time
        artist = re.split(r",| & |: ", artist)[0].strip()
    return f"{title} by {artist}" if title and artist else title or "it"


def _long(seconds: int) -> str:
    n, unit = (abs(seconds) // 60, "minute") if abs(seconds) >= 60 and seconds % 60 == 0 else (abs(seconds), "second")
    return f"{n} {unit}{'' if n == 1 else 's'}"


def control(action: str, seconds: int = 0) -> str:
    """Do it, look again, and say only what was seen."""
    action = {"play": "resume", "stop": "pause", "skip": "next"}.get(action, action)
    if action not in ACTIONS:
        return "NOT DONE: say pause, resume, next, previous, seek or status."
    try:
        seconds = max(-36000, min(36000, int(seconds or 0)))
    except (TypeError, ValueError):
        seconds = 0
    if action == "seek" and not seconds:
        return "NOT DONE: say how many seconds, ahead or back."
    got = _ask(action, seconds) if action == "seek" else _ask(action)
    if got is None:
        return "NOT DONE: Windows did not say what is playing, so nothing was changed."
    before, after = got
    on = [r for r in before if r["state"] == "Playing"]
    now = [r for r in after if r["state"] == "Playing"]
    held = [r for r in before if r["state"] == "Paused"]
    if action == "status":
        return f"PLAYING NOW: {_name(on[0])}" if on else f"PAUSED: {_name(held[0])}" if held else "NOTHING is playing."
    if action == "pause":
        if not on:
            return f"ALREADY PAUSED: {_name(held[0])}" if held else "NOTHING is playing."
        return f"PAUSED: {_name(on[0])}" if not now else f"NOT PAUSED: {_name(now[0])} is still playing."
    if not on and not held:
        return "NOTHING is playing or paused."
    if action == "seek":
        what, way = _name((on or held)[0]), "ahead" if seconds > 0 else "back"
        return f"MOVED {way} {_long(seconds)}: {what}" if after else f"NOT MOVED: {what} would not jump."
    if action == "resume":
        if on:
            return f"ALREADY PLAYING: {_name(on[0])}"
        return f"PLAYING AGAIN: {_name(now[0])}" if now else f"NOT RESUMED: {_name(held[0])} is still paused."
    old = (on or held)[0]
    if now and now[0]["title"] != old["title"]:
        return f"NOW PLAYING: {_name(now[0])}"
    return f"NOT SKIPPED: it is still on {_name(old)}."


_LEAD = r"^(?:(?:hey|ok|okay|no|now|and|so)[ ,]+)*(?:jarvis[ ,]+)?(?:(?:can|could|will|would) you )?(?:please )?(?:just )?"
_WHAT = r"(?:the |this |that |my )?(?:youtube )?(?:music|songs?|tracks?|audio|playback|videos?|clip|movie|film|lecture|episode|podcast)"
_ITEM = r"(?:song|track|video|clip|episode|one)"
_END = r"(?: (?:for me|for now|for a (?:bit|while|second|sec|minute|moment)|now|please|jarvis|on (?:youtube music|youtube|the laptop|my laptop)))*[ .!?]*$"
_SAID = [
    # "pass the music" is how the recogniser heard "pause the music"
    ("pause", re.compile(_LEAD + r"(?:(?:pause|pass|paws|pose|stop|halt|hold) " + _WHAT + r"|pause(?: it| that| this)?)" + _END, re.I)),
    ("pause", re.compile(_LEAD + r"(?:but )?(?:you |it |that )?(?:did ?n[o']?t|have ?n[o']?t|has ?n[o']?t) (?:really |actually )?"
                         r"(?:pause|stop)d?(?: (?:it|" + _WHAT + r"))?" + _END, re.I)),
    ("pause", re.compile(_LEAD + r"(?:the )?(?:music|song|video) is still (?:playing|on|going|running)" + _END, re.I)),
    ("resume", re.compile(_LEAD + r"(?:(?:resume|continue|un-?pause|restart) " + _WHAT + r"|un-?pause(?: it)?|play (?:the|my|this|that) (?:music|song|video)(?: again)?)" + _END, re.I)),
    ("next", re.compile(_LEAD + r"(?:(?:play |go to |skip to )?(?:the )?next " + _ITEM + r"|skip (?:it|this|this one|" + _WHAT + r"))" + _END, re.I)),
    ("previous", re.compile(_LEAD + r"(?:play |go (?:back )?to )?(?:the )?previous " + _ITEM + r"" + _END, re.I)),
    ("status", re.compile(_LEAD + r"(?:what(?:'s| is) (?:playing|this " + _ITEM + r")|(?:what|which) " + _ITEM + r" is (?:this|playing|on))"
                          r"(?: right)?" + _END, re.I)),
]


_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20,
            "thirty": 30, "forty five": 45, "sixty": 60, "half a": 0.5, "a few": 10, "couple of": 2, "a couple of": 2}
_SEEK = re.compile(_LEAD + r"(?:(skip|jump|go|move|fast ?forward|forward|rewind)(?: (?:it|" + _WHAT + r"))?)(?: (ahead|forwards?|back(?:wards?)?))?"
                   r"(?: by)? (\d{1,4}|half a|a few|(?:a )?couple of|forty five|an?|one|two|three|five|ten|fifteen|twenty|thirty|sixty)[ -]?"
                   r"(seconds?|secs?|s|minutes?|mins?)(?: (ahead|forwards?|back(?:wards?)?))?(?: (?:in|of|on) " + _WHAT + r")?" + _END, re.I)


def seek_wanted(text: str) -> int:
    """Seconds to jump for "skip ahead 30 seconds" or "go back a minute" (minus is back), else 0."""
    m = _SEEK.match((text or "").strip())
    if not m or len(text) > 90:
        return 0
    verb, way = m.group(1).lower(), (m.group(2) or m.group(5) or "").lower()
    if verb in ("go", "move", "jump") and not way:
        return 0
    n = m.group(3).lower()
    n = int(n) if n.isdigit() else _NUMBERS.get(n, 0)
    n = int(n * (60 if m.group(4).lower().startswith("m") else 1))
    return -n if way.startswith("back") or verb == "rewind" else n


def wanted(text: str):
    text = (text or "").strip()
    if seek_wanted(text):
        return "seek"
    return next((a for a, rx in _SAID if rx.match(text)), None) if len(text) <= 90 else None


def reply(action: str, seconds: int = 0) -> str:
    """Said in code, from what Windows reports: he must never claim a pause that did not happen.
    '' when there is nothing to resume, so "play the music" can pick a song instead."""
    r = control(action, seconds)
    kind, _, what = r.partition(": ")
    if kind == "NOTHING is playing or paused." and action == "resume":
        return ""
    if kind.startswith("MOVED"):
        return f"Moved {kind[6:]}, sir."
    return {
        "PAUSED": f"{what} is paused, sir." if action == "status" else f"Paused {what}, sir.",
        "ALREADY PAUSED": f"{what} is already paused, sir.",
        "PLAYING AGAIN": f"Playing {what} again, sir.",
        "ALREADY PLAYING": f"{what} is already playing, sir.",
        "NOW PLAYING": f"Now playing {what}, sir.",
        "PLAYING NOW": f"That's {what}, sir.",
        "NOT PAUSED": f"I tried, sir, but {what}",
        "NOT RESUMED": f"I tried, sir, but {what}",
        "NOT SKIPPED": f"I tried to skip, sir, but {what}",
        "NOT MOVED": f"I tried, sir, but {what}",
        "NOT DONE": "Windows won't tell me what's playing just now, sir, so I haven't changed anything.",
    }.get(kind, "Nothing is playing on the laptop, sir.")
