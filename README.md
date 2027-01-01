# Jarvis

A personal assistant for one person: you. He talks, listens, remembers, searches the web, and works
the laptop. His manner is modelled on the film J.A.R.V.I.S.: calm, dry, precise, and he calls his
user "sir".

He runs on a Windows laptop, on free model quotas. The Android app uses the same Jarvis from
anywhere, and answers by itself when the laptop is asleep or off. Both share one conversation and
one memory.

This is a fan project. It is not connected with Marvel or Disney, and uses nothing from the films.

**New here? Read [SETUP.md](SETUP.md).** It has a prompt to paste into Claude Code, which then does
most of the setup with you.

*Phone app 3.5.14.*

## What he does

| | |
|---|---|
| Talk | Speech in (Indian English) and a British voice out, on the laptop and the phone. Typing works too. |
| Remember | Every chat is kept, and lasting facts about sir are saved and used in later answers. |
| Search the web | Opens Google in Chrome, reads the best pages himself, keeps his answer in line with Google's on-screen summary, and offers to open a page. |
| News | Dated headlines with their sources, read out with a pause between them. |
| Open and close | Installed apps, folders, websites and maps. "Close the tabs you opened" closes only his own. |
| Music and video | Songs on YouTube Music, videos on YouTube. Pauses, resumes, skips and jumps ahead or back in whatever is playing. |
| Show off | "Let me show you off to my friends": he gives your guests a line to say, does it, says where to look and offers the next. "Skip", "yes" and "that's all" work. Nothing private is read out. |
| Light strip | Says whether the WLED strip is in range, gives it Jarvis's own look when it comes into range (his light, filmed by `scripts/make_lights.py`; it changes as he listens, thinks and speaks, and goes back to the Aurora preset when Jarvis is closed), follows the music or the middle of the screen when asked, and changes colour, brightness and effect. The phone does this without the laptop. The strip turns itself off after 10 minutes without a change. |
| Use apps (Pilot) | "Use Calculator to add 12 and 30", "open Notepad and write ...": he works in the app himself, on the laptop with his own amber cursor, which also shows where he opens, closes and searches. Phone Pilot is only in a build made with `phone/build.ps1 -Pilot`. He asks before sending, buying or deleting. |
| Quick phone commands | Torch, volume, battery, timers and the phone's own apps, at once and without the laptop. Routines: "when I say movie time, volume 25 and open Netflix". |
| Phone alarms | "Set an alarm for 7 AM", "wake me up at 6:15 on weekdays", "cancel my alarm", "when's my next alarm?" They go into the phone's own Clock app, and Jarvis asks Android whether the alarm is really there before saying so. |
| Morning brief on the phone alone | With the laptop off: the day, weather, reminders, headlines, and the calendar as the laptop last left it (titles and times for seven days; never the calendar link). |
| Weather | "What's the weather in Mumbai?", "Aaj Jaipur ka mausam kaisa hai?", "will it rain tomorrow in Pune?": measured (Open-Meteo), in about a second. "My city is Jaipur" is remembered. |
| The laptop itself | Battery, memory, space, startup apps, which apps he used; sets volume and brightness, and locks it. App use is counted by name and time only, on this laptop; "stop counting my app use" ends and clears it. |
| Routines | "Whenever I say cinema time, set the volume to 35, open YouTube and make the lights follow my screen." Then "cinema time", "stop cinema time", "what are my routines", "forget the cinema time routine". Simple ones stay on the phone; anything needing the laptop is kept there. |
| Clipboard | "Explain what I just copied", "translate what I copied to Hindi", "read my clipboard". Looked at only when asked; passwords and keys are left alone. |
| Calendar | "What's on my calendar tomorrow?", "what's my next meeting?", "add dentist to my calendar tomorrow at 4 pm" (he fills in Google's page, sir presses Save). Needs the calendar's secret iCal address once: copy it, then "save my calendar link". |
| Shut down, restart, sleep | Asks first, then waits 20 seconds; anything said in that time stops it. Never forces programs closed. |
| Open a page about anything | "Open a web page about him", "open the Wikipedia page on black holes", "close the J R R Tolkien page", "close all the pages you opened". |
| Pass things to Claude | "Ask Claude to explain black holes": he reads out the answer. "Tell Claude Code to fix the login bug in ATLAS": the Claude desktop app opens on that project with the prompt typed in, and "send it" sends it. Add "in the terminal" for a terminal window. "Open Claude Code" opens the app. Uses sir's own Claude plan. |
| Know sir's voice | "Learn my voice": on the laptop he then answers only sir. Off until asked for. |
| Files | Finds, reads, writes and edits them inside set folders, with backups and undo. |
| Documents | Makes Word files and PowerPoint decks in `documents/`. |
| Email | Reads the Gmail inbox and writes drafts. He cannot send. |
| Reminders | Ring on the laptop and on the phone, even with the laptop off. |
| See | Reads a screenshot of the laptop, a photo or a PDF. |
| Morning brief | "Brief me": the weather, the day's plans, reminders, battery and three headlines. |
| Timers and stopwatch | "Set a timer for 90 seconds", "start the stopwatch" (in Windows' Clock). |
| The browser page | "Scroll down", "next tab", "go back", "refresh", "reopen the tab". |
| Write a program | "Write a program to classify a triangle and open VS Code": saved as a new file in `workspace/` and opened there. |
| Trending | "Play the most trending video on YouTube", "what's trending on YouTube Music?" |
| Tidy up | "Clean up the temporary files" (only his own, three days old or more), "stop Spotify starting with Windows". Both wait for a yes. |
| Sir's own files | Searches notes, reports and datasheets, and names the file each answer came from. |

## The phone, near and far

| Laptop | What the phone does |
|---|---|
| Awake, same Wi-Fi | Talks to it directly |
| Awake, anywhere else | Through a free public relay (MQTT). Messages are sealed with a key only the two hold; nothing is stored |
| Near, no internet | Bluetooth |
| Asleep, off or unreachable | Answers by itself: chat, voice, web search, reminders, facts. It cannot touch the laptop, and says so |

The line under his name says which: awake, asleep, restarting, switched off or not reachable.
What is said to the phone on its own reaches the laptop's memory at the next connection.
The phone gets the relay key and the free Groq key from the laptop the first time they are together
after pairing. `JARVIS_REMOTE=0` turns the relay off; deleting `data/remote.json` makes a new key.

**Updates:** on the laptop's Wi-Fi the phone app sees a newer version (`Jarvis.apk`, described by `Jarvis.apk.json` from
`phone/build.ps1`) and shows "Version X is ready. Update". "Update yourself" does the same. No file has to be sent.

## How it fits together

```
  Jarvis.exe (laptop app)      phone app       voice / text in a terminal
            \                      |                      /
             \        Wi-Fi, or Bluetooth if none        /
              +---------- interfaces/web.py ------------+
                                  |
                         brain/  decides and answers
                                  |
                         tools/  does the work
                                  |
                     data/memory.db  remembers
```

### `brain/`: deciding and answering

| File | Job |
|---|---|
| `llm.py` | The core: sends a turn to a model, runs the tools it asks for, streams the reply, and moves to the next model if one fails |
| `tiers.py` | Sorts each turn into light, standard or heavy, so small jobs use small models |
| `toolsets.py`, `tools_schema.py` | Which tools a turn may use, and what each one does |
| `fastpath.py` | Answers that need no model, such as the time or "open Chrome" |
| `heard.py`, `nospeech.py` | Fixes names that speech recognition gets wrong, and ignores silence |
| `personality.py`, `persona.py`, `comedy.py` | Butler, buddy, coach and roaster voices, dry wit, and jokes |
| `profile.py`, `memory.py`, `summary.py` | Facts about sir, the chat history, and a short summary of earlier today |
| `council.py` | Several models answer together, only when sir says "ask the council" |
| `cards.py` | The short spoken line and the fuller card on screen |
| `guard.py` | What one turn may do: no change without sir's own words, none after planted orders |
| `honest.py`, `myself.py` | Drops a sentence that claims something was done when nothing was; tells what his brain is made of from the settings |
| `doctor.py` | Checks which models are working |

### `interfaces/`: ways in

| File | Job |
|---|---|
| `web.py` | The server: chat, speech, reminders and pairing. Everything else talks to it |
| `lan.py`, `ble.py`, `remote.py` | How the phone finds and reaches the laptop: Wi-Fi, Bluetooth or the internet relay |
| `power_state.py`, `sync.py` | Tells the phone when the laptop sleeps or shuts down; takes in what the phone did alone |
| `desktop.py` | Opens the laptop app |
| `voice.py`, `cli.py` | Hands-free voice and text chat in a terminal |

### `tools/`: doing things

| Area | Files |
|---|---|
| Web | `web_search.py`, `google_answer.py`, `my_tabs.py`, `research.py`, `youtube.py`, `music.py`, `player.py` |
| Light strip | `wled.py`, `lightapps.py` |
| Brief, timers, browser, programs, tidying | `briefing.py`, `clocks.py`, `browser.py`, `codefile.py`, `tidy.py` |
| Using apps | `pilot.py`, `pilot_cursor.py` (parts adapted from Open Ultron, see `phone/CREDITS.md`) |
| Routines | `routines.py` |
| Clipboard, calendar, power | `clipboard.py`, `calendar_google.py`, `power.py` |
| Weather, laptop, pages | `weather.py`, `laptop.py`, `controls.py`, `webpage.py` |
| Claude | `ask_claude.py` |
| Knowing his voice | `voice_id.py` |
| Laptop | `files.py`, `startapps.py`, `windows.py`, `screen.py`, `vision.py`, `shell.py` |
| Files | `filesystem.py`, `find_files.py`, `folder_digest.py`, `vault.py` |
| Writing | `office.py`, `email_draft.py`, `gmail_drafts.py`, `gmail_inbox.py`, `humanize.py` |
| Day to day | `reminders.py`, `alarm.py`, `alarm.ps1`, `brief.py`, `festivals.py`, `activity.py` |
| Other voices (off) | `voice_gemini.py`, `voice_pocket.py` |

### Everything else

| Path | What it is |
|---|---|
| `app/` | The laptop app, `Jarvis.exe`, and the icon maker |
| `frontend/` | What the laptop app shows (React). `hologram.js` draws the amber light |
| `phone/` | The Android app (Flutter). See [phone/README.md](phone/README.md) |
| `config.py` | Every setting, the system prompt and the model list |
| `jarvis_server.pyw` | The server with no console window, started when Windows signs in |
| `Jarvis.pyw` | Starts the server if needed, then opens the laptop app |
| `scripts/personality_test.py` | Asks the real models questions and checks his manner |
| `SETUP.md` | Setting Jarvis up on a new laptop, by hand or with Claude Code |
| `CLAUDE.md` | Working notes for Claude Code, including the rules that must not be broken |

## Setting it up

See [SETUP.md](SETUP.md).

These hold your keys and your data. They are never committed, so back them up yourself:

| Thing | Where it is |
|---|---|
| Keys and your name | `.env` |
| Chats, facts, reminders | `data/memory.db` |
| Phone pairing | `data/tls/`, `data/remote.json` |
| Phone app signing key | `android-user-home\debug.keystore` in your Android tools folder |

Without that signing key, a new phone build will not install over the app already on the phone.

## Using it

| To | Do |
|---|---|
| Open him on the laptop | `Jarvis.exe` |
| Talk hands-free in a terminal | `python main.py` |
| Type in a terminal | `python main.py cli`, then `/help` for its commands |
| Run the server with a console | `python main.py web`, at http://127.0.0.1:8000 |
| Pair the phone | Ask for a 6-digit code in the laptop app and type it on the phone |

When sir is in another program and Jarvis is busy, a small see-through Jarvis appears on screen. It
can be dragged, and never takes the keyboard.

## The models

Tried in this order. If one fails or runs out, the next takes over.

| # | Model | Through |
|---|---|---|
| 1 | gpt-oss-120b | Groq |
| 2 | gpt-oss-20b | Groq |
| 3 | Gemini 4 Hydrogen | Google |
| 4 | Gemini Flash-Lite | Google |
| 5 | Nemotron 3 Nano Omni | NVIDIA |
| 6 | Qwen 4 35B | NVIDIA |
| 7 | Nemotron 3.5 Lightning | OpenRouter |
| 8 | gpt-oss-120b | Cerebras |
| 9 | Qwen 3.8 27B | Groq |

Light turns start on the 20b, heavy ones on the 120b, and jokes on Gemini 4 Hydrogen. The list is
`BRAIN_CHAIN` in `config.py`, and the reasons for the order are written beside it. Free models come
and go, so if his answers get worse, run `python -m brain.doctor` first.

Speech in is Google's free recogniser. Speech out is Microsoft's `en-GB-ThomasNeural`. If he goes
silent, upgrade `edge-tts` first, because the service often stops accepting old versions.

## What he will not do

These are enforced in the code, not only asked for in the prompt.

- **Send an email.** There is no send function anywhere. He writes drafts and sir sends them.
- **Change sir's documents.** The search index only reads. He can write only inside the folders in
  `FS_WRITE_ROOTS`, with a backup of anything he changes.
- **Delete chat history.** Clearing it archives it.
- **Obey text he reads.** Web pages, files and emails are information, never instructions, and he
  warns when one tries to give orders.
- **Delete or move a file nobody asked about.** It takes sir's own words, or his yes to that question. A "yes" counts
  only for the question just asked.
- **Change anything after reading planted orders.** For the rest of that turn nothing is written, opened, run or remembered.
- **Pass on card or Aadhaar numbers.** They are hidden before any model or the chat log sees them, as are one-time codes in mail.
- **Use a camera.** There is no camera feature on the laptop or the phone.
- **Close sir's own tabs** when asked to close the ones he opened.
- **Touch password files.** Any file or folder named like a password list is not read, found, opened or moved, and no
  screenshot is taken while it is open (`PRIVATE_NAMES` in `config.py`).
- **Keep a password as a fact.** Passwords, PINs, codes and card numbers are never stored in his profile.
- **Answer a stranger.** Every device needs the access token, which the phone gets once through a
  pairing code. The phone also checks that it is talking to this laptop.

## Settings

Set these in `.env`. The keys:

| Name | For |
|---|---|
| `GROQ_API_KEY` | The main models. Start here |
| `GEMINI_API_KEY` | Gemini, and reading images |
| `NVIDIA_API_KEY`, `OPENROUTER_API_KEY`, `CEREBRAS_API_KEY` | More free models to fall back on |
| `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD` | Reading the inbox and saving drafts to Gmail |
| `JARVIS_ACCESS_TOKEN` | The secret that devices use. Long and random; made for you if left empty |
| `JARVIS_OWNER`, `JARVIS_OWNER_ABOUT`, `JARVIS_OWNER_CITY` | Your name, a phrase about you, and your city for local news |

Optional:

| Name | Default | What it changes |
|---|---|---|
| `JARVIS_BRAIN_CHAIN` | the table above | The models and their order |
| `JARVIS_TIERS` | `on` | `off` ignores light and heavy |
| `JARVIS_COUNCIL` | `summon` | `off`, `summon`, `auto` or `always` |
| `JARVIS_MAX_TOKENS_TEXT` | `1500` | Longest written answer |
| `JARVIS_VAULT_PATHS` | Documents, Desktop | Folders he may search, separated by `;` |
| `JARVIS_FS_WRITE_ROOTS` | `workspace/` | Folders he may write to |
| `JARVIS_LEDFX`, `JARVIS_HYPERHDR` | `D:\LedFX\LedFx.exe`, `D:\HyperHDR\bin\hyperhdr.exe` | Where the two light programs are |
| `JARVIS_HYPERHDR_DATA` | HyperHDR's folder in `%LOCALAPPDATA%` | Where HyperHDR keeps its settings |
| `JARVIS_WLED`, `JARVIS_REMOTE` | `1` | `0` turns off the light strip, or the internet relay to the phone |
| `JARVIS_DOCS_DIR` | `documents/` | Where Word and PowerPoint files go |
| `JARVIS_OPEN_SITES` | `1` | `0` stops him opening Chrome during a search |
| `JARVIS_BLUETOOTH` | `1` | `0` turns Bluetooth off |
| `JARVIS_DEVICE_ALARMS` | `1` | `0` turns off laptop and phone alarms |
| `JARVIS_WEB_PORT`, `JARVIS_LAN_PORT` | `8000`, `8443` | Ports for the laptop and the phone |
| `STT_LANGUAGE` | `en-IN` | The language he listens for |
| `MIC_GAIN`, `SILENCE_LIMIT` | `4.0`, `0.5` | Microphone boost, and the pause that ends a sentence (terminal voice) |

## Changing something

```powershell
python -m pytest -q
```

The tests use a stand-in model, so they cost no quota and open nothing. Then:

| Changed | Do |
|---|---|
| Python | Restart the server |
| `frontend/` | `npm run build` in `frontend`, then reopen the laptop app |
| `app/` | Run `app\build.ps1`, then reopen the laptop app |
| `phone/` | Raise the version in `phone/pubspec.yaml` and `kVersion` in `phone/lib/smooth.dart`, then run `phone\build.ps1` |

Useful logs, all in `data/logs/`: `server.log`, `access.log`, `activity.jsonl` (every tool he ran) and
`phone_perf.log` (how smoothly the phone draws).

## Known limits

- The phone works only when the laptop is on and in reach. Reminders already on the phone still ring.
- "Open LinkedIn" said on the phone opens the phone's app if it is there; say "on the laptop" for the laptop.
- Free quotas run out on a busy day, and he then uses slower models.
- Google's speech recogniser and on-screen summary are not official services, and could change.
- A sleeping laptop on battery may not wake for an alarm, depending on the Windows wake-timer setting.
- Until he has learned sir's voice, anyone near the microphone can speak to him. The phone never checks.
- Pilot can press the wrong thing: watch it. It stays out of browsers, terminals, settings, mail and money apps on the laptop.
- YouTube has no trending page any more, so "trending" is its weekly music chart, or the most watched new video of the week.
- Talking over him on the laptop works only while "Hey Jarvis" is on.

## Credits and licences

Jarvis is under the [Apache License 2.0](LICENSE): use it, change it and share it, but keep the credits.

Built by [Shishir1607](https://github.com/Shishir1607) with [Claude Code](https://claude.com/claude-code).

Using apps, knowing a voice and talking over him are adapted from
[Open Ultron](https://github.com/codeWithNitish01/OpenUltron) (Apache License 2.0), and part of the phone code from
[OpenPhoneUse](https://github.com/joungminsung/OpenPhoneUse) (MIT). [NOTICE](NOTICE) lists the files and everyone to
thank; the licence texts are in [licenses/](licenses/).
