# tools/gmail_drafts.py
# Put a draft into sir's Gmail "Drafts" folder. That is all this module does.
#
# It talks IMAP — mailbox access — with a Gmail app password. IMAP can file a
# message into a folder; it cannot send one. Sending is SMTP, which is not
# imported anywhere here, and tests/test_safety.py fails if it ever is. So the
# rule from email_draft.py still holds structurally: Jarvis writes, sir reads it
# in Gmail and presses Send himself.
#
# GMAIL_ADDRESS=you@gmail.com GMAIL_APP_PASSWORD=<16-character app password from
# myaccount.google.com/apppasswords>
import imaplib
import os
import re
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

IMAP_HOST = "imap.gmail.com"


def _settings():
    return (os.getenv("GMAIL_ADDRESS", "").strip(),
            os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "").strip())


def configured() -> bool:
    address, password = _settings()
    return bool(address and password)


def _drafts_folder(imap) -> str:
    """Gmail's Drafts folder is named per language; find it by its \\Drafts flag."""
    typ, folders = imap.list()
    for raw in folders or []:
        line = raw.decode(errors="replace") if isinstance(raw, bytes) else str(raw)
        if "\\Drafts" in line:
            m = re.search(r'"([^"]+)"\s*$', line) or re.search(r"(\S+)\s*$", line)
            if m:
                return f'"{m.group(1)}"'
    return '"[Gmail]/Drafts"'


def save_draft(to: str, subject: str, body: str) -> str:
    """File one unsent draft in Gmail. Returns a line for the model to relay."""
    address, password = _settings()
    if not (address and password):
        return "Gmail is not connected, so it is saved on the laptop only."
    msg = EmailMessage()
    msg["From"] = address
    if to:
        msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="jarvis.local")
    msg.set_content(body)
    try:
        with imaplib.IMAP4_SSL(IMAP_HOST, 993, timeout=20) as imap:
            imap.login(address, password)
            folder = _drafts_folder(imap)
            typ, _ = imap.append(folder, r"(\Draft)",
                                 imaplib.Time2Internaldate(time.time()), bytes(msg))
        if typ != "OK":
            return "Gmail refused the draft; it is saved on the laptop only."
        return "It is also in your Gmail Drafts folder, unsent — open Gmail, check it, and press Send."
    except imaplib.IMAP4.error:
        return ("Gmail rejected the login (check GMAIL_APP_PASSWORD in .env); "
                "the draft is saved on the laptop only.")
    except OSError as e:
        return f"Gmail could not be reached ({type(e).__name__}); the draft is saved on the laptop only."
