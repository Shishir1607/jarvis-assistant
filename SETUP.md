# Setting up your own Jarvis

You need a Windows 11 laptop. The phone app is optional and needs an Android phone.

## The quick way: let Claude Code do it

1. Install [Git](https://git-scm.com), [Python 3.12](https://www.python.org/downloads/) (tick "Add
   to PATH"), [Node.js](https://nodejs.org) and Google Chrome.
2. Get a free Groq key at https://console.groq.com/keys. It is the only key you need to start.
3. Download this project and open the folder in Claude Code.
4. Paste this:

```text
Set up Jarvis on this laptop for me. Read SETUP.md, README.md and CLAUDE.md first, then follow the
steps in "Steps for Claude Code" in SETUP.md, one at a time, checking each before the next.

First ask me, in one go: my first name, what Jarvis should call me (sir, ma'am, my name), a phrase
about me, my city, which folders he may search and write to, whether I want the phone app, and
whether I have a WLED light strip. Ask before downloading or installing anything.

Never ask me to paste a key or password into this chat, and never print the contents of .env. Open
.env for me and tell me which line to fill in. At the end, tell me what works, what doesn't, and
what is left for me to do.
```

After that, just say what you want changed. For example:

- "Make him less formal, and stop calling me sir."
- "Remove the light strip feature completely."
- "Add a tool that tells me when my next bus leaves."
- "He should prefer Spotify instead of YouTube Music."

## Steps for Claude Code

Each step ends with a check. If a check fails, fix that before moving on.

1. **Look at the laptop.** Check `python --version` (3.12), `node --version`, `git --version`, and
   that Chrome is installed. Tell the user what is missing.
2. **Install the Python packages.** `python -m pip install -r requirements.txt`. If one fails, read
   the comments in that file: some are optional.
3. **Create the settings file.** Copy `.env.example` to `.env`. Fill in `JARVIS_OWNER`,
   `JARVIS_OWNER_ABOUT` and `JARVIS_OWNER_CITY` from the answers. Set `JARVIS_VAULT_PATHS` (folders
   he may search) and `JARVIS_FS_WRITE_ROOTS` (folders he may change), separated by `;`. The user
   types the keys in themselves. Leave `JARVIS_ACCESS_TOKEN` empty: one is made on the first run.
4. **Adapt the manner.** The character is in `get_system_prompt` in `config.py`, and it says "sir"
   and "he" throughout. If the user wants something else, change it there first, then in the fixed
   replies (search `brain/`, `interfaces/`, `tools/`, `frontend/src/` and `phone/lib/` for `sir`).
   Tests check some of those replies, so update them together. The joke style is `SYSTEM` in
   `brain/comedy.py`, and the email style is `brain/voice/email_sample.txt`: ask the user for an
   email they wrote themselves and use that. `brain/lean.py` finds prompt rules by how they start,
   so rename them there too if you reword the beginning of a rule.
5. **Adapt to the country.** Some defaults are for India: speech recognition (`STT_LANGUAGE=en-IN`),
   national news, NSE/BSE shares, rupee rates and Hindu festival wishes (`tools/festivals.py`). Ask
   which to keep.
6. **Run the tests.** `python -m pytest -q`. They use a stand-in model, cost nothing and need no key.
7. **Check the models.** `python -m brain.doctor` shows which ones answer. One working model is enough.
   Free models come and go: if one is gone, edit `BRAIN_CHAIN` and `TIER_FIRST` in `config.py`.
8. **Build the screen.** In `frontend`: `npm install`, then `npm run build`.
9. **Try him in a browser.** `python main.py web`, open http://127.0.0.1:8000 and ask him the time,
   then something that needs a web search. Stop it with Ctrl+C.
10. **Build the laptop app.** `powershell -NoProfile -ExecutionPolicy Bypass -File app\build.ps1`
    makes `Jarvis.exe`. Opening it starts the server by itself.
11. **Start with Windows, if wanted.** Put a shortcut to `jarvis_server.pyw` in the Startup folder
    (`Win+R`, then `shell:startup`).
12. **Index the user's files, if wanted.** `python -m tools.vault --dry-run` shows what would be
    read. Show the user, then run it without `--dry-run`. It only reads.

### Extras, only if the user wants them

- **Gmail (reading and drafts).** `GMAIL_ADDRESS` and a Google *app password* in `.env`. Jarvis can
  never send an email, by design.
- **More free models.** The other keys in `.env.example`.
- **Bluetooth to the phone.** The `winrt` packages listed at the end of `requirements.txt`.
- **Phone app (Android).** Put these in one folder: Flutter in `flutter\`, JDK 21 in a folder whose
  name starts with `jdk-`, and the Android SDK in `sdk\`. Set the environment variable
  `JARVIS_ANDROID_TOOLS` to that folder, then run `phone\build.ps1`. It makes `Jarvis.apk`. Install
  it, then ask for a pairing code in the laptop app and type it on the phone. Last built with
  Flutter 3.47.8. Back up `android-user-home\debug.keystore`: updates need the same key.
- **Light strip.** Any strip running [WLED](https://kno.wled.ge) on the same Wi-Fi is found by
  itself. Set its current limit in WLED to suit its power supply first. To follow music or the
  screen, install [LedFx](https://www.ledfx.app) and
  [HyperHDR](https://github.com/awawa-dev/HyperHDR), set `JARVIS_LEDFX` and `JARVIS_HYPERHDR`, and
  in LedFx add the strip with the name `jarvis-strip`. Without a strip, set `JARVIS_WLED=0`.

## Keep these private

`.env`, `data/` and `Jarvis.apk` hold your keys, your chats and your pairing. `.gitignore` already
leaves the private ones out. Before pushing anywhere, look at `git status`.
