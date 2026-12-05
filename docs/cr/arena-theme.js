/* Web arena only: Clash of Commits theme. A gold crest replaces the neon orb (same spot, above the caption) and
   reacts to the UI state: listening (waves), processing (fast spin), deployed (pop, green), waiting (blue), error (shake). */
"use strict";
(function () {
  document.body.classList.add("coc-bg");
  const COL = { ready: "#ffc23a", listen: "#ffc23a", proc: "#ffc23a", done: "#4aa63f", wait: "#2f6fd6", err: "#d23b2f", standby: "#9a9184" };
  const crest = document.createElement("div");
  crest.id = "crest";
  crest.setAttribute("aria-hidden", "true");                 // decoration: the state is announced by #status
  const teeth = Array.from({ length: 16 }, (_, i) => {
    const a = i / 16 * Math.PI * 2, x = 100 + Math.cos(a) * 86, y = 100 + Math.sin(a) * 86;
    return `<rect x="${x - 7}" y="${y - 7}" width="14" height="14" rx="3" transform="rotate(${a * 180 / Math.PI + 45} ${x} ${y})" fill="#e8961c" stroke="#2b2119" stroke-width="3.5"/>`;
  }).join("");
  crest.innerHTML = `<svg viewBox="0 0 200 200" aria-hidden="true">
    <circle class="wave"    cx="100" cy="100" r="88" fill="none" stroke="#e8961c" stroke-width="6"/>
    <circle class="wave w2" cx="100" cy="100" r="88" fill="none" stroke="#e8961c" stroke-width="6"/>
    <circle class="wave w3" cx="100" cy="100" r="88" fill="none" stroke="#e8961c" stroke-width="6"/>
    <g class="spin">${teeth}</g>
    <g class="medal">
      <circle cx="100" cy="100" r="78" fill="#2b2119"/>
      <circle class="rim" cx="100" cy="100" r="72" fill="#ffc23a"/>
      <circle cx="100" cy="100" r="58" fill="#fff6dc" stroke="#2b2119" stroke-width="5"/>
      <rect x="86" y="58" width="28" height="48" rx="14" fill="#d23b2f" stroke="#2b2119" stroke-width="5"/>
      <path d="M72 96 a28 28 0 0 0 56 0 M100 124 v14 M86 140 h28" fill="none" stroke="#2b2119" stroke-width="6" stroke-linecap="round"/>
      <path d="M93 66 v18" stroke="#fff" stroke-width="5" stroke-linecap="round" opacity=".6"/>
    </g></svg>`;
  document.body.appendChild(crest);

  function place() {
    const cap = document.getElementById("cap"), panel = document.getElementById("panel");
    if (!cap || !panel) return;
    const c = cap.getBoundingClientRect(), p = panel.getBoundingClientRect();
    const room = c.top - p.bottom - 18;                      // space between the command panel and the caption
    const s = Math.max(90, Math.min(260, room, p.width * .42));
    Object.assign(crest.style, { left: (c.left + c.width / 2) + "px", top: (c.top - 8) + "px", width: s + "px", height: s + "px" });
  }
  setInterval(place, 500); addEventListener("resize", () => setTimeout(place, 150)); setTimeout(place, 100);

  // follow the UI state: #badge carries data-k = "<kind><label>"
  const badge = document.getElementById("badge");
  let last = "";
  function sync() {
    const m = /^(ready|listen|proc|done|wait|err|standby)/.exec((badge && badge.dataset.k) || "");
    const kind = m ? m[1] : "ready";
    if (kind === last) return;
    last = kind;
    crest.className = kind;
    crest.querySelector(".rim").setAttribute("fill", COL[kind]);
  }
  if (badge) new MutationObserver(sync).observe(badge, { attributes: true, attributeFilter: ["data-k"] });
  sync();
})();
