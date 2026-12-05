# Offline Voice-to-Action System Controller

A voice assistant that **controls your laptop without internet**. Speak or type a task in simple
English. It turns the task into a **workflow** and shows it on screen while reading it aloud, then
asks **"Is this workflow correct?"**. It only starts after you say yes. It also asks a second time
before anything that can't be undone. No audio, screen data or text ever leaves the machine.

| | Link |
|---|---|
| ▶ **Live demo** (runs this repo's real planner in your browser) | **[keishore206.github.io/offline-voice-controller](https://keishore206.github.io/offline-voice-controller/)** |
| 🎮 **Voice-to-action for games** (Clash Royale web demo) | [keishore206.github.io/offline-voice-controller/cr](https://keishore206.github.io/offline-voice-controller/cr/) |
| ⬇ **Android app** (CRVoice.apk: offline speech, AI mode) | [download the latest APK](https://github.com/keishore206/offline-voice-controller/releases/latest/download/CRVoice.apk) |
| ⌨ **Windows apps** | `start-assistant.bat` (this assistant) · [`games/clash-royale/run.bat`](games/clash-royale) (game controller) |

**What's in this repository**

| Part | What it does | Where |
|---|---|---|
| **System controller** | voice → workflow → "Is this workflow correct?" → safe actions on Windows, fully offline | [`voice_controller/`](voice_controller), [`tests/`](tests) |
| **Live web demo** | the same planner (`rules.py`, `workflow.py`) running in the browser via Pyodide (Python on WebAssembly), with yes / no / change answers | [`docs/`](docs) (GitHub Pages), built by [`scripts/build_site.py`](scripts/build_site.py) |
| **Voice-to-action for games** | the same idea for Clash Royale: a Windows app (`run.bat`, offline speech + phone mirror), an **Android app** that needs no laptop, a web demo with a **phone mic over QR**, and an optional **AI mode** that plays Training Camp by itself | [`games/clash-royale/`](games/clash-royale) |

How it meets the brief (offline voice-to-action): **speech recognised offline** (faster-whisper / Vosk / Windows SAPI) ·
**task → workflow** (rule planner < 1 ms, local LLM for the rest) · **user confirms before anything runs** ·
**safe execution** (second confirmation for risky actions, offline socket guard) · **accessible** (voice-only use,
spoken replies, high contrast, text size, keyboard; WCAG 2.2 AA, see [ACCESSIBILITY.md](ACCESSIBILITY.md)) ·
**tested** (193 tests: `python -m pytest -q`).

```
You:        tell arjun that the lab got moved to 3pm
Assistant:  Here is the workflow, 1 step: write a new message draft to Arjun saying
            "the lab got moved to 3pm" (not sent). Is this workflow correct?
You:        no, send it to priya instead
Assistant:  Okay, I updated the workflow. ... Is this workflow correct?
You:        yes
Assistant:  Okay, starting now. ... Drafted a message to Priya.
```

Answers it understands: **yes** (yes / go ahead / ok / do it) · **no** (no / cancel / never mind) ·
**a change** ("change 3pm to 4pm", "4pm not 3pm", "send it to priya", "no, open notepad instead").
If nobody answers, it cancels. Nothing runs until you approve.

> "Open my Physics folder, find yesterday's lab report, copy the final table, and paste it into a
> new message draft for Arjun."

```
open_folder physics -> find_file "lab report" (yesterday) -> copy_table final -> compose_message Arjun
```
This plan is made in under 1 ms, opens Explorer with the report highlighted, extracts the right
table from the .docx, and opens a mail draft to Arjun. If you then say "send it", the assistant
asks you to confirm out loud first.

## How it works

```
 mic ──► STT (faster-whisper / Vosk) ──► Planner ──► Safety gate ──► Tools ──► OS
                                          │  ▲          │ "yes, go ahead"?     │
                       rule planner ◄─────┘  │          ▼                      ▼
                       local LLM (Ollama) ───┘   speaks via OS TTS     screen OCR (RapidOCR)
                       sees screen text + results of each step (ReAct loop)
```

| Layer | Tech | Offline? |
|---|---|---|
| Speech → text | faster-whisper `base.en` (int8, CPU), or Vosk small (40 MB) | yes, models are stored in `models/` |
| Planning | Rule planner for common phrasings, plus an Ollama model (`llama3.2:3b`) that handles anything else and recovers from failed steps | yes, Ollama runs on localhost only |
| Screen vision | `mss` screenshot + RapidOCR (ONNX) → text with coordinates | yes |
| Actions | Files, docx/xlsx tables, mail drafts, PyAutoGUI click/type/keys/scroll | yes |
| Voice reply | pyttsx3 → Windows SAPI5 | yes |

**Privacy guarantee:** `privacy.block_network = true` patches Python's sockets so the process can
only connect to `127.0.0.1`. Any outbound connection raises `OfflineViolation`, and a test checks
this. The LLM host is also refused if it isn't loopback.

**Safety:** sending messages, clicks on buttons such as *Send/Delete/Pay/Submit*, Ctrl+Enter,
Shift+Delete, and pressing Enter in a chat window all need a spoken confirmation. If the answer is
"no", "wait" or "cancel", or there is silence, the action is cancelled. You can also move the mouse
into a screen corner to abort any movement immediately (PyAutoGUI failsafe).

## Setup (Windows, Python 3.11)

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python scripts\download_models.py      # needs internet ONCE: whisper base.en + vosk small + Kokoro voices
python scripts\download_models.py --whisper --whisper-size small   # Tamil / Hindi (~480 MB)
.\install.ps1                          # Start-menu + Desktop shortcuts
# optional, for free-form commands: install Ollama (ollama.com), then
ollama pull llama3.2:3b
python -m voice_controller --doctor    # checks every component
```

## Install (shortcuts, no console window)

```powershell
.\install.ps1             # Start-menu + Desktop shortcut "Offline Voice Assistant" (its own icon)
.\install.ps1 -Startup    # ... and start automatically when you sign in to Windows
.\install.ps1 -Uninstall  # remove the shortcuts again
```
The shortcut runs the window without a console. Everything it prints goes to `logs\assistant.log`.
To pin it, right-click its taskbar button while it's running and choose *Pin to taskbar*.

## Talking to it

| How | |
|---|---|
| **Ctrl+Alt+Space** anywhere in Windows | starts listening, even when the window is behind other apps (change it with `[gui] hotkey`) |
| **Hands-free** (tick it in the window) | always listening for *"Computer, …"*, e.g. *"Computer, play a song"*. Say just *"Computer"* and it answers *"Yes?"* |
| **F2 / Speak button**, or type | as before |
| **I speak: Tamil / Hindi** (in the window) | it understands Tamil or Hindi and translates to English on this PC (Whisper `small`, downloaded once). Common Hindi command words such as *kam karo*, *chalao* and *gaana* are understood too |

## What you can say

| Area | Examples |
|---|---|
| **Music & video** | play a song · play shape of you · pause · resume · next song · previous song |
| **Volume & screen** | volume up / down · set volume to 40 · volume at half · mute · unmute · brightness 60 · dim the screen |
| **PC** | take a screenshot (→ Pictures\Screenshots) · lock my pc · what time is it · battery level · shut down / restart / sleep (asks first; "cancel shutdown" within 30 s) |
| **Web pages** | subscribe to mr beast · open mr beast channel · open youtube and click on shorts · open google and type cats in the search box · read this page |
| **Pictures** | download the second car image · open google, go to car images, select one and download it |
| **Files** | find yesterday's lab report and move it to desktop · rename it to final · copy it to physics folder · zip it · delete it (Recycle Bin, asks first) · mail the second table to priya |
| **Writing** | write a leave letter for 2 days in word · make a table of my marks in excel · create a timetable for my exams (the local AI writes it; saved in Documents\Assistant) |
| **WhatsApp** | whatsapp arjun saying I'll be late · send a whatsapp to priya saying call me (asks before sending). Add `"phone": "91XXXXXXXXXX"` to the person in `contacts.json` |
| **Timers** | set a timer for 5 minutes · start a 10 minute timer for tea · remind me to call amma at 6pm · remind me in 20 minutes to drink water · list my reminders · cancel all reminders. They ring with a voice and a pop-up while the assistant runs; ones missed while it was closed ring when it starts |
| **Routines** | after any task: *"save this as study mode"*, then later just *"study mode"* · *"do that again"* · *"list my routines"* · *"forget study mode"* |
| **Apps & Paint** | open word in my pc · open paint and draw a house |

Plans that the local AI made, that you approved and that worked, are **remembered** in
`memory.json`. The same request next time is planned instantly instead of waiting 5–30 s for the AI.

### Chrome only
Every web page opens in **Google Chrome**, never Edge, even though Windows' default browser is Edge.

Web tasks (search, YouTube, clicking and typing on pages) run in the assistant's **own Chrome
window**, with its own profile in `chrome-profile\`. Chrome doesn't allow controlling your everyday
profile, so this window is separate. The assistant talks to it through Chrome's local control port
(127.0.0.1 only), so it clicks buttons and types into boxes **by their names on the page**, without
reading the screen. It also skips YouTube ads when it can. **Sign in to YouTube/Google once in
that window** (it remembers you); things like *Subscribe* need it.
Saving pictures from Google Images opens a tab in your own Chrome.
Set `[browser] control = "default"` to put everything in tabs of your own Chrome instead.

### The voice talks while it works
The voice runs in its own thread, so tasks start right away while it is still talking:
- **Answering early** (clicking Yes, or saying "yes" while it asks) finishes the sentence it's in,
  with no cut-off, skips the rest of the question, and the work starts at once.
- In tasks with several steps it **announces each step while doing it** ("Step 2: draw a house in
  Paint"). Turn this off with `narrate_steps = false` in `[tts]`.
- The microphone opens only after it has stopped talking, so it never hears itself.
- **Speak / Ctrl+Alt+Space** while it's talking: it goes quiet and listens. **Esc / Stop task**
  silences it and stops the task.

### Local AI
`llama3.2:3b` stays the default. On this laptop (7.8 GB RAM) I compared it with `qwen2.5:3b` on the
same requests: llama planned more of them correctly and faster. A 7B model would leave too little
memory for speech, voice and the browser. Any Ollama model can be set in `[llm] model`.

## Run

**Window mode (recommended):** the Start-menu shortcut, `start-assistant.bat`, or:

```powershell
cd D:\offline-voice-controller
.\.venv\Scripts\activate
python -m voice_controller --gui              # the assistant window - really does the tasks
python -m voice_controller --gui --dry-run    # PRACTICE MODE: only shows what it would do
```

> In practice mode (`--dry-run`) **nothing happens on screen**. A yellow banner says so, and so does
> every reply. Leave it out when you want the tasks really done.

### Online and offline

Everything (speech, AI, planning, files, apps) runs locally, so it works with Wi-Fi off. When the
PC *is* connected, web features are added automatically. They open in your normal browser:

| Say | Does |
|---|---|
| "search google for best physics books" · "google weather in chennai" | Google search |
| "play lofi music on youtube" · "search youtube for pendulum experiment" | YouTube search |
| "look up ohms law on wikipedia" | Wikipedia search |
| "open youtube" · "open gmail" · "go to example.com" | open a website |

**Pictures from Google, saved like a person would.** Say *"open google, go to car images, select
the second one and download it"* (or just *"download the second car image"*). It opens Google
Images in your browser, finds the pictures on screen, clicks the one you chose, right-clicks the big
preview → *Save image as*, and saves it in **Downloads** (`car_1.jpg`, `car_2.jpg`, …). It reports
success only once the file is really there. Typed typos such as "seclecct" / "dowanloat" are understood.

**Playing songs and videos.** *"open yt and play a song"*, *"play shape of you"*, *"play a song by
arijit singh"*, *"watch cat videos"*. It opens YouTube, clicks the first video, and confirms the
video page really opened (YouTube may show its own ad first). "yt" means YouTube, and typos such as
"openn" / "plaay" are fixed.

**Drawing in Paint.** *"open paint and draw a house"*. It opens Paint, picks the Pencil, and draws
with the mouse. Shapes: house, car, tree, sun, star, heart, smiley, person, circle, square,
rectangle, triangle, line. Anything else gets an honest "I can't draw that yet".

The header shows **● Online · web features on** or **● Offline · everything local**, and it updates
when Wi-Fi changes. If you're offline, a web step says so instead of failing silently. Set
`[network] mode` in `config.toml` (`auto` / `offline` / `online`), or untick *Use internet features*.
Even online, the assistant process itself never sends your voice, screen or files anywhere; only
the browser goes online, with the URL you approved in the workflow.

The window sits at the right edge of the screen:

| Area | What it does |
|---|---|
| **Workflow** | The numbered steps it plans. While it runs: ○ waiting · ▶ running · ✔ done · ✖ failed. ⚠ marks steps it will ask about again |
| **Is this workflow correct?** | Click **Yes, run it** / **No, cancel**, *or just say it*: the mic opens automatically after the question. You can also type or say a change |
| **Conversation** | Everything you said and everything it said (it also speaks every reply) |
| **Input box / Speak (F2)** | Type a task and press Enter, or press **Speak** (or F2) and say it |

The coloured bar at the top always says what it is doing **right now**, e.g. "▶ Now (step 1 of 2):
Open the Word app", then "✔ Finished" or "✖ Step 2 didn't work: …". You can answer while it is
still talking, and it stops talking. **Stop task** (or Esc, or saying "stop") halts a running task.
Apps are found by name the way you'd say them ("word in my pc", "vlc", "photoshop"). An app counts
as opened once one of its windows is there, matched by program file (e.g. `chrome.exe`) or by
title. That includes an app that was already open. Its window is then brought to the front.
If a step fails, it **asks you** before letting the local AI try another way on its own.
Everything it prints is also saved in `logs\assistant.log`, which is useful when something goes wrong.

**Voice.** It speaks with natural **Kokoro** neural voices, offline. Download them once with
`python scripts\download_models.py --kokoro` (~350 MB). Pick a voice from the *Voice* list at the
bottom of the window. Female voices are listed first, e.g. "Heart - US female" (default), "Emma - UK
female", "Alpha - Indian female", followed by the male voices. Set your favourite permanently with
`kokoro_voice` in `config.toml` (e.g. `af_heart`, `bf_emma`, `hf_alpha`). If Kokoro can't say one
sentence, only that sentence uses the Windows **Zira** (female) voice, and the next one is Kokoro
again. The text next to the list always says which voice is in use.

Options at the bottom: *Keep on top*, *Speak replies*, *Listen for my answers*, *Use internet features*.
Keep the mouse pointer away from the screen corners: a corner is the emergency stop.

**Console mode:**

```powershell
python scripts\make_demo_data.py                 # creates the Physics / lab-report demo
python -m voice_controller                       # press Enter, speak (or type)
python -m voice_controller --text                # type only
python -m voice_controller --dry-run             # plans + logs, touches nothing
python -m voice_controller "open notepad then type hello"   # one-shot typed command
python -m voice_controller --no-confirm          # skip "is this workflow correct?" (not recommended)
```
For hands-free use, set `[activation] mode = "wake_word"` and say *"computer, open my physics folder…"*.

Things you can say: open/launch an app · open *X* folder · find *(yesterday's / latest)* *X* ·
open it · copy the *final/first/2nd* table · paste it into a new message for *name* ·
write a message to *name* saying … · tell *name* that … · let *name* know … · send it · save it ·
click *X* · double click *X* · type … *(and press enter)* · press ctrl plus s · scroll down ·
what's on my screen · close this window. Fillers such as "please", "can you" and "I want to" are fine.
Anything else goes to the local LLM, which writes a full workflow for you to approve. If it can't,
it offers to work it out step by step on screen, and asks before it starts.

Contacts and spoken-name aliases (for STT mistakes such as "are june") are stored in `contacts.json`.
Copy `contacts.example.json` to `contacts.json` and put your own people in it. Add a `"phone"` number
for WhatsApp. `contacts.json` is git-ignored, so your contacts never get pushed.

## Accessibility

Made for people who find the mouse and keyboard hard to use; details in [ACCESSIBILITY.md](ACCESSIBILITY.md).
- **Voice only:** push-to-talk (F2 / Ctrl+Space / Ctrl+Alt+Space) or hands-free wake word; every reply,
  workflow and question is **spoken**, and the status is mirrored in the window title for screen readers.
- **Text size:** Ctrl + / Ctrl - / Ctrl 0, or `--text-scale 1.5` (80-250 %, all text resizes together).
- **High contrast:** follows the Windows contrast theme automatically, or `--high-contrast` (all text 7:1+, WCAG AAA).
  The default colours meet WCAG AA (4.5:1+).
- **Keyboard:** Tab through everything with a visible focus ring; Alt+Y / Alt+N / Alt+S / Alt+E / Alt+T for
  yes / no / speak / send / stop; Esc = no or stop.

```powershell
python -m voice_controller --gui --high-contrast --text-scale 1.4
```

## Tests

```powershell
python -m pytest -q
```
193 tests. They cover the full student scenario end-to-end on a real .docx (dry-run), unpunctuated STT
output, confirmation gates (yes/no), the offline socket guard, accessibility
(`tests/test_accessibility.py`: WCAG contrast of both palettes, high-contrast setting, text scaling on a live Tk
window, keyboard shortcuts and focus ring), the live web demo (`tests/test_site.py`: the browser runs the exact
planner modules of this repo and its example workflows match the current planner), and the game controller's
spoken-command parser (`tests/test_cr_parser.py`, 21 commands incl. "fireball on the enemy center tower").

## Deploy

This is a desktop agent, so it is deployed as a **standalone app** that runs on the user's machine,
not as a server. Three deployments:
- **Live web demo** (GitHub Pages, `docs/`): the planner runs in the browser, nothing to install.
  `python scripts/build_site.py` rebuilds it from the real code.
- **Android app**: `CRVoice.apk` in the [latest release](https://github.com/keishore206/offline-voice-controller/releases/latest).
- **Windows app**: the zip below.

```powershell
.\build.ps1      # -> dist\VoiceController\VoiceController.exe + dist\VoiceController-win64.zip
```
The zip includes the models, config and contacts. Unzip it on any Windows PC and it runs with
Wi-Fi off. Publish the zip as a GitHub Release for judges or users.

## Project layout

```
voice_controller/
  main.py      CLI, wake-word / push-to-talk loop, --doctor, --gui, log file
  gui.py       assistant window: talk/type, workflow checklist, Yes/No, hands-free, Ctrl+Alt+Space,
               language and voice pickers
  browser.py   the assistant browser: click/type/read web pages by name, YouTube play/channel
  memory.py    routines, "do that again", remembered AI plans (memory.json)
  reminders.py timers and reminders (reminders.json), voice + pop-up
  workflow.py  plan -> plain-English steps; reads yes / no / "change X to Y"
  agent.py     plan -> "is this workflow correct?" -> execute, LLM fallback & recovery
  rules.py     deterministic planner (clause splitting, STT-tolerant)
  llm.py       Ollama client (loopback-only), ReAct prompt
  tools.py     every action the assistant can take
  safety.py    spoken-confirmation gate
  screen.py    capture + OCR + fuzzy text finding
  stt.py tts.py privacy.py config.py
scripts/       download_models.py, make_demo_data.py, build_site.py (GitHub Pages demo)
docs/          live web demo: index.html (planner in the browser), cr/ (game demo), llms.txt
games/
  clash-royale/  voice-to-action for Clash Royale: run.bat desktop app (Python), android/ (Java app + AI mode),
                 web/ (demo source), docs/architecture/ (slides), README.md
tests/
```

## Limitations / next steps
- Tables can be extracted from .docx/.xlsx/.csv. For PDFs, the file has to be opened and read with OCR.
- `send_message` sends with Ctrl+Enter (Outlook, Windows Mail, Thunderbird). Other apps need their own shortcut.
- The OCR model only reads Latin script. Adding Hindi or other Indian languages means switching to a
  multilingual Whisper model (`small`) and a different RapidOCR model.
- Android port: Vosk + an on-device LLM (e.g. llama.cpp) + the Accessibility API instead of PyAutoGUI.
