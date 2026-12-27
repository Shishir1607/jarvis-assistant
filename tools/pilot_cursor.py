# tools/pilot_cursor.py — Jarvis's own cursor, so sir can watch Pilot work.
#
# An amber arrow with a small label flies to each button Jarvis presses and shows what he types. If
# it cannot be drawn, Pilot works without it. (The idea is Open Ultron's; it moves the real mouse,
# this does not.)
import ctypes
import ctypes.wintypes as w
import functools
import queue
import threading
import time

W, H = 400, 72
SCALE = 0.8
TIP = 20                                # room around the point for the glow
AMBER, HOT, DARK = (255, 168, 60), (255, 214, 150), (26, 18, 6)
_todo = queue.Queue()
_lock = threading.Lock()
_alive = {"thread": None}


def aware() -> None:
    """Real pixels on this thread, whatever the screen scaling, so positions match."""
    try:
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass


def _send(*what) -> None:
    with _lock:
        t = _alive["thread"]
        if t is None or not t.is_alive():
            while not _todo.empty():
                _todo.get_nowait()
            _alive["thread"] = threading.Thread(target=_draw, daemon=True, name="pilot-cursor")
            _alive["thread"].start()
    _todo.put(what)


def fly(x: int, y: int, label: str = "", ms: int = 280) -> None:
    """Glide to a point and press there. Returns when it has arrived."""
    there = threading.Event()
    _send("fly", x, y, label, ms, there)
    there.wait(ms / 1000 + 0.6)


def say(label: str) -> None:
    _send("say", label)


def ready() -> None:
    """Drawn and settled, before the first key is pressed."""
    pt = (ctypes.c_long * 2)()
    ctypes.windll.user32.GetCursorPos(pt)
    there = threading.Event()
    _send("fly", pt[0], pt[1], "", 1, there)
    there.wait(2)


def hide(after: float = 0.0) -> None:
    _send("hide", after)


@functools.lru_cache(maxsize=8)
def _arrow(k: float, ring: float):
    """The arrow and its glow; made once, since only the label changes. [ring] 0 to 1: a press."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
    n = 3                                       # drawn large and made small, for smooth edges
    q = k * n
    size = (int(W * k), int(H * k))
    big = (size[0] * n, size[1] * n)
    arrow = [(int((x + TIP) * q), int((y + TIP) * q)) for x, y in
             ((0, 0), (0, 24), (6, 18.5), (10.5, 28), (15, 26), (10.7, 17), (19, 17))]
    shape = Image.new("L", big, 0)
    ImageDraw.Draw(shape).polygon(arrow, fill=255)
    shape = shape.resize(size, Image.LANCZOS)
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    for blur, power in ((9, 1.5), (4, 1.4), (1.6, 1.0)):     # wide and soft, then close and bright
        halo = shape.filter(ImageFilter.GaussianBlur(blur * k)).point(lambda v, p=power: min(255, int(v * p)))
        out.alpha_composite(Image.merge("RGBA", [Image.new("L", size, c) for c in AMBER] + [halo]))
    if ring:
        r, d = (5 + 13 * ring) * k, Image.new("L", size, 0)
        mid = TIP * k
        ImageDraw.Draw(d).ellipse((mid - r, mid - r, mid + r, mid + r), outline=int(255 * (1 - ring * 0.7)), width=max(2, int(2 * k)))
        d = ImageChops.lighter(d, d.filter(ImageFilter.GaussianBlur(2 * k)))
        out.alpha_composite(Image.merge("RGBA", [Image.new("L", size, c) for c in HOT] + [d]))
    out.alpha_composite(Image.merge("RGBA", [Image.new("L", size, c) for c in DARK] + [shape]))
    inner = Image.new("L", big, 0)
    ImageDraw.Draw(inner).polygon(arrow, fill=255, outline=0, width=int(1.6 * q))
    inner = inner.resize(size, Image.LANCZOS)
    out.alpha_composite(Image.merge("RGBA", [Image.new("L", size, c) for c in HOT] + [inner]))
    return out


def picture(text: str, k: float, ring: float = 0.0):
    """The arrow with its neon glow and label."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    out = _arrow(k, ring).copy()
    size = out.size
    if text:
        text = text if len(text) <= 38 else "…" + text[-37:]
        try:
            font = ImageFont.truetype("seguisb.ttf", int(14 * k))
        except OSError:
            font = ImageFont.load_default()
        d = ImageDraw.Draw(out)
        x, y = (TIP + 27) * k, (TIP + 30) * k
        wide = min(d.textlength(text, font=font), size[0] - x - 14 * k)
        box = (x - 8 * k, y - 11 * k, x + wide + 8 * k, y + 11 * k)
        glow = Image.new("L", size, 0)
        ImageDraw.Draw(glow).rounded_rectangle(box, 11 * k, fill=150)
        glow = glow.filter(ImageFilter.GaussianBlur(4 * k))
        out.alpha_composite(Image.merge("RGBA", [Image.new("L", size, c) for c in AMBER] + [glow]))
        d = ImageDraw.Draw(out)
        d.rounded_rectangle(box, 11 * k, fill=DARK + (255,), outline=AMBER + (255,), width=max(1, int(k)))
        d.text((x, y), text, font=font, fill=HOT + (255,), anchor="lm")
    return out


class _Blend(ctypes.Structure):
    _fields_ = [("op", ctypes.c_byte), ("flags", ctypes.c_byte), ("alpha", ctypes.c_ubyte), ("format", ctypes.c_byte)]


class _Bitmap(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("w", w.LONG), ("h", w.LONG), ("planes", w.WORD), ("bits", w.WORD), ("rest", w.DWORD * 6)]


def _dlls():
    u, g = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    P = ctypes.c_void_p
    u.CreateWindowExW.restype, u.CreateWindowExW.argtypes = P, [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD] + [ctypes.c_int] * 4 + [P] * 4
    u.UpdateLayeredWindow.argtypes = [P, P, P, P, P, P, w.DWORD, P, w.DWORD]
    u.SetWindowPos.argtypes = [P, P] + [ctypes.c_int] * 4 + [w.UINT]
    u.ShowWindow.argtypes, u.DestroyWindow.argtypes = [P, ctypes.c_int], [P]
    u.PeekMessageW.argtypes, u.DispatchMessageW.argtypes = [P, P, w.UINT, w.UINT, w.UINT], [P]
    g.CreateCompatibleDC.restype, g.CreateCompatibleDC.argtypes = P, [P]
    g.CreateDIBSection.restype, g.CreateDIBSection.argtypes = P, [P, P, w.UINT, P, P, w.DWORD]
    g.SelectObject.restype, g.SelectObject.argtypes = P, [P, P]
    g.DeleteObject.argtypes = g.DeleteDC.argtypes = [P]
    return u, g


def _draw() -> None:
    hwnd = None
    try:
        aware()
        from PIL import Image, ImageChops
        u, g = _dlls()
        k = max(1.0, u.GetDpiForSystem() / 96) * SCALE      # the same size on any screen
        tip = int(TIP * k)
        # On top, see-through to clicks, no taskbar, and never active: it cannot take the keyboard.
        hwnd = u.CreateWindowExW(0x8 | 0x20 | 0x80 | 0x80000 | 0x08000000, "Static", "Jarvis cursor", 0x80000000,
                                 0, 0, 10, 10, None, None, None, None)
        if not hwnd:
            raise OSError("no window")
        pt = w.POINT()
        u.GetCursorPos(ctypes.byref(pt))
        at, msg, now = [float(pt.x), float(pt.y)], w.MSG(), {"text": ""}

        def pump():
            while u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                u.DispatchMessageW(ctypes.byref(msg))

        def paint(im):
            r, gr, b, a = im.split()
            r, gr, b = (ImageChops.multiply(c, a) for c in (r, gr, b))     # Windows wants the colour already dimmed
            raw = Image.merge("RGBA", (b, gr, r, a)).tobytes()
            info, bits = _Bitmap(40, im.width, -im.height, 1, 32), ctypes.c_void_p()
            dc = g.CreateCompatibleDC(None)
            bmp = g.CreateDIBSection(dc, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
            old = g.SelectObject(dc, bmp)
            ctypes.memmove(bits, raw, len(raw))
            to, size, src = w.POINT(int(at[0]) - tip, int(at[1]) - tip), w.SIZE(im.width, im.height), w.POINT(0, 0)
            blend = _Blend(0, 0, 255, 1)
            u.UpdateLayeredWindow(hwnd, None, ctypes.byref(to), ctypes.byref(size), dc, ctypes.byref(src), 0, ctypes.byref(blend), 2)
            g.SelectObject(dc, old)
            g.DeleteObject(bmp)
            g.DeleteDC(dc)

        def label(text):
            if text != now["text"]:
                now["text"] = text
                paint(picture(text, k))

        paint(picture("", k))
        u.ShowWindow(hwnd, 4)                               # shown without being made active
        quiet, gone_at = time.time(), None
        while time.time() - quiet < 60:                     # never left behind on his screen
            try:
                job = _todo.get(timeout=0.03)
            except queue.Empty:
                if gone_at and time.time() >= gone_at:
                    break
                pump()
                continue
            quiet, gone_at = time.time(), None
            if job[0] == "hide":
                gone_at = time.time() + job[1]
            elif job[0] == "say":
                if not (_todo.queue and _todo.queue[0][0] == "say"):    # behind: only the newest words
                    label(job[1])
            elif job[0] == "fly":
                _, x, y, text, ms, there = job
                label(text)
                a, start = list(at), time.time()
                while True:
                    p = min(1.0, (time.time() - start) * 1000 / max(ms, 1))
                    e = 1 - (1 - p) ** 3                    # quick away, gentle in
                    at[0], at[1] = a[0] + (x - a[0]) * e, a[1] + (y - a[1]) * e
                    u.SetWindowPos(hwnd, -1, int(at[0]) - tip, int(at[1]) - tip, 0, 0, 0x11)
                    pump()
                    if p >= 1:
                        break
                    time.sleep(0.008)
                there.set()
                if ms > 1:
                    for r in (0.3, 0.65, 1.0):
                        paint(picture(text, k, r))
                    paint(picture(text, k))
            pump()
    except Exception as e:
        print(f"[Jarvis] pilot cursor: {type(e).__name__}: {e}")
        while not _todo.empty():                            # nobody waits for a picture that is not coming
            job = _todo.get_nowait()
            if job[0] == "fly":
                job[5].set()
    finally:
        if hwnd:
            u.DestroyWindow(hwnd)
