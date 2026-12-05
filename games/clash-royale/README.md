# Voice-to-Action for games: Clash Royale

> Part of the **[Offline Voice-to-Action System Controller](../../README.md)**: the same idea (speak a task → understood offline → executed for you) applied to a fast mobile game. Say **"Giant right bridge, then Musketeer right"** and the controller finds both cards in your hand, waits for elixir and deploys them on your phone. Runs **offline** on a Windows laptop (`run.bat`) or entirely on the phone (Android app).

**Demo video (2:58):** [docs/demo.mp4](docs/demo.mp4). A full Training Camp match played by voice only, with 27 of 27 commands deployed, a median reaction of 179 ms and zero screen touches.

**⬇ [Download the Android app (APK)](https://github.com/keishore206/offline-voice-controller/releases/latest/download/CRVoice.apk)** · **Try it in the browser: [keishore206.github.io/offline-voice-controller/cr](https://keishore206.github.io/offline-voice-controller/cr/)**. The start page asks who you are:

| | Page | How to test |
|---|---|---|
| 🧑 **Human** | [arena](https://keishore206.github.io/offline-voice-controller/cr/arena.html) | Open it on a laptop and **scan the QR code with your phone**. The phone becomes the microphone on **any network** (different Wi-Fi or mobile data). The laptop mic (Chrome / Edge) and a typed box also work. |
| 🤖 **AI agent** | [agent test page](https://keishore206.github.io/offline-voice-controller/cr/agent.html) | No microphone: send the text a player would say and get JSON back. Example: [`agent.html?selftest=1&cmd=fireball on the enemy center tower`](https://keishore206.github.io/offline-voice-controller/cr/agent.html?selftest=1&cmd=fireball%20on%20the%20enemy%20center%20tower). [llms.txt](https://keishore206.github.io/offline-voice-controller/cr/llms.txt) describes every page. |

Architecture slides: [run.bat desktop](docs/architecture/arch_1_run_bat_desktop.png) · [Android app](docs/architecture/arch_2_android_app.png) · [AI mode](docs/architecture/arch_3_ai_mode.png).

## Phone app (`android/`): no laptop needed

**[⬇ Download the Android app (CRVoice.apk, 58 MB)](https://github.com/keishore206/offline-voice-controller/releases/latest/download/CRVoice.apk)** · [release notes](https://github.com/keishore206/offline-voice-controller/releases/latest) · Android 8+, includes the offline speech model.

The whole controller runs **on the phone**: you speak, the card is dragged from your hand to the spot, and a **neon border glows around the screen** while you talk and flashes when the card lands.
```
phone mic ─► Vosk offline speech (grammar = your deck's words + places) ─► same command parser (Java port)
screen capture (540 px, ~6 fps) ─► hand cards (template matching) + elixir (pixel colour)
Accessibility service ─► drag the card from its slot to the spot  +  glowing border overlay on top of the game
```
| Glow | When |
|---|---|
| Cyan / violet border with a light running around the edge | you are speaking (follows your voice) |
| Bright flash, a ring sweeping inward, a ripple where the card landed | card deployed (with the reaction time) |
| Amber pulse | waiting for elixir |
| Red flash | not understood / card not in hand |

- **Build:** `python android/prepare_assets.py` (copies your calibration + learned cards, downloads the 40 MB speech model), then build `android/` with Android Studio or `gradle assembleDebug`. Output: `android/app/build/outputs/apk/debug/app-debug.apk`.
- **Install:** `android\install.bat` with the phone on USB, or copy the APK to the phone and open it.
- **On the phone:** 1) Accessibility → *CR Voice controller* → ON (Android 13+: App info → ⋮ → *Allow restricted settings* first), 2) allow the microphone, 3) **START** → allow screen recording (*Entire screen*). The app then opens Clash Royale. Say "giant right bridge".
- Tests on the laptop: the Java parser matches `parser.py` on 40/40 phrases (and `web/parser.js` on 35/35); the Java hand reader matches the Python one on 8 real battle screenshots (scores 0.96 to 0.99, ~40 ms per frame); the grammar recognizer got 15/15 spoken commands right.
- New deck: in the app, type the 4 cards in your hand and press **LEARN** during a battle.

## Web demo (`web/`)
The same command-center UI and the same command parser, running in a browser with a **simulated arena** in place of the phone (no game assets). Tap **"Tap to talk"** and say a command (Chrome or Edge), type one, press **▶ Auto demo**, or scan the **QR code** to talk from a phone.
- Pages: `index.html` (Human / AI agent start page), `arena.html` (the arena + QR code), `mic.html` (phone mic), `agent.html` (agent test page with a 21-command self-test, a URL API and `window.CRVoice`), `llms.txt`.
- **Phone mic over any network:** `web/relay.js` sends only the recognised text (never audio) through a public HTTPS pub/sub topic ([ntfy.sh](https://ntfy.sh), one random 6-letter room per laptop tab). The phone and the laptop need no shared Wi-Fi, and the static site needs no server. Measured round trip, phone command to arena result and back: about 0.5 to 1.2 s.
- `web/parser.js` is a line-for-line port of `parser.py`; `web/cards.js` and `web/arena.html` are generated from `cards.py` and `ui/neon.html` by `python web/build.py`, so the web and desktop versions stay in sync.
- `web/sim.js` simulates the hand (4 cards + next), elixir (2× speed), deploys, tower damage and card cycling, and drives the UI through the same API the desktop app uses. `CRSim.run(text)` returns the result of one command (used by the phone relay and the agent page).
- "Enemy" commands: *enemy / their / opponent / attack* aim at the enemy side. A spell at the enemy centre or middle hits the enemy king tower ("fireball on the enemy center tower", "arrows to enemy middle"), and "fireball enemy left" hits the left princess tower. The rule is the same in `parser.py`, `web/parser.js` and the phone app.
- Browser speech recognition is used here; the desktop app's recognizer and AI noise filter run fully offline.
- Hosting: `python web/build.py` builds the site; the repository's `docs/cr/` folder is a copy of `web/` served by GitHub Pages (`scripts/build_site.py` keeps it in sync).

## How it works
```
Mic ─► Offline speech recognizer (Windows SAPI, strict grammar: your 8 deck cards × arena spots)
          │  "giant right bridge then musketeer right"
          ▼
     Command parser (rules + fuzzy match) ─► [(giant, right bridge), (musketeer, right)]
          │
          ▼
     Executor ◄── Vision thread (25 fps): hand cards via OpenCV template matching, elixir via pixel colour
          │        • finds which slot holds the card
          │        • waits for enough elixir, then fires
          ▼
     Tap card slot ─► tap arena point   (mouse click through the scrcpy mirror)
          │          └─ verify on screen (card left slot / elixir dropped), else retry with an ADB swipe over USB
          ▼
     Neon command center: phone mirror in a glowing frame, heard text, parsed action, elixir, hand,
     result + reaction time, and an animated AI sphere that reacts to your voice
```

![Neon AI command center](docs/neon_ui.png)

The UI (`neon_ui.py` + `ui/neon.html`, shown with pywebview / Edge WebView2) docks the scrcpy mirror inside the left frame. The sphere is drawn live on a canvas and changes with the controller's state:

| State | When | Sphere |
|---|---|---|
| Standby | no battle on screen | calm, dim purple-blue, slow |
| Idle | in battle, quiet | slow rotation, gentle pulse |
| Listening | mic level / partial speech | expands, side waveforms follow your voice |
| Processing | command parsed, waiting to fire | fast swirl, brighter magenta particles |
| Executing | card deployed | bright pulse, cyan flash and shockwave; the card's hand tile flashes |

`run.bat --classic` opens the old compact tkinter panel instead.

### AI noise filter (noisy rooms)
```
mic 16 kHz ─► DTLN neural noise suppression ─► Silero VAD voice gate ─► auto gain ─► recognizer
             (2 small LSTM nets, 8 ms hops)     (speech / no speech)    (steady level)
```
`denoise.py` runs both models with onnxruntime on the CPU (about 2.3 ms per 8 ms of audio) and streams the cleaned audio into the recognizer. Between commands the recognizer gets near-silence, so it detects the end of a command right away instead of waiting for the noise to stop. The UI chip shows how many dB of room noise are removed. Turn it off with `run.bat --no-denoise`.

Offline test (`tests/noise_eval.py`): 19 spoken commands mixed with background noise, correct commands:

| Condition | Raw mic | AI filter |
|---|---|---|
| Quiet room | 19/19 | 19/19 |
| People talking, 10 / 5 / 0 dB | 10 / 6 / 3 | **16 / 9 / 5** |
| Fan + hum, 10 / 5 / 0 dB | 18 / 7 / 1 | **17 / 17 / 17** |
| **Total** | **48 %** | **75 %** |

Live streaming test (`tests/stream_latency.py`, end of speech → result): quiet 580 ms raw vs 647 ms filtered; with a fan at 5 dB the raw mic got 0 of 10 (the noise kept every command open) and the filter got 9 of 10 at 697 ms. Models: DTLN (Westhausen & Meyer, MIT) and Silero VAD (MIT), see `models/README.md`.

| Part | Tech |
|---|---|
| Phone mirror + touch | [scrcpy](https://github.com/Genymobile/scrcpy) over USB, with ADB swipe as a fallback |
| Speech | Windows offline recognizer (System.Speech) with a constrained grammar. Noise handling: low-confidence acceptance for full commands, a stalled-partial fallback, and a "too noisy" warning |
| Hand detection | OpenCV template matching against your 8 learned cards |
| Elixir | Pixel-colour sampling along the elixir bar (<1 ms) |
| Positions | Calibrated from the bridges, towers and king, so it works on any phone resolution |

## Setup (Windows, one time)
1. Install Python 3.10+ (tick "Add to PATH"), turn on **USB debugging** on the phone and plug it in.
2. Run `setup.bat`. It downloads scrcpy/adb into `tools/`, installs the Python packages and checks everything.
3. Start a **Training Camp** match in Clash Royale.
4. `run.bat cal`: click the 11 points shown (hand cards, elixir bar, bridges, towers).
5. `run.bat learn`: name the 4 cards in your hand. Play a few, then repeat until all 8 are learned.
6. `run.bat test`: check that the hand and elixir are read correctly.

## Play
Run `run.bat`, then speak a **card + place**:

| Say | Does |
|---|---|
| "knight left bridge", "archers in the center" | Troop at that spot |
| "drop the giant on the right bridge then musketeer right" | Two chained actions |
| "fireball enemy right tower", "arrows enemy king" | Spells on the enemy side |
| "musketeer behind the king", "knight back left" | Defensive placements |
| "card two middle" | Plays whatever is in slot 2 |
| "same again" / "cycle" / "cancel" | Repeat / cheapest troop at the back / clear the queue |

Places: left/right bridge, middle/center, left, right, left/right tower, behind king, back left/right, front of king, enemy left/right tower, enemy king, enemy left/right/middle.

No mic? Type the same command in the box at the bottom right. `run.bat --adb` taps over USB only. Every voice event and result is logged to `voice_log.txt`.

**Phone as the microphone:** the window shows a QR code (📱 Phone mic). Scan it with any phone, on any network; the phone page opens on the hosted site, you tap the mic and speak, and the command is played on the game phone exactly like a spoken one. The result comes back to the phone. Only the recognised text travels (through the same relay as the web demo), never audio. The window uses the same "Clash of Commits" theme as the web demo (`web/theme.css`, `web/arena-theme.css`).

### Wireless (no cable)
Laptop and phone on the same Wi-Fi, then on the phone: **Developer options → Wireless debugging → ON**.
- `run.bat pair`: finds the phone (or switches a USB-connected phone to Wi-Fi), pairs it with the 6-digit code if needed, and saves it to `device.json`.
- `run.bat wifi`: reconnects to the saved phone and starts the controller. The mirror uses a lighter stream (1024 px, 4 Mbit/s) to keep latency low.
- `run.bat usb`: back to the cable.

> Use it in **Training Camp or friendly battles only**, never in ranked play.

## Demo video tools (`video/`)
The demo was recorded with these scripts. A coach picks each move, **Kokoro TTS** (female voice `af_sarah`) speaks it, the same offline recognizer hears that audio, and the normal controller deploys the card.
- `powershell -File video\get_assets.ps1` downloads the Kokoro model and caption fonts, then `pip install kokoro-onnx soundfile` (ffmpeg needs to be on PATH).
- `python video\test_kokoro_asr.py` checks that the recognizer understands every coach line.
- With the Training Camp dialog open: `python video\demo_record.py` minimizes all windows, records the screen with ffmpeg, clicks OK and plays the match.
- `python video\make_video.py` adds the intro/outro cards, word-by-word captions and Kokoro audio, trimmed to under 3 minutes.

## Credits
scrcpy (Apache-2.0) · Android platform-tools/adb · OpenCV · Microsoft System.Speech · mss · RapidFuzz · NumPy · Kokoro-82M / kokoro-onnx · Poppins & Bebas Neue fonts (OFL).
Clash Royale © Supercell. This is a fan project, not affiliated with or endorsed by Supercell. The card images in `cards/` are small templates captured from our own screen and used only for matching.
