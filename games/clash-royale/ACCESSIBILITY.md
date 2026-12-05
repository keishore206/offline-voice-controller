# Accessibility

CR Voice exists to make a fast touch game playable **without touching the screen**: every action can be done by
voice, by keyboard, or by large tap targets. This page lists what is supported and how it is tested.

## Ways to play
| Need | How |
|---|---|
| Can't or don't want to touch the phone | Speak: "giant right bridge", "fireball on the enemy center tower". The phone app and the desktop app run speech **offline**. |
| No microphone / noisy room / speech not recognised | Type the same command (every page has a labelled command box), or tap **card → place** buttons on the phone mic page. |
| Speech recognizer mishears ("Jayant height") | The web parser snaps what was heard to the closest valid *card + place* command by sound, and shows **"understood as …"** before anything is played. A command without a place is never guessed - you are asked for the place. |
| Can't see the screen well | Results are announced through ARIA live regions ("Heard", "Deployed", "Not in hand"). The phone also **vibrates** on success / error. |
| Keyboard only | Everything is reachable with Tab; visible focus ring; **Skip to …** link on every page; **M** toggles the laptop microphone; Space / Enter work on the microphone and "wait for elixir" switches. |
| Motion sensitivity | `prefers-reduced-motion` turns off the pulsing glow, crest and ring animations. |
| High-contrast / forced colours | Buttons, chips, panels and inputs keep a solid outline in Windows High Contrast (`forced-colors`). |

## Web pages (index, arena, phone mic, agent test page)
- Landmarks on every page (`header`, `main`, `nav`, `aside`, `footer`), one `h1`, headings in order.
- All controls have accessible names: the microphone button (`aria-pressed` while listening), the hands-free
  switch (`role="switch"`, `aria-checked`), card buttons (`aria-pressed`, "Giant, 5 elixir"), the QR panel and its
  close button, the window buttons.
- Form fields have labels; tables have captions and column headers.
- Live regions: heard text, "understood as", status pill, result feed (`role="log"`), laptop connection state,
  agent-page summary.
- Canvases and decorative SVG are hidden from screen readers; the arena has a text description.
- Text contrast meets **WCAG 2.2 AA** (4.5:1): dark ink on gold buttons, white only on dark blue / red / green /
  stone buttons, darker placeholder text.
- `lang="en"`, responsive down to 320 px, touch targets of at least 44 px on the phone page.

**Automated check:** [axe-core](https://github.com/dequelabs/axe-core) 4.10 with the `wcag2a`, `wcag2aa`, `wcag21a`,
`wcag21aa`, `wcag22aa` and `best-practice` rules reports **0 violations** on the start page, the arena, the phone mic
page (with and without a room code) and the agent page.

## Phone app (Android)
- Setup screen: large buttons with text labels and state ("✓ Accessibility is ON"), dark ink text on parchment.
- The glowing border shows what is happening without reading text, and a status banner shows the words that were
  heard and what was played.
- The accessibility service is used only to perform the card drag after a voice command and to draw the border; it
  reads no window content (`canRetrieveWindowContent="false"`).

## Known limits
- Browser speech recognition (web demo, phone mic page) needs Chrome / Edge / Safari and an internet connection on
  that device; typing and the tap buttons work everywhere.
- The live phone mirror in the desktop app is a video of the game and cannot be read by a screen reader; the hand,
  elixir and every result are shown as text next to it.

Found a barrier? Please open an issue.
