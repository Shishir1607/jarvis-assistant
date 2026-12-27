# tools/vision.py — Jarvis's eyes.
#
# A single Gemini-vision call turns an image or a PDF into words, which the
# rest of the agent can then reason about. One place keeps the vision call
# out of the agent loop; screenshots, attached files and camera photos all go
# through here.
#
# Gemini is the free tier with the highest free vision allowance; the key is
# already in .env, and it accepts images and PDFs natively.
import base64
import os
from io import BytesIO

from PIL import Image

GEMINI_URL = ("https://generativelanguage.googleapis.com/v1beta/openai/"
              "chat/completions")
MAX_SIDE = 1600  # a photo that is bigger wastes tokens for no sharper reading


def _shrink(png_bytes: bytes) -> bytes:
    """Keep an image under MAX_SIDE on its long edge: smaller tokens, no
    accuracy lost on screenshots or phone photos."""
    try:
        img = Image.open(BytesIO(png_bytes))
    except Exception:
        return png_bytes
    img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    out = BytesIO()
    # JPEG at quality 85: a screenshot drops from ~480 KB (PNG) to ~120 KB, and
    # text stays perfectly legible to the model. Smaller upload, faster reply.
    img.convert("RGB").save(out, format="JPEG", quality=85)
    return out.getvalue()


GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


def see(data: bytes, mime: str, prompt: str = "") -> str:
    """Describe or answer a question about one image or PDF. Returns plain text.
    Tries Gemini first; falls back to Groq (Llama-4 Scout, free vision) if Gemini
    is busy or over quota, so a 503 for one of them doesn't fail the whole call."""
    import json
    import urllib.request
    gkey = os.getenv("GEMINI_API_KEY", "").strip()
    rkey = os.getenv("GROQ_API_KEY", "").strip()
    if not gkey:
        return "I can't read images: no vision API key is set, sir."
    if mime.startswith("image/"):
        shrunk = _shrink(data)
        if shrunk is not data:              # re-encoded as JPEG
            data, mime = shrunk, "image/jpeg"
    url_payload = f"data:{mime};base64,{base64.b64encode(data).decode()}"
    question = (prompt or "Describe what is in this image or document. If it looks like a "
                "screenshot of software, say exactly which app and what the user is probably "
                "stuck on, and give the next step.").strip()

    # Flash-Lite 3.8 s and correct; full Flash timed out after 40 s; Groq no longer serves any
    # vision model (both Llama-4 models return 404), which is why every screenshot ask failed.
    providers = []
    if gkey:
        providers.append(("Gemini", GEMINI_URL, gkey, "gemini-flash-lite-latest", 25))
        providers.append(("Gemini", GEMINI_URL, gkey, "gemini-flash-latest", 45))

    last = None
    for name, api_url, key, model, wait in providers:
        body = json.dumps({"model": model, "max_tokens": 700, "temperature": 0.2,
                           "messages": [{"role": "user", "content": [
                               {"type": "text", "text": question},
                               {"type": "image_url", "image_url": {"url": url_payload}},
                           ]}]}).encode()
        try:
            req = urllib.request.Request(api_url, data=body,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                         "User-Agent": "Jarvis/1.0"})
            out = json.load(urllib.request.urlopen(req, timeout=wait))
            text = out.get("choices", [{}])[0].get("message", {}).get("content") or ""
            if text.strip():
                return text
            last = f"{name} returned no content"
        except Exception as e:
            last = f"{name}: {type(e).__name__}"
            continue
    return f"I couldn't read that right now ({last}), sir."
