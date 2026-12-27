# interfaces/cli.py
import uuid
import sys
from brain.memory import init_db, save_message, load_history, clear_history
from brain.llm import stream_final, is_brain_alive

COMMANDS = """
Commands:
  /clear   — wipe conversation history
  /brief   — what happened while Jarvis was closed
  /scope   — where Jarvis may write, and what is off limits
  /cmds    — which commands Jarvis may run
  /undo    — undo the last file change
  /drafts  — email drafts awaiting your review (none are sent)
  /vault   — what Jarvis has indexed from your files
  /reindex — re-scan your folders for new or changed documents
  /profile — show everything Jarvis has learned about you
  /forget  — /forget <key> to delete one learned fact
  /history — show current session history
  /exit    — quit
"""


def run():
    from config import enable_utf8_console
    enable_utf8_console()
    init_db()

    if not is_brain_alive():
        print("[Jarvis] Brain offline — no provider in the chain answered.")
        print("          Add a free key to jarvis/.env: GROQ_API_KEY from")
        print("          https://console.groq.com/keys is instant and needs no card.")
        print("          Then run  python -m brain.doctor  to confirm.")
        sys.exit(1)

    session = str(uuid.uuid4())

    print("=" * 50)
    from brain.llm import _current
    print(f"  JARVIS — online ({_current()})")
    print("  Type /help for commands")
    print("=" * 50)

    # Jarvis is not always on, by design, so it catches up instead of
    # interrupting: what came due, what is waiting, what went quiet. This also
    # re-arms pending reminders, which the in-memory scheduler drops on exit.
    try:
        from tools.brief import gather, render
        opening = render(gather())
        if opening:
            print()
            print(opening)
    except Exception as e:
        print(f"[Jarvis] Could not assemble the brief ({type(e).__name__}).")

    while True:
        try:
            user_input = input("\nYou: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\n[Jarvis] Shutting down.")
            break

        if not user_input:
            continue

        if user_input == "/exit":
            print("[Jarvis] Shutting down.")
            break
        elif user_input == "/clear":
            clear_history(session)
            print("[Jarvis] Memory cleared.")
            continue
        elif user_input == "/history":
            history = load_history(session)
            if not history:
                print("[Jarvis] No history yet.")
            for msg in history:
                print(f"  {msg['role'].upper()}: {msg['content'][:80]}")
            continue
        elif user_input == "/brief":
            from tools.brief import gather, render
            print(render(gather()))
            continue
        elif user_input == "/scope":
            from tools.filesystem import scope
            print(scope())
            continue
        elif user_input == "/cmds":
            from tools.shell import shell_scope
            print(shell_scope())
            continue
        elif user_input == "/undo":
            from tools.filesystem import undo
            print(undo())
            continue
        elif user_input == "/drafts":
            from tools.email_draft import list_drafts, drafts_folder
            print(list_drafts())
            print(f"  folder: {drafts_folder()}")
            continue
        elif user_input == "/vault":
            from tools.vault import stats
            print(stats())
            continue
        elif user_input == "/reindex":
            from tools.vault import reindex, stats
            print("[Jarvis] Re-scanning your folders (read-only)...")
            r = reindex()
            print(f"[Jarvis] added {r['added']}, updated {r['updated']}, "
                  f"removed {r['removed']}, unchanged {r['unchanged']}.")
            print(stats())
            continue
        elif user_input == "/profile":
            from brain.profile import summary
            print(summary())
            continue
        elif user_input.startswith("/forget"):
            from brain.profile import forget
            key = user_input[len("/forget"):].strip()
            print(forget(key) if key else "Usage: /forget <key>")
            continue
        elif user_input == "/help":
            print(COMMANDS)
            continue

        history = load_history(session)
        print("\nJarvis: ", end="", flush=True)

        full_reply = ""
        for kind, text in stream_final(user_input, history, interface="text"):
            if kind == "meta":
                print(f"\n  {text} ...", end="", flush=True)
            else:
                print(text, end="", flush=True)
                full_reply += text
        print()

        save_message("user", user_input, session)
        save_message("assistant", full_reply, session)
