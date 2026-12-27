"""Draws Jarvis's icon: the hologram's core inside broken orbit rings.

    python app/icon/make_icon.py     -> master.png (1024), small.png (for 48 px and under),
                                        jarvis.ico, the browser tab icon and the phone's icons

The small one is drawn separately, with fewer and thicker parts: shrinking the detailed one
turns it into a blur on the taskbar."""
import math
import os
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
S = 2048
C = S / 2
DEEP, AMBER, GOLD, WHITE = (255, 84, 14), (255, 140, 30), (255, 196, 92), (255, 248, 226)


def ring(d, r, squash, turn, arcs, width, colour):
    """Arcs (start, end in degrees) of a circle of radius r, seen tilted."""
    ct, st = math.cos(turn), math.sin(turn)
    for a, b in arcs:
        n = int((b - a) * 3)
        for i in range(n + 1):
            t = math.radians(a + (b - a) * i / n)
            x, y = math.cos(t) * r, math.sin(t) * r * squash
            near = (math.sin(t) + 1) / 2                     # the near side is thicker
            w = width * (0.55 + 0.6 * near)
            px, py = C + x * ct - y * st, C + x * st + y * ct
            d.ellipse((px - w, py - w, px + w, py + w), fill=colour)


def glow(img, *radii):
    out = img
    for r, k in radii:
        b = img.filter(ImageFilter.GaussianBlur(r)).point(lambda v, k=k: min(255, int(v * k)))
        out = ImageChops.add(out, b)
    return out


def base():
    bg = Image.new("RGB", (S, S), (8, 4, 2))
    halo = Image.new("RGB", (S, S))
    ImageDraw.Draw(halo).ellipse((C - 620, C - 620, C + 620, C + 620), fill=(74, 26, 5))
    blue = Image.new("RGB", (S, S))                          # a little blue in the far corners
    b = ImageDraw.Draw(blue)
    for x in (0, S):
        for y in (0, S):
            b.ellipse((x - 470, y - 470, x + 470, y + 470), fill=(8, 44, 112))
    bg = ImageChops.add(bg, blue.filter(ImageFilter.GaussianBlur(190)))
    return ImageChops.add(bg, halo.filter(ImageFilter.GaussianBlur(230)))


def rounded(img):
    m = Image.new("L", (S, S))
    ImageDraw.Draw(m).rounded_rectangle((0, 0, S - 1, S - 1), radius=int(S * 0.22), fill=255)
    out = img.convert("RGBA")
    out.putalpha(m)
    return out


def core(d, r, spikes):
    for i in range(spikes):
        a = i * math.tau / spikes
        L = r * (1.75 if i % 2 == 0 else 1.3)
        d.polygon([(C + math.cos(a + s) * q, C + math.sin(a + s) * q)
                   for s, q in ((-0.14, r * .8), (0, L), (0.14, r * .8))], fill=GOLD)
    d.ellipse((C - r, C - r, C + r, C + r), fill=GOLD)
    d.ellipse((C - r * .72, C - r * .72, C + r * .72, C + r * .72), fill=WHITE)


def master_art():
    random.seed(4)
    art = Image.new("RGB", (S, S))
    d = ImageDraw.Draw(art)
    for k in range(120):                                     # fine filaments round the core
        r, a = random.uniform(300, 520), random.uniform(0, 360)
        ring(d, r, random.uniform(.25, 1), random.uniform(0, math.pi), [(a, a + random.uniform(15, 70))],
             2.2, random.choice((DEEP, AMBER)))
    ring(d, 790, .36, math.radians(-32), [(8, 118), (132, 262), (278, 344)], 17, AMBER)
    ring(d, 790, .36, math.radians(34), [(-30, 84), (100, 196), (214, 316)], 17, DEEP)
    ring(d, 700, .97, 0, [(20, 96), (112, 214), (228, 300), (314, 372)], 13, GOLD)
    for i in range(120):                                     # disk-platter ticks
        a = i * 3
        if any(lo < a % 360 < hi for lo, hi in ((20, 96), (112, 214), (228, 300))):
            t = math.radians(a)
            r2 = 760 if i % 5 else 800
            d.line((C + math.cos(t) * 726, C + math.sin(t) * 726 * .97, C + math.cos(t) * r2,
                    C + math.sin(t) * r2 * .97), fill=AMBER, width=8)
    core(d, 190, 16)
    return glow(art, (14, .8), (60, .75), (150, .7))


def cut(img, circle=False):
    if not circle:
        return rounded(img)
    m = Image.new("L", (S, S))
    ImageDraw.Draw(m).ellipse((0, 0, S - 1, S - 1), fill=255)
    out = img.convert("RGBA")
    out.putalpha(m)
    return out


def floating(art, share):
    """The light alone on a clear square, for Android's adaptive icon (it moves the layers)."""
    import numpy as np
    a = np.asarray(art, dtype=np.float32)
    alpha = a.max(axis=2, keepdims=True)
    rgba = np.concatenate([a / np.maximum(alpha, 1) * 255, alpha], axis=2).clip(0, 255).astype("uint8")
    n = int(S * share)
    out = Image.new("RGBA", (S, S))
    out.paste(Image.fromarray(rgba, "RGBA").resize((n, n), Image.LANCZOS), ((S - n) // 2,) * 2)
    return out


def small():
    art = Image.new("RGB", (S, S))
    d = ImageDraw.Draw(art)
    ring(d, 800, .40, math.radians(-34), [(14, 166), (194, 346)], 58, AMBER)
    ring(d, 800, .40, math.radians(34), [(14, 166), (194, 346)], 58, DEEP)
    d.ellipse((C - 330, C - 330, C + 330, C + 330), fill=(8, 4, 2))
    d.ellipse((C - 270, C - 270, C + 270, C + 270), fill=GOLD)
    d.ellipse((C - 185, C - 185, C + 185, C + 185), fill=WHITE)
    return rounded(ImageChops.add(base(), glow(art, (40, .5), (130, .5))))


def main():
    root = os.path.dirname(os.path.dirname(HERE))
    size = lambda img, n: img.resize((n, n), Image.LANCZOS)
    art = master_art()
    big, little = cut(ImageChops.add(base(), art)), small()
    size(big, 1024).save(os.path.join(HERE, "master.png"))
    size(little, 512).save(os.path.join(HERE, "small.png"))
    sizes = [16, 24, 32, 48, 64, 128, 256]
    layers = [size(little if n <= 48 else big, n) for n in sizes]
    layers[-1].save(os.path.join(root, "jarvis.ico"), sizes=[(n, n) for n in sizes], append_images=layers[:-1])
    size(little, 64).save(os.path.join(root, "frontend", "public", "favicon.png"))
    res = os.path.join(root, "phone", "android", "app", "src", "main", "res")
    disc, front = cut(ImageChops.add(base(), art), circle=True), floating(art, .74)
    for name, k in (("mdpi", 1), ("hdpi", 1.5), ("xhdpi", 2), ("xxhdpi", 3), ("xxxhdpi", 4)):
        d = os.path.join(res, f"mipmap-{name}")
        size(big, int(48 * k)).save(os.path.join(d, "ic_launcher.png"))
        size(disc, int(48 * k)).save(os.path.join(d, "ic_launcher_round.png"))
        size(front, int(108 * k)).save(os.path.join(d, "ic_launcher_foreground.png"))


if __name__ == "__main__":
    main()
