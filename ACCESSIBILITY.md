# Accessibility

The assistant is built for people who find the mouse and keyboard hard to use: you can do every task **by voice**,
hear every answer **spoken back**, and nothing runs until you approve it. This page lists what the window supports
and how it is tested.

## Ways to use it
| Need | Supported |
|---|---|
| Can't use a mouse or keyboard | Push-to-talk (**F2**, **Ctrl+Space** or the global hotkey **Ctrl+Alt+Space**) or **hands-free** with a wake word ("Computer, ..."). Answers ("yes / no / change ...") are also spoken. |
| Blind or low vision | Every reply, every workflow and every confirmation question is **read aloud** (offline TTS, choice of voices, adjustable speed). The current status is also kept in the **window title**, which screen readers (NVDA, JAWS, Narrator) announce. |
| Low vision | **Text size**: **Ctrl +** / **Ctrl -** / **Ctrl 0**, or `--text-scale 1.5`, or `text_scale` in `config.toml` (80 % to 250 %, every font in the window changes together). |
| Needs strong contrast | **High-contrast mode** (black / white, all text at least 7:1, WCAG AAA): follows the Windows *Contrast themes* setting automatically, or `--high-contrast`, or `high_contrast = true`. |
| Keyboard only | Every control is reachable with **Tab**, with a visible 2 px focus ring. **Alt+Y** yes · **Alt+N** no · **Alt+S** speak · **Alt+E** send · **Alt+T** stop task (the letters are underlined) · **Esc** = no / stop. |
| Speaks Tamil or Hindi | Pick "I speak: Tamil / Hindi / Any language"; the request is understood and translated offline. |
| Needs time / makes mistakes | Nothing happens before "Is this workflow correct?" is answered; risky actions (send, delete, pay ...) are asked a second time; "no", "wait" or silence cancels; moving the mouse into a screen corner stops any movement. |

## Colour contrast (WCAG 2.2)
- Default colours: every text / background pair is **at least 4.5:1** (level AA). The grey hint text was 4.47:1
  and was darkened to 6.98:1.
- High-contrast colours: every pair is **at least 7:1** (level AAA); status banners 10:1 to 21:1.
- Borders and the focus ring are at least 3:1 against the window (WCAG 1.4.11).
- Colour is never the only signal: workflow steps also show a symbol (○ ▶ ✔ ✖) and every state is written out.

## How it is tested
`tests/test_accessibility.py` (33 tests, part of the normal `pytest` run) checks:
- the contrast of every text colour of both palettes and of the status banners, with the WCAG formula;
- borders and focus ring at 3:1 or more;
- the high-contrast setting (true / false / "auto" following Windows);
- text scaling: limits, minimum sizes, and that **Ctrl +** really resizes every font of a live Tk window;
- that `gui.py` contains no hard-coded font (so zoom reaches all text), that every main button has an underlined
  Alt shortcut, that the zoom / answer keys are bound, the focus ring is styled and the status goes to the title.

## Web demo and game controller
- The live demo ([docs/index.html](docs/index.html)) and the Clash Royale pages ([docs/cr/](docs/cr)) use landmarks,
  one `h1`, a skip link, labelled inputs, live regions for the workflow and results, visible focus, WCAG AA text
  contrast and `prefers-reduced-motion`. **axe-core 4.10** (WCAG 2.0 / 2.1 / 2.2 A + AA + best practices) reports
  **0 violations** on all 6 pages (demo on desktop and phone, game start page, arena, phone mic, agent page).
- Every page works without a microphone (typed tasks, tap buttons) and without a mouse (keyboard, `M` toggles the
  mic in the arena). Details for the game controller: [games/clash-royale/ACCESSIBILITY.md](games/clash-royale/ACCESSIBILITY.md).

## Known limits
- Tk widgets expose little to screen readers. The assistant works around it by speaking everything itself and by
  putting the status in the window title; a full UI Automation provider is not implemented.
- The global hotkey cannot be used if another program already took it (the window says so and F2 still works).

Found a barrier? Please open an issue.
