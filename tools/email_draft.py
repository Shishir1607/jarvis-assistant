# tools/email_draft.py
# Jarvis writes sir's email. Jarvis does not send sir's email.
#
# THERE IS DELIBERATELY NO SEND FUNCTION IN THIS MODULE. Not a disabled one, not
# one behind a flag — none. A prompt rule saying "never send" is a preference an
# unusual phrasing can talk its way around; an absent function is not. If sending
# is ever wanted it should be a separate, explicit piece of work with its own
# confirmation step, not a quiet addition here.
#
# Each draft is written twice:
#   .md   readable, reviewable, diffable — what sir actually reads
#   .eml  double-click to open in his mail client, pre-filled and UNSENT,
#         so the last action is always his finger on Send.
import os
import re
from datetime import datetime
from email.message import EmailMessage

from config import DRAFTS_DIR

_SLUG_STRIP = re.compile(r"[^a-z0-9]+")


def _ensure_dir():
    os.makedirs(DRAFTS_DIR, exist_ok=True)


def _slug(text: str, limit: int = 40) -> str:
    s = _SLUG_STRIP.sub("-", (text or "").lower()).strip("-")
    return (s[:limit].rstrip("-") or "untitled")


def _paths(draft_id: str):
    return (os.path.join(DRAFTS_DIR, draft_id + ".md"),
            os.path.join(DRAFTS_DIR, draft_id + ".eml"))


def draft_email(to: str, subject: str, body: str, note: str = "", humanize: bool = True) -> str:
    """
    Write one email draft to disk. Returns a confirmation plus the full draft,
    so the model can read it back to sir rather than claiming it wrote something
    he cannot see.
    """
    to, subject, body = (to or "").strip(), (subject or "").strip(), (body or "").strip()
    if not body:
        return "There was no body to write, sir, so nothing was drafted."
    if not subject:
        subject = "(no subject)"
    # In sir's voice, not a chatbot's (tools/humanize.py). Skipped only for text
    # sir wrote himself, which is already his voice.
    if humanize:
        from tools.humanize import humanize as _humanize
        body = _humanize(body)

    _ensure_dir()
    stamp = datetime.now()
    draft_id = f"{stamp:%Y-%m-%d-%H%M}-{_slug(subject)}"
    # Subjects that start alike, drafted in the same minute, used to share an id
    # and silently overwrite each other (four pitches did). Never reuse one.
    base, n = draft_id, 2
    while os.path.exists(_paths(draft_id)[0]):
        draft_id, n = f"{base}-{n}", n + 1
    md_path, eml_path = _paths(draft_id)

    md = (f"# {subject}\n\n"
          f"- **To:** {to or '(recipient not set)'}\n"
          f"- **Drafted:** {stamp:%A, %d %B %Y at %I:%M %p}\n"
          f"- **Status:** DRAFT — not sent, and Jarvis cannot send it\n"
          + (f"- **Context:** {note}\n" if note else "")
          + f"\n---\n\n{body}\n")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md)

    # .eml so sir can open it straight into his mail client, already filled in.
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    with open(eml_path, "w", encoding="utf-8") as f:
        f.write(str(msg))

    # Also into his Gmail Drafts folder when Gmail is connected (IMAP only —
    # see tools/gmail_drafts.py; it cannot send either).
    from tools.gmail_drafts import save_draft as _to_gmail
    gmail = _to_gmail(to, subject, body)

    return (f"Drafted and saved as '{draft_id}', sir. Not sent — I have no means to send it.\n"
            f"{gmail}\n"
            f"  readable: {md_path}\n"
            f"  openable: {eml_path}  (double-click to load it into your mail client)\n\n"
            f"To: {to or '(not set)'}\nSubject: {subject}\n\n{body}")


def list_drafts(limit: int = 20) -> str:
    """Every draft on disk, newest first."""
    _ensure_dir()
    files = sorted((f for f in os.listdir(DRAFTS_DIR) if f.endswith(".md")), reverse=True)
    if not files:
        return "There are no email drafts, sir."
    lines = [f"{len(files)} draft(s), newest first — none of them sent:"]
    for name in files[:limit]:
        draft_id = name[:-3]
        to = subject = ""
        try:
            with open(os.path.join(DRAFTS_DIR, name), encoding="utf-8") as f:
                for line in f:
                    if line.startswith("# "):
                        subject = line[2:].strip()
                    elif line.startswith("- **To:**"):
                        to = line.split("**To:**", 1)[1].strip()
                    elif line.startswith("---"):
                        break
        except OSError:
            pass
        lines.append(f"  {draft_id}\n      to {to or '(not set)'} — {subject}")
    if len(files) > limit:
        lines.append(f"  ... and {len(files) - limit} older.")
    return "\n".join(lines)


def read_draft(draft_id: str) -> str:
    """The full text of one draft, by id (or the newest matching fragment)."""
    _ensure_dir()
    draft_id = (draft_id or "").strip()
    names = sorted((f[:-3] for f in os.listdir(DRAFTS_DIR) if f.endswith(".md")), reverse=True)
    if not names:
        return "There are no email drafts, sir."
    match = next((n for n in names if n == draft_id),
                 next((n for n in names if draft_id and draft_id.lower() in n.lower()), None))
    if match is None:
        return f"No draft matches '{draft_id}', sir. Use list_drafts to see what exists."
    with open(_paths(match)[0], encoding="utf-8") as f:
        return f.read()


def revise_draft(draft_id: str, body: str, subject: str = "", to: str = "") -> str:
    """
    Replace a draft's body (and optionally subject/recipient), keeping its id.
    The previous version is kept alongside as .md.bak — sir may prefer what was
    already there, and silently destroying his words is not acceptable.
    """
    _ensure_dir()
    current = read_draft(draft_id)
    if current.startswith("No draft matches") or current.startswith("There are no"):
        return current

    header, _, old_body = current.partition("\n---\n\n")
    old_to = ""
    old_subject = "(no subject)"
    for line in header.splitlines():
        if line.startswith("# "):
            old_subject = line[2:].strip()
        elif line.startswith("- **To:**"):
            old_to = line.split("**To:**", 1)[1].strip()

    names = sorted((f[:-3] for f in os.listdir(DRAFTS_DIR) if f.endswith(".md")), reverse=True)
    match = next((n for n in names if n == draft_id),
                 next(n for n in names if draft_id.lower() in n.lower()))
    md_path, _ = _paths(match)
    try:
        os.replace(md_path, md_path + ".bak")
    except OSError:
        pass

    out = draft_email(to or (old_to if old_to != "(recipient not set)" else ""),
                      subject or old_subject,
                      body or old_body,
                      note=f"revision of {match}")
    return "Revised, sir — the previous wording is kept as .md.bak.\n\n" + out


def drafts_folder() -> str:
    _ensure_dir()
    return DRAFTS_DIR
