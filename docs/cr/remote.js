/*
 * Laptop side of the QR remote. Shows a QR code for mic.html?room=CODE; any phone that scans it - on any network -
 * speaks commands, and gets the result back (relay.js). Two backends:
 *   web demo     -> window.CRSim  (web/sim.js: simulated arena)
 *   desktop app  -> window.CRDesk (ui/neon.html: the real controller that plays the card on the phone)
 * The desktop app opens the page from disk, so its QR code points at the hosted phone page.
 */
"use strict";
(function () {
  const HOSTED = "https://keishore206.github.io/offline-voice-controller/cr/";
  const Q = new URLSearchParams(location.search);
  if (Q.has("embed") || !window.CRRelay) return;
  if (document.readyState !== "complete") { addEventListener("load", start); return; }
  start();
  function start() {
  const backend = () => window.CRSim || window.CRDesk || null;
  if (!backend()) return;
  const $ = (s, el = document) => el.querySelector(s);
  let room = CRRelay.clean(Q.get("room")) || CRRelay.clean(window.CR_ROOM);   // CR_ROOM: desktop app (ui/phone_room.js)
  if (!room) { try { room = CRRelay.clean(sessionStorage.getItem("crv-room")); } catch (e) { } }
  if (!room) room = CRRelay.newRoom();
  try { sessionStorage.setItem("crv-room", room); } catch (e) { }
  const me = "laptop-" + CRRelay.uid();
  const micUrl = new URL("mic.html?room=" + room, location.protocol === "file:" ? HOSTED : location.href).href;
  const phones = new Map();                      // phone id -> last seen
  let net = "connecting";

  const st = document.createElement("style");
  st.textContent = `
    #qrp{position:fixed;right:10px;top:58px;z-index:20;width:184px;padding:10px 10px 9px;border-radius:16px;
      background:linear-gradient(180deg,#fffbe9,#f8e6b8);border:3px solid #2b2119;box-shadow:0 5px 0 #2b2119,0 14px 24px rgba(90,60,20,.3);
      color:#2b2119;font:700 13px/1.35 Nunito,"Segoe UI",system-ui,sans-serif;text-align:center}
    #qrp.hide{display:none}
    #qrp h2{margin:-2px -2px 8px;padding:5px 8px;border-radius:10px;background:linear-gradient(180deg,#e85a45,#d23b2f 55%,#8e1d16);
      border:2.5px solid #2b2119;font:400 13px "Lilita One","Arial Black",sans-serif;letter-spacing:.08em;color:#fff;
      text-shadow:0 2px 0 rgba(0,0,0,.35);display:flex;justify-content:space-between;align-items:center}
    #qrp h2 button{background:none;border:0;color:#fff;cursor:pointer;font-size:14px;padding:0 2px}
    #qrp .qr{display:block;background:#fff;border:3px solid #2b2119;border-radius:10px;padding:6px;line-height:0}
    #qrp .qr svg{width:100%;height:auto}
    #qrp .tip{margin:8px 0 4px;font-size:.92em;color:#5a4632}
    #qrp .code{font:400 1.55em/1.2 "Lilita One","Arial Black",sans-serif;letter-spacing:.1em;color:#d23b2f}
    #qrp .st{margin-top:6px;font-size:12px;display:flex;gap:6px;justify-content:center;align-items:center}
    #qrp .st i{width:9px;height:9px;border-radius:50%;background:#e8961c;border:1.5px solid #2b2119}
    #qrp.on .st i{background:#4aa63f}
    #qrp.flash{animation:qrf .9s ease-out}
    @keyframes qrf{0%{transform:scale(1)}30%{transform:scale(1.05);box-shadow:0 5px 0 #2b2119,0 0 0 8px rgba(74,166,63,.6)}100%{transform:scale(1)}}
    #qrp a.lnk{display:block;margin-top:4px;font-size:10.5px;color:#8e1d16;word-break:break-all;text-decoration:none}`;
  document.head.appendChild(st);

  const p = document.createElement("div");
  p.id = "qrp";
  p.setAttribute("role", "complementary");
  p.setAttribute("aria-labelledby", "qrph");
  p.innerHTML = `<h2><span id="qrph"><span aria-hidden="true">📱</span> PHONE MIC</span><button type="button" aria-label="Hide the phone mic panel" title="Hide (the 📱 button brings it back)">✕</button></h2>
    <a class="qr" href="${micUrl}" target="_blank" rel="noopener" aria-label="QR code: open the phone mic page for room ${room}" title="Open the phone page"></a>
    <div class="tip">Scan with your phone camera<br>works on <b>any</b> Wi-Fi or mobile data</div>
    <div>room <span class="code">${room}</span></div>
    <div class="st" role="status" aria-live="polite"><i aria-hidden="true"></i><span>connecting…</span></div>
    <a class="lnk" href="${micUrl}" target="_blank" rel="noopener">${micUrl.replace(/^https?:\/\//, "")}</a>`;
  document.body.appendChild(p);
  try {
    const qr = qrcode(0, "M"); qr.addData(micUrl); qr.make();
    $(".qr", p).innerHTML = qr.createSvgTag({ cellSize: 4, margin: 0, scalable: true, alt: "QR code: " + micUrl });
  } catch (e) { $(".qr", p).textContent = "open " + micUrl; $(".qr", p).style.lineHeight = "1.3"; }

  // 📱 toggle in the window bar
  const tog = document.createElement("button");
  tog.className = "wb"; tog.type = "button"; tog.textContent = "📱 Phone mic"; tog.title = "Use your phone as the microphone (QR code)";
  tog.setAttribute("aria-controls", "qrp");
  const show = on => {
    p.classList.toggle("hide", !on); tog.setAttribute("aria-expanded", on ? "true" : "false");
    try { localStorage.setItem("crv-qr", on ? "1" : "0"); } catch (e) { }
  };
  tog.onclick = () => show(p.classList.contains("hide"));
  $("h2 button", p).onclick = () => show(false);
  let pref = "1"; try { pref = localStorage.getItem("crv-qr") || "1"; } catch (e) { }
  show(pref === "1");
  const addTog = () => { const w = document.getElementById("win"); if (w && !w.contains(tog)) w.prepend(tog); else if (!w) setTimeout(addTog, 300); };
  addTog();
  // fit the panel into the free strip right of the command panel (the neon layout scales with the window)
  function place() {
    const pan = document.getElementById("panel");
    const free = pan ? innerWidth - pan.getBoundingClientRect().right - 22 : 184;
    const w = Math.max(132, Math.min(184, free));
    p.style.width = w + "px";
    p.style.fontSize = w < 160 ? "11.5px" : "";
    const win = document.getElementById("win");
    p.style.top = Math.round((win ? win.getBoundingClientRect().bottom : 40) + 12) + "px";
  }
  addEventListener("resize", () => setTimeout(place, 200));
  setTimeout(place, 300); setTimeout(place, 1500);

  function paint() {
    const now = Date.now();
    for (const [k, t] of phones) if (now - t > 10 * 60e3) phones.delete(k);
    const n = phones.size;
    p.classList.toggle("on", n > 0);
    $(".st span", p).textContent = n ? `${n} phone${n > 1 ? "s" : ""} connected` : net === "online" ? "waiting for a phone…" : net + "…";
    tog.textContent = n ? `📱 Phone mic · ${n}` : "📱 Phone mic";
  }
  const flash = () => { p.classList.remove("flash"); void p.offsetWidth; p.classList.add("flash"); };
  const brief = s => ({ hand: s.hand, next: s.next, elixir: s.elixir, enemy: s.towers ? s.towers.enemy : null, crowns: s.crowns });

  const relay = CRRelay.connect(room, me, async m => {
    if (!m.from || !/^phone-/.test(m.from)) return;
    const B = backend();
    const seenBefore = phones.has(m.from);
    phones.set(m.from, Date.now()); paint();
    if (m.t === "join" || m.t === "ping") {
      if (!seenBefore) { B.log("📱 phone connected (room " + room + ")"); flash(); }
      const s = B.state();
      relay.send(Object.assign({ t: "hello", to: m.from, deck: s.deck }, brief(s)));
    } else if (m.t === "cmd" && m.text) {
      flash();
      const r = await B.run(String(m.text).slice(0, 200), "📱 phone");
      relay.send(Object.assign({
        t: "res", to: m.from, cid: m.cid, command: r.command, understood: r.understood, ok: r.ok,
        results: r.results.map(x => ({ action: x.action, status: x.status, deployed: x.deployed })),
      }, brief(r.state || B.state())));
    }
  }, s => { net = s; paint(); });
  paint();
  window.CRRemote = { room, micUrl, relay };
  }
})();
