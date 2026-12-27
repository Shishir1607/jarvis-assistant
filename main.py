# main.py — Jarvis entry point
#   python main.py          -> voice mode (hands-free, say "Jarvis ...")
#   python main.py cli      -> text chat in the terminal
#   python main.py web      -> web UI backend (http://127.0.0.1:8000)
import sys


def main():
    from config import enable_utf8_console
    enable_utf8_console()

    mode = sys.argv[1] if len(sys.argv) > 1 else "voice"

    if mode in ("cli", "text", "chat"):
        from interfaces.cli import run
    elif mode in ("voice", "mic"):
        from interfaces.voice import run
    elif mode in ("web", "server"):
        from interfaces.web import run
    else:
        print(f"Unknown mode '{mode}'. Use 'voice' (default), 'cli', or 'web'.")
        return

    run()


if __name__ == "__main__":
    main()
