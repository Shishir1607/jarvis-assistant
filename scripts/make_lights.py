# scripts/make_lights.py: Jarvis's own looks for the light strip, filmed from the real orb.
#
# One line through the light, near-black at the
# ends, amber strands, a white-hot core. It moves as the orb does: the orb
# (frontend/src/hologram.js) is drawn here frame by frame in a browser nobody sees, one line is taken
# through each frame, and each thing he can be doing gets its colour. The strip plays the result with its own
# "Image" effect: one layer, no new firmware. After any change raise VERSION: the strip keeps files by
# name, and a playing one must not be replaced.
import base64
import io
import json
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
WIDTH, MS, VERSION = 104, 40, 2
OUT = ROOT / "tools" / "lights"
JOIN = 20                               # frames that melt the end of the loop into its start
# Dark to white-hot; the blue is the app's own, from its far corners.
AMBER = [(0, 0x000000), (.12, 0x1C0D05), (.4, 0xA0390B), (.62, 0xF8721B), (.8, 0xFFC831), (.93, 0xFFFFAF), (1, 0xFFFFFF)]
GOLD = [(0, 0x000000), (.12, 0x1C1205), (.4, 0xA0640B), (.62, 0xF8A81B), (.8, 0xFFD84A), (.93, 0xFFFFAF), (1, 0xFFFFFF)]
EMBER = [(0, 0x000000), (.12, 0x1C0A04), (.45, 0xA02A06), (.72, 0xF0540F), (.9, 0xFFA02E), (1, 0xFFE08A)]
BLUE = [(0, 0x000000), (.12, 0x040F24), (.4, 0x0A3C96), (.65, 0x1E82E6), (.85, 0x78D2FF), (1, 0xF0FAFF)]
# frames, colours, and the most the strip may draw on average at half brightness, in mA (its limit is 1,000;
# it once restarted at 1,060)
LOOKS = {"idle": (160, AMBER, 300), "listening": (80, BLUE, 420), "thinking": (80, EMBER, 330), "speaking": (100, GOLD, 480)}
BROWSERS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe"]

FILM = """<!doctype html><body style="margin:0;background:#000"><canvas id="c" style="width:560px;height:560px"></canvas><pre id="out"></pre>
<script type="module">
let DRAW; const animate = (d) => { DRAW = d; return () => {}; }, pixelRatio = () => 1;
%s
const cv = document.getElementById("c"), S = { plain: true, state: "idle", level: 0, shape: "home", x: 0, y: 0, size: .74 };
createHologram(cv, () => S);
const gl = cv.getContext("webgl"), small = Object.assign(document.createElement("canvas"), { width: 180, height: 180 }), g = small.getContext("2d");
let ms = 0; const step = () => { ms += %d; DRAW(ms, 1); };
for (let i = 0; i < 90; i++) step();
const out = {};
for (const [state, n] of %s) {
  S.state = state; const lines = [], shots = [];
  for (let i = -40; i < n; i++) {
    const w = i * .04 * 6.2832;                          // a voice: some syllables louder, some gaps
    S.level = state === "speaking" || state === "listening" ? Math.max(0, .5 + .45 * Math.sin(w * 2.6) + .3 * Math.sin(w * 4.1 + 1) - .25 * Math.sin(w * .7)) : 0;
    step(); if (i < 0) continue;
    const H = 8, px = new Uint8Array(560 * H * 4); gl.readPixels(0, 280 - H / 2, 560, H, gl.RGBA, gl.UNSIGNED_BYTE, px);
    const line = new Float32Array(560);
    for (let y = 0; y < H; y++) for (let x = 0; x < 560; x++) { const k = (y * 560 + x) * 4; line[x] += (px[k] * .5 + px[k + 1] * .35 + px[k + 2] * .15) / 255 / H; }
    lines.push([...line].map((v) => +v.toFixed(3)));
    if (i %% 2 === 0) { g.drawImage(cv, 0, 0, 180, 180); shots.push(small.toDataURL("image/jpeg", .8).split(",")[1]); }
  }
  out[state] = { lines, shots };
}
document.getElementById("out").textContent = "FILM" + JSON.stringify(out) + "END";
</script>"""


def film() -> dict:
    js = (ROOT / "frontend" / "src" / "hologram.js").read_text(encoding="utf-8")
    js = re.sub(r"^import .*power\.js.*$", "", js, flags=re.M).replace("export function", "function")
    page = FILM % (js, MS, json.dumps([[k, v[0] + JOIN] for k, v in LOOKS.items()]))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        (Path(d) / "film.html").write_text(page, encoding="utf-8")
        exe = next(b for b in BROWSERS if Path(b).exists())
        dom = subprocess.run([exe, "--headless=new", "--no-first-run", f"--user-data-dir={d}/profile", "--enable-unsafe-swiftshader",
                              "--virtual-time-budget=60000", "--dump-dom", (Path(d) / "film.html").as_uri()],
                             capture_output=True, timeout=100).stdout.decode("utf-8", "ignore")
    return json.loads(dom[dom.index("FILM{") + 4:dom.index("}END") + 1])


def ramp(stops, n=128):
    out = []
    for i in range(n):
        v = i / (n - 1)
        (a, ca), (b, cb) = next((p, q) for p, q in zip(stops, stops[1:]) if v <= q[0])
        f = (v - a) / (b - a)
        out.append(tuple(round((ca >> s & 255) * (1 - f) + (cb >> s & 255) * f) for s in (16, 8, 0)))
    return out


PEAK = 680                              # no single frame draws more, in mA at half brightness


def draws(colours, lines):
    """About how many mA at half brightness: on average, and at most."""
    each = (np.array(colours) / 255) ** 2.2 * 20 * .5
    all_ = each.sum(1)[np.array(lines)].sum(1)
    return float(all_.mean()), float(all_.max())


def lights(raw, name):
    """One line through the orb, as 104 lights: contrast up, colours on, and no more current than allowed."""
    n, stops, most = LOOKS[name]
    a = np.array(raw)
    k = np.linspace(0, 1, JOIN)[:, None]
    a[:JOIN] = a[n:n + JOIN] * (1 - k) + a[:JOIN] * k         # the end runs into the start
    a = a[:n]
    side = int(a.shape[1] * .21)                              # beyond it there is only the dark round him
    at = np.linspace(side, a.shape[1] - side, WIDTH + 1).astype(int)
    a = np.stack([a[:, p:q].mean(1) for p, q in zip(at, at[1:])], 1)
    still = a.mean(0)                                         # the glow that never changes, and what moves in it
    moves = a - still
    moves /= np.percentile(np.abs(moves), 97, axis=0).clip(.012)      # as lively at the dim ends as by the core
    still = (still - still.min()) / (still.max() - still.min())
    moves = (np.roll(moves, 1, 0) + 2 * moves + np.roll(moves, -1, 0)) / 4       # no hard flicker in a dark room
    core = np.exp(-((np.arange(WIDTH) - (WIDTH - 1) / 2) / 4.5) ** 2)          # white-hot
    a = np.clip(still * .72 + .06 + .32 * core + moves * (.10 + .19 * np.sqrt(still)), 0, 1)
    colours, bend = ramp(stops), .75
    while True:
        lines = np.round(127 * a ** bend).astype(int).tolist()
        for i, line in enumerate(lines):                     # a loud moment gives way by itself, not the whole film
            while draws(colours, [line])[1] > PEAK:
                line = [int(p * .97) for p in line]
            lines[i] = line
        if draws(colours, lines)[0] <= most:
            return colours, lines
        bend += .05


def _lzw(pixels, bits):
    clear, out, held, have = 1 << bits, bytearray(), 0, 0
    size, table = bits + 1, {(i,): i for i in range(1 << bits)}
    codes = clear + 2

    def put(code):
        nonlocal held, have
        held |= code << have
        have += size
        while have >= 8:
            out.append(held & 255)
            held >>= 8
            have -= 8
    put(clear)
    run = ()
    for p in pixels:                    # a line is far too short to fill the table
        if run + (p,) in table:
            run += (p,)
            continue
        put(table[run])
        table[run + (p,)] = codes
        codes += 1
        if codes > 1 << size:
            size += 1
        run = (p,)
    put(table[run])
    if codes + 1 > 1 << size:           # the reader has added one more by now
        size += 1
    put(clear + 1)
    if have:
        out.append(held & 255)
    return bytes([bits]) + b"".join(bytes([len(out[i:i + 255])]) + out[i:i + 255] for i in range(0, len(out), 255)) + b"\0"


def gif(colours, lines) -> bytes:
    """Every frame whole, so the strip never has to work out what changed."""
    out = b"GIF89a" + struct.pack("<HHBBB", WIDTH, 1, 0xF6, 0, 0) + b"".join(bytes(c) for c in colours)
    out += b"\x21\xFF\x0BNETSCAPE2.0\x03\x01\0\0\0"
    for line in lines:
        out += b"\x21\xF9\x04\x04" + struct.pack("<H", MS // 10) + b"\0\0"
        out += b"\x2C" + struct.pack("<HHHHB", 0, 0, WIDTH, 1, 0) + _lzw(line, 7)
    return out + b"\x3B"


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    shot, sheet = film(), []
    for name in LOOKS:
        colours, lines = lights(shot[name]["lines"], name)
        data = gif(colours, lines)
        (OUT / f"jv{VERSION}-{name}.gif").write_bytes(data)
        print(name, len(data), "bytes, about", "%d mA, at most %d" % draws(colours, lines))
        sheet.append((name, colours, lines, [Image.open(io.BytesIO(base64.b64decode(s))) for s in shot[name]["shots"]]))
    if len(sys.argv) > 1:               # to look at: the orb, and the strip under it, one mode after another
        from PIL import ImageDraw, ImageFilter
        out = []
        for name, colours, lines, orbs in sheet:
            for i in range(0, min(len(lines), 100), 2):
                im = Image.new("RGB", (640, 300), (6, 4, 3))
                im.paste(orbs[i // 2].resize((220, 220)), (210, 8))
                row = Image.new("RGB", (WIDTH, 1))
                row.putdata([colours[p] for p in lines[i]])
                im.paste(row.resize((624, 26), Image.BILINEAR), (8, 246))
                ImageDraw.Draw(im).text((10, 10), name, fill=(255, 200, 130), font_size=20)
                out.append(im)
        out[0].save(sys.argv[1], save_all=True, append_images=out[1:], duration=MS * 2, loop=0)
        still = Image.new("RGB", (WIDTH * 8 + 20, 660), (40, 40, 40))
        for k, (_, colours, lines, _o) in enumerate(sheet):
            im = Image.new("RGB", (WIDTH, len(lines)))
            im.putdata([colours[p] for line in lines for p in line])
            still.paste(im.resize((WIDTH * 4, 320), Image.BILINEAR), ((k % 2) * (WIDTH * 4 + 20), (k // 2) * 340))
        still.save(sys.argv[1] + ".png")
