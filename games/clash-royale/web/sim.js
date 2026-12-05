/*
 * Web demo backend: stands in for the desktop app's Python API (neon_ui.Api) so the same neon UI runs in a browser.
 *   voice   : browser speech recognition (Chrome / Edge) - interim words show live, final text is parsed
 *   parser  : parser.js (port of parser.py)  ->  actions
 *   arena   : a simulated training arena drawn where the phone mirror sits on the desktop
 * The desktop app reads a real phone screen and taps it; here elixir, hand and deploys are simulated.
 */
"use strict";
(function () {
  const P = () => window.CRParser;
  const GITHUB = "https://github.com/keishore206/offline-voice-controller/tree/main/games/clash-royale";
  const DECK = ["giant", "musketeer", "archers", "knight", "mini pekka", "fireball", "arrows", "minions"];
  const DEV = [1080, 2340];
  const now = () => performance.now();
  const title = s => s.replace(/\b\w/g, c => c.toUpperCase());
  const $ = id => document.getElementById(id);

  /* ---------------- game state ---------------- */
  const ev = [];
  const subs = new Set();                    // CRSim.run() listeners: every event also goes to them
  const pushEv = ev.push.bind(ev);
  ev.push = (...es) => { for (const e of es) for (const f of subs) { try { f(e); } catch (x) { } } return pushEv(...es); };
  let curRid = null;                         // id of the CRSim.run() call whose command is being executed
  let el = 5, wait = true, hand = [], queue = [], lastPlay = null, pending = null, micLvl = 0, renderMs = 0;
  const lats = [];
  function shuffle(a) { for (let i = a.length - 1; i > 0; i--) { const j = Math.random() * (i + 1) | 0; [a[i], a[j]] = [a[j], a[i]]; } return a; }
  function newDeck() { const d = shuffle(DECK.slice()); hand = d.slice(0, 4); queue = d.slice(4); }
  newDeck();

  /* ---------------- commands ---------------- */
  function send(text, tHeard) {
    const t0 = tHeard || now();
    const a0 = now(), acts = P().parse(text, DECK), pms = (now() - a0).toFixed(1);
    ev.push({ t: "heard", text, desc: P().describe(acts), pms, ok: acts.length > 0 });
    for (const a of acts) run(a, t0);
  }
  function run(a, t0) {
    if (a.kind === "cancel") {
      if (pending) { ev.push({ t: "act", label: `${pending.card} -> ${pending.pos}`, status: "skipped" }); pending = null; }
      ev.push({ t: "log", text: "cancelled" });
      return;
    }
    if (a.kind === "repeat") { if (lastPlay) run(Object.assign({}, lastPlay), t0); return; }
    if (a.kind === "cycle") {
      const c = hand.slice().sort((x, y) => P().cost(x) - P().cost(y))[0];
      return run({ kind: "play", card: c, pos: "behind king" }, t0);
    }
    const card = a.card || hand[a.slot];
    const label = `${card || "card " + (a.slot + 1)} -> ${a.pos}`;
    if (!card || !hand.includes(card)) { ev.push({ t: "act", label, status: "NOT IN HAND", slot: -1, rid: curRid, card, pos: a.pos }); return; }
    if (pending) ev.push({ t: "act", label: `${pending.card} -> ${pending.pos}`, status: "skipped", rid: pending.rid, card: pending.card, pos: pending.pos });
    pending = { card, pos: a.pos, t0, label, rid: curRid };
    lastPlay = { kind: "play", card, pos: a.pos };
    tryDeploy();
  }
  function tryDeploy() {
    if (!pending) return;
    const cost = P().cost(pending.card);
    const i = hand.indexOf(pending.card);
    const P0 = { rid: pending.rid, card: pending.card, pos: pending.pos };
    if (i < 0) { ev.push(Object.assign({ t: "act", label: pending.label, status: "NOT IN HAND", slot: -1 }, P0)); pending = null; return; }
    if (el + 1e-6 < cost) {
      if (!wait) { ev.push(Object.assign({ t: "act", label: pending.label, status: "not enough elixir", slot: -1 }, P0)); ev.push({ t: "log", text: "not enough elixir (wait for elixir is off)" }); pending = null; return; }
      if (!pending.waiting) { pending.waiting = true; }
      const k = `${Math.floor(el)}/${cost}`;
      if (pending.k !== k) { pending.k = k; ev.push(Object.assign({ t: "act", label: pending.label, status: `waiting elixir ${k}` }, P0)); }
      return;
    }
    el -= cost;
    const ms = Math.max(1, Math.round(now() - pending.t0));
    const at = spawn(pending.card, pending.pos);
    hand[i] = queue.shift(); queue.push(pending.card);
    lats.push(ms);
    ev.push(Object.assign({ t: "act", label: pending.label, status: `DEPLOYED  slot ${i + 1}  ${ms} ms (sim)`, slot: i, ms,
      at: at.map(v => +v.toFixed(3)), spell: P().ctype(pending.card) === "S" }, P0));
    pending = null;
  }

  /* ---------------- arena (normalised to the phone screen: x 0..1, y 0..1) ---------------- */
  const CAL = { lb: [.235, .425], rb: [.765, .425], K: [.5, .735], LT: [.235, .635], RT: [.765, .635] };
  function point(key, card) {           // same rules as vision.Vision.point on the real phone
    const { lb, rb, K, LT, RT } = CAL;
    const river = (lb[1] + rb[1]) / 2, tower = (LT[1] + RT[1]) / 2, span = tower - river;
    const cx = K[0], lx = (LT[0] + lb[0]) / 2, rx = (RT[0] + rb[0]) / 2, mirror = y => 2 * river - y;
    const spell = card != null && P().canGoAnywhere(card);
    const T = {
      "left bridge": [lb[0], spell ? river : river + .27 * span], "right bridge": [rb[0], spell ? river : river + .27 * span],
      "middle": [cx, river + .45 * span], "left": [lx, river + .55 * span], "right": [rx, river + .55 * span],
      "left tower": [lx, tower - .28 * span], "right tower": [rx, tower - .28 * span],
      "behind left tower": [lx, tower + .3 * span], "behind right tower": [rx, tower + .3 * span],
      "back left": [lx + .35 * (cx - lx), K[1]], "back right": [rx + .35 * (cx - rx), K[1]],
      "behind king": [cx, K[1] + .38 * span], "front king": [cx, K[1] - .35 * span], "king": [cx, K[1]],
      "enemy left tower": [lx, mirror(tower)], "enemy right tower": [rx, mirror(tower)], "enemy king": [cx, mirror(K[1])],
      "enemy left": [lx, mirror(river + .4 * span)], "enemy right": [rx, mirror(river + .4 * span)],
      "enemy middle": [cx, mirror(river + .45 * span)],
    };
    let [x, y] = T[key] || T.middle;
    if (!spell && y < river + .25 * span) { x = x < cx ? lb[0] : x > cx ? rb[0] : cx; y = river + .27 * span; }
    return [x, y];
  }
  const RIVER = .425;
  let towers, units, fx, shots, crowns, banner;
  function resetArena() {
    towers = [
      { id: "eL", x: .235, y: .215, r: .055, hp: 1400, max: 1400, enemy: true },
      { id: "eR", x: .765, y: .215, r: .055, hp: 1400, max: 1400, enemy: true },
      { id: "eK", x: .5, y: .115, r: .075, hp: 2400, max: 2400, enemy: true, king: true },
      { id: "pL", x: .235, y: .635, r: .055, hp: 1400, max: 1400 },
      { id: "pR", x: .765, y: .635, r: .055, hp: 1400, max: 1400 },
      { id: "pK", x: .5, y: .735, r: .075, hp: 2400, max: 2400, king: true },
    ];
    units = []; fx = []; shots = []; crowns = 0; banner = null;
  }
  resetArena();
  const COUNT = { archers: 2, minions: 3, goblins: 3, skeletons: 3, "skeleton army": 9, barbarians: 4, "minion horde": 6, "spear goblins": 3,
    guards: 3, bats: 5, "three musketeers": 3, "royal recruits": 6, "goblin gang": 5, "royal hogs": 4, "wall breakers": 2, rascals: 3,
    "elite barbarians": 2, "goblin barrel": 3, graveyard: 6 };
  const RANGED = /musket|archer|wizard|witch|princess|dart|hunter|executioner|bowler|firecracker|magic|spear|minion|dragon|baby|zappies|sparky|flying|electro|queen|phoenix/;
  const SPELL_R = { arrows: .17, fireball: .09, zap: .08, "the log": .09, rocket: .07, lightning: .1, poison: .12, freeze: .1,
    tornado: .11, earthquake: .12, "giant snowball": .08, "barbarian barrel": .08, "royal delivery": .08, rage: .1, clone: .1, void: .08 };
  const SPELL_DMG = c => 160 + P().cost(c) * 110;
  function abbr(c) { const w = c.split(" "); return (w.length > 1 ? w[0][0] + w[1][0] : c.slice(0, 2)).toUpperCase(); }

  function spawn(card, pos) {
    const [x, y] = point(pos, card), t = now() / 1000, type = P().ctype(card), cost = P().cost(card);
    fx.push({ k: "tap", x, y, t });
    if (type === "S" && !/barrel|graveyard/.test(card)) {
      const r = SPELL_R[card] || .09;
      fx.push({ k: "spell", x, y, r, t, card });
      setTimeout(() => {
        for (const tw of towers) if (tw.enemy && tw.hp > 0 && Math.hypot(tw.x - x, (tw.y - y) * 2.17) < r + tw.r * .6) hit(tw, SPELL_DMG(card));
      }, 380);
      return [x, y];
    }
    const n = COUNT[card] || 1;
    for (let k = 0; k < n; k++) {
      const a = k / n * Math.PI * 2, d = n > 1 ? .03 + .006 * n : 0;
      units.push({ card, x: x + Math.cos(a) * d, y: y + Math.sin(a) * d * .46, hp: (220 + cost * 170) / Math.sqrt(n), dps: (60 + cost * 22) / Math.sqrt(n),
        sp: card === "giant" || card === "golem" ? .045 : /hog|ram|prince|bats|minion|spirit|breaker/.test(card) ? .11 : .07,
        range: RANGED.test(card) ? .14 : .045, building: type === "B", born: t, label: abbr(card), r: n > 3 ? .018 : .026 });
    }
    return [x, y];
  }
  function hit(tw, dmg) {
    if (tw.hp <= 0) return;
    tw.hp = Math.max(0, tw.hp - dmg);
    fx.push({ k: "dmg", x: tw.x, y: tw.y - tw.r * .5, n: Math.round(dmg), t: now() / 1000 });
    if (tw.hp === 0) {
      crowns++; fx.push({ k: "boom", x: tw.x, y: tw.y, t: now() / 1000 });
      if (tw.king) { towers.filter(o => o.enemy).forEach(o => o.hp = 0); crowns = 3; banner = { text: "3 CROWNS!", t: now() / 1000 }; setTimeout(resetArena, 4500); }
    }
  }
  function targetFor(u) {
    const lane = u.x < .5 ? "eL" : "eR";
    const side = towers.find(o => o.id === lane);
    return side.hp > 0 ? side : towers.find(o => o.id === "eK");
  }
  function step(dt, t) {
    el = Math.min(10, el + dt / 1.4);                 // double elixir, so a demo keeps moving
    tryDeploy();
    for (const u of units) {
      if (u.building) { u.hp -= dt * 30; continue; }
      const tg = targetFor(u);
      if (!tg || tg.hp <= 0) continue;
      const dx = tg.x - u.x, dy = (tg.y - u.y) * 2.17, d = Math.hypot(dx, dy) - tg.r * .55;
      if (d > u.range) {
        let gx = tg.x, gy = tg.y;
        const bridgeX = u.x < .5 ? .235 : .765;
        if (u.y > RIVER + .012 && Math.abs(u.x - bridgeX) > .02 && !/minion|bats|dragon|balloon|hound|flying|phoenix/.test(u.card)) { gx = bridgeX; gy = RIVER; }
        const vx = gx - u.x, vy = (gy - u.y) * 2.17, m = Math.hypot(vx, vy) || 1;
        u.x += vx / m * u.sp * dt; u.y += vy / m * u.sp * dt / 2.17;
      } else {
        u.cd = (u.cd || 0) - dt;
        if (u.cd <= 0) { u.cd = .8; hit(tg, u.dps * .8); if (u.range > .05) shots.push({ x: u.x, y: u.y, tx: tg.x, ty: tg.y, t, friend: true }); }
      }
    }
    for (const tw of towers) {                        // towers shoot units in range
      if (tw.hp <= 0) continue;
      tw.cd = (tw.cd || 0) - dt;
      if (tw.cd > 0) continue;
      const foe = units.find(u => !u.building && (tw.enemy ? u.y < RIVER + .2 : false) && Math.hypot(u.x - tw.x, (u.y - tw.y) * 2.17) < .32);
      if (foe) { tw.cd = .9; foe.hp -= tw.king ? 120 : 95; shots.push({ x: tw.x, y: tw.y - tw.r * .3, tx: foe.x, ty: foe.y, t }); }
    }
    for (let i = units.length - 1; i >= 0; i--) if (units[i].hp <= 0 || t - units[i].born > 40) { fx.push({ k: "poof", x: units[i].x, y: units[i].y, t }); units.splice(i, 1); }
  }

  /* ---------------- arena drawing ---------------- */
  const cv = document.createElement("canvas"), c = cv.getContext("2d");
  Object.assign(cv.style, { position: "absolute", zIndex: 2, borderRadius: "14px" });
  let AW = 0, AH = 0, ADPR = 1;
  function rrect(x, y, w, h, r) { c.beginPath(); c.roundRect ? c.roundRect(x, y, w, h, r) : c.rect(x, y, w, h); }
  function draw(t) {
    const W = AW, H = AH; if (!W) return;
    const X = v => v * W, Y = v => v * H;
    c.setTransform(ADPR, 0, 0, ADPR, 0, 0);
    // backdrop + field
    const INK = "#2b2119";
    c.fillStyle = "#4a2c12"; c.fillRect(0, 0, W, H);                       // wood behind the field
    const fy0 = Y(.05), fy1 = Y(.835);
    let g = c.createLinearGradient(0, fy0, 0, fy1);
    g.addColorStop(0, "#efd79c"); g.addColorStop(.45, "#f4e0aa"); g.addColorStop(.55, "#ecd59a"); g.addColorStop(1, "#e6cb8a");
    c.fillStyle = g; rrect(X(.03), fy0, X(.94), fy1 - fy0, 10); c.fill();
    c.save(); rrect(X(.03), fy0, X(.94), fy1 - fy0, 10); c.clip();
    const tile = W / 18; c.fillStyle = "rgba(150,100,40,.07)";
    for (let yy = fy0, r = 0; yy < fy1; yy += tile, r++) for (let xx = X(.03) + (r % 2) * tile; xx < X(.97); xx += tile * 2) c.fillRect(xx, yy, tile, tile);
    // dirt lanes
    c.strokeStyle = "rgba(150,95,40,.18)"; c.lineWidth = W * .075; c.lineCap = "round";
    for (const lx of [.235, .765]) { c.beginPath(); c.moveTo(X(lx), Y(.12)); c.lineTo(X(lx), Y(.74)); c.stroke(); }
    // river
    const ry = Y(RIVER), rh = H * .024;
    g = c.createLinearGradient(0, ry - rh, 0, ry + rh); g.addColorStop(0, "#2f8fd0"); g.addColorStop(.5, "#6fd0f0"); g.addColorStop(1, "#2a7cc0");
    c.fillStyle = g; c.fillRect(0, ry - rh, W, rh * 2);
    c.strokeStyle = INK; c.lineWidth = 2.5; c.beginPath(); c.moveTo(0, ry - rh); c.lineTo(W, ry - rh); c.moveTo(0, ry + rh); c.lineTo(W, ry + rh); c.stroke();
    c.strokeStyle = "rgba(255,255,255,.55)"; c.lineWidth = 1.5;
    for (let k = 0; k < 2; k++) { c.beginPath(); for (let xx = 0; xx <= W; xx += 6) { const yy = ry + (k - .5) * rh * .7 + Math.sin(xx * .05 + t * 2 + k) * 1.5; xx ? c.lineTo(xx, yy) : c.moveTo(xx, yy); } c.stroke(); }
    // wooden bridges
    for (const bx of [.235, .765]) {
      c.fillStyle = "#a8703c"; rrect(X(bx) - W * .065, ry - rh * 1.7, W * .13, rh * 3.4, 4); c.fill();
      c.strokeStyle = INK; c.lineWidth = 2.5; c.stroke();
      c.fillStyle = "rgba(60,30,10,.35)"; for (let k = -2; k <= 2; k++) c.fillRect(X(bx) + k * W * .024 - 1, ry - rh * 1.55, 2, rh * 3.1);
    }
    c.restore();
    c.strokeStyle = INK; c.lineWidth = 3; rrect(X(.03), fy0, X(.94), fy1 - fy0, 10); c.stroke();
    // stone towers with team colours (enemy crimson, yours royal blue)
    for (const tw of towers) {
      const x = X(tw.x), y = Y(tw.y), s = tw.r * W, col = tw.enemy ? "#d23b2f" : "#2f6fd6";
      c.fillStyle = "rgba(60,35,10,.25)"; c.beginPath(); c.ellipse(x, y + s * .85, s * 1.05, s * .32, 0, 0, 7); c.fill();
      if (tw.hp <= 0) { c.fillStyle = "#8a8174"; rrect(x - s * .8, y - s * .3, s * 1.6, s * .6, 5); c.fill(); c.strokeStyle = INK; c.lineWidth = 2.5; c.stroke(); continue; }
      c.fillStyle = "#c9bfae"; rrect(x - s, y - s * .8, s * 2, s * 1.6, s * .25); c.fill();
      c.strokeStyle = INK; c.lineWidth = 3; c.stroke();
      c.fillStyle = "rgba(0,0,0,.12)"; for (let k = -1; k <= 1; k++) c.fillRect(x + k * s * .62 - s * .2, y - s * .8, s * .4, s * .22);   // battlements
      c.fillStyle = col; c.beginPath(); c.arc(x, y, s * .55, 0, 7); c.fill(); c.strokeStyle = INK; c.lineWidth = 3; c.stroke();
      if (tw.king) {
        c.fillStyle = "#ffc23a"; c.beginPath(); c.moveTo(x - s * .32, y + s * .14); c.lineTo(x - s * .32, y - s * .16); c.lineTo(x - s * .16, y - s * .02); c.lineTo(x, y - s * .24); c.lineTo(x + s * .16, y - s * .02); c.lineTo(x + s * .32, y - s * .16); c.lineTo(x + s * .32, y + s * .14); c.closePath(); c.fill();
        c.strokeStyle = INK; c.lineWidth = 2.2; c.stroke();
      } else { c.fillStyle = "#fff6dc"; c.beginPath(); c.arc(x, y, s * .2, 0, 7); c.fill(); c.strokeStyle = INK; c.lineWidth = 2; c.stroke(); }
      const bw = s * 1.8, by = tw.enemy ? y - s * 1.2 : y + s * 1;
      c.fillStyle = INK; rrect(x - bw / 2 - 2, by - 2, bw + 4, 9, 4); c.fill();
      c.fillStyle = tw.enemy ? "#e85a45" : "#4f8fff"; rrect(x - bw / 2, by, Math.max(1, bw * tw.hp / tw.max), 5, 2); c.fill();
    }
    // units
    for (const u of units) {
      const x = X(u.x), y = Y(u.y), r = u.r * W;
      c.fillStyle = "rgba(60,35,10,.3)"; c.beginPath(); c.ellipse(x, y + r * .9, r, r * .4, 0, 0, 7); c.fill();
      c.fillStyle = u.building ? "#9a9184" : "#2f6fd6"; c.beginPath(); c.arc(x, y, r, 0, 7); c.fill();
      c.strokeStyle = INK; c.lineWidth = 2.2; c.stroke();
      if (r > W * .02) { c.fillStyle = "#fff"; c.font = `700 ${r * .85}px Segoe UI, sans-serif`; c.textAlign = "center"; c.textBaseline = "middle"; c.fillText(u.label, x, y + 1); }
    }
    // shots
    const tt = t;
    for (let i = shots.length - 1; i >= 0; i--) {
      const s = shots[i], k = (tt - s.t) / .3; if (k > 1) { shots.splice(i, 1); continue; }
      c.fillStyle = s.friend ? "#9fd0ff" : "#ff8aa0"; c.beginPath(); c.arc(X(s.x + (s.tx - s.x) * k), Y(s.y + (s.ty - s.y) * k), 2.2, 0, 7); c.fill();
    }
    // effects
    for (let i = fx.length - 1; i >= 0; i--) {
      const f = fx[i], age = tt - f.t, x = X(f.x), y = Y(f.y);
      if (f.k === "tap") {
        if (age > .7) { fx.splice(i, 1); continue; }
        const k = age / .7; c.strokeStyle = `rgba(43,33,25,${1 - k})`; c.lineWidth = 3;
        c.beginPath(); c.arc(x, y, 6 + k * 26, 0, 7); c.stroke();
        c.fillStyle = `rgba(255,194,58,${.85 * (1 - k)})`; c.beginPath(); c.arc(x, y, 7, 0, 7); c.fill();
      } else if (f.k === "spell") {
        if (age > 1) { fx.splice(i, 1); continue; }
        const fly = Math.min(1, age / .38), R = f.r * W;
        if (fly < 1) { const sx = X(.5), sy = Y(.8); c.fillStyle = "#ffb347"; c.beginPath(); c.arc(sx + (x - sx) * fly, sy + (y - sy) * fly, 5, 0, 7); c.fill(); }
        else { const k = (age - .38) / .62; c.fillStyle = `rgba(255,170,60,${.45 * (1 - k)})`; c.beginPath(); c.ellipse(x, y, R * (.6 + .4 * k), R * (.6 + .4 * k) * .62, 0, 0, 7); c.fill();
          c.strokeStyle = `rgba(255,230,150,${1 - k})`; c.lineWidth = 3; c.stroke(); }
      } else if (f.k === "dmg") {
        if (age > .9) { fx.splice(i, 1); continue; }
        c.font = `${W * .045}px "Lilita One", "Arial Black", sans-serif`; c.textAlign = "center"; c.lineJoin = "round";
        c.lineWidth = 4; c.strokeStyle = `rgba(43,33,25,${1 - age / .9})`; c.strokeText("-" + f.n, x, y - age * 30);
        c.fillStyle = `rgba(255,236,170,${1 - age / .9})`; c.fillText("-" + f.n, x, y - age * 30);
      } else if (f.k === "poof" || f.k === "boom") {
        const L = f.k === "boom" ? 1.2 : .4; if (age > L) { fx.splice(i, 1); continue; }
        const k = age / L; c.fillStyle = `rgba(255,${f.k === "boom" ? 160 : 255},${f.k === "boom" ? 80 : 255},${.5 * (1 - k)})`;
        c.beginPath(); c.arc(x, y, (f.k === "boom" ? W * .14 : W * .03) * (.4 + k), 0, 7); c.fill();
      }
    }
    // top strip
    c.fillStyle = "#fff0c8"; c.font = `${W * .04}px "Lilita One", "Arial Black", sans-serif`; c.textAlign = "left"; c.textBaseline = "middle";
    c.fillText("TRAINING ARENA · SIMULATED · 2× ELIXIR", X(.04), Y(.026));
    c.textAlign = "right"; c.fillStyle = "#ffc23a"; c.fillText("♛ " + Math.min(3, crowns), X(.96), Y(.026));
    // card bar (wood)
    const by = Y(.84); g = c.createLinearGradient(0, by, 0, H); g.addColorStop(0, "#8a5a2e"); g.addColorStop(1, "#5a3517");
    c.fillStyle = g; c.fillRect(0, by, W, H - by);
    c.fillStyle = "#2b2119"; c.fillRect(0, by, W, 3);
    const cw = W * .18, ch = H * .1, gap = W * .013, x0 = W * .2;
    c.fillStyle = "#fff0c8"; c.font = `${W * .032}px "Lilita One", "Arial Black", sans-serif`; c.textAlign = "center"; c.textBaseline = "middle";
    c.fillText("NEXT", W * .1, by + H * .016);
    drawCard(queue[0], W * .04, by + H * .03, W * .12, H * .07, true);
    hand.forEach((h, i) => drawCard(h, x0 + i * (cw + gap), by + H * .008, cw, ch, false, i));
    const ey = H * .962, ex = W * .2, ew = W * .76;
    const eh = H * .022;
    c.fillStyle = "#2b2119"; rrect(ex - 2, ey - 2, ew + 4, eh + 4, 7); c.fill();
    g = c.createLinearGradient(0, ey, 0, ey + eh); g.addColorStop(0, "#f07bff"); g.addColorStop(1, "#a42ae6");
    c.fillStyle = g; rrect(ex, ey, Math.max(1, ew * el / 10), eh, 6); c.fill();
    c.strokeStyle = "rgba(0,0,0,.45)"; c.lineWidth = 1; for (let k = 1; k < 10; k++) { c.beginPath(); c.moveTo(ex + ew * k / 10, ey); c.lineTo(ex + ew * k / 10, ey + eh); c.stroke(); }
    c.fillStyle = "#c04ee8"; c.beginPath(); c.arc(W * .1, ey + eh / 2, W * .045, 0, 7); c.fill();
    c.strokeStyle = "#2b2119"; c.lineWidth = 2.5; c.stroke();
    c.fillStyle = "#fff"; c.font = `${W * .05}px "Lilita One", "Arial Black", sans-serif`; c.textAlign = "center"; c.textBaseline = "middle"; c.fillText(Math.floor(el), W * .1, ey + eh / 2 + 1);
    if (banner) {
      const k = Math.min(1, (tt - banner.t) * 3);
      c.fillStyle = `rgba(43,33,25,${.6 * k})`; c.fillRect(0, Y(.33), W, Y(.18));
      c.font = `${W * .12}px "Lilita One", "Arial Black", sans-serif`; c.lineJoin = "round"; c.lineWidth = 6;
      c.strokeStyle = `rgba(43,33,25,${k})`; c.strokeText(banner.text, W / 2, Y(.42));
      c.fillStyle = `rgba(255,194,58,${k})`; c.fillText(banner.text, W / 2, Y(.42));
    }
  }
  function drawCard(name, x, y, w, h, small, i) {
    if (!name) return;
    const cost = P().cost(name), type = P().ctype(name), ok = el + 1e-6 >= cost;
    const col = type === "S" ? ["#ffb15a", "#c4621c"] : type === "B" ? ["#c9c1b4", "#6b6257"] : ["#6aa4ff", "#1d4596"];
    const g = c.createLinearGradient(0, y, 0, y + h); g.addColorStop(0, col[0]); g.addColorStop(1, col[1]);
    const F = '"Lilita One", "Arial Black", sans-serif';
    c.globalAlpha = ok || small ? 1 : .5;
    c.fillStyle = "#2b2119"; rrect(x, y + 3, w, h, 8); c.fill();                       // chunky bottom edge
    c.fillStyle = g; rrect(x, y, w, h, 8); c.fill();
    c.strokeStyle = "#2b2119"; c.lineWidth = 2.5; c.stroke();
    c.fillStyle = "rgba(255,255,255,.35)"; rrect(x + 4, y + 3, w - 8, h * .12, 4); c.fill();
    c.textAlign = "center"; c.textBaseline = "middle"; c.lineJoin = "round";
    c.font = `${w * .32}px ${F}`; c.lineWidth = 3.5; c.strokeStyle = "#2b2119";
    c.strokeText(abbr(name), x + w / 2, y + h * .42); c.fillStyle = "#fff"; c.fillText(abbr(name), x + w / 2, y + h * .42);
    if (!small) {
      c.font = `${w * .14}px ${F}`; c.lineWidth = 2.5;
      const nm = title(name), s = nm.length > 11 ? nm.slice(0, 10) + "…" : nm;
      c.strokeText(s, x + w / 2, y + h * .78); c.fillText(s, x + w / 2, y + h * .78);
      c.fillStyle = "#c04ee8"; c.beginPath(); c.arc(x + w * .16, y + w * .16, w * .14, 0, 7); c.fill();
      c.strokeStyle = "#2b2119"; c.lineWidth = 2; c.stroke();
      c.fillStyle = "#fff"; c.font = `${w * .17}px ${F}`; c.fillText(cost, x + w * .16, y + w * .17);
      c.fillStyle = "rgba(255,255,255,.85)"; c.font = `${w * .11}px ${F}`; c.fillText(i + 1, x + w * .88, y + h * .13);
    }
    c.globalAlpha = 1;
  }
  let last = now() / 1000;
  function loop() {
    requestAnimationFrame(loop);
    const t = now() / 1000; if (t - last < 1 / 40) return;
    const dt = Math.min(.1, t - last); last = t;
    step(dt, t);
    const a = now(); draw(t); renderMs = renderMs * .9 + (now() - a) * .1;
  }

  /* ---------------- voice: browser speech recognition + mic level ---------------- */
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let rec = null, voiceOn = false, speaking = false;
  function chip() {
    const nf = $("nf"); if (!nf) return;
    nf.classList.toggle("on", voiceOn); nf.classList.toggle("voice", voiceOn && speaking);
    nf.classList.toggle("cta", !voiceOn);
    nf.setAttribute("aria-pressed", voiceOn ? "true" : "false");
    nf.lastChild.innerHTML = !SR ? "Voice needs Chrome / Edge · type below" : voiceOn ? `Mic on${speaking ? " · <b>voice</b>" : " · listening"}` : "<b>Tap to talk</b> · start mic";
  }
  async function startLevel() {
    try {
      const st = await navigator.mediaDevices.getUserMedia({ audio: { noiseSuppression: true, echoCancellation: true, autoGainControl: true } });
      const ac = new (window.AudioContext || window.webkitAudioContext)(), an = ac.createAnalyser();
      an.fftSize = 512; ac.createMediaStreamSource(st).connect(an);
      const buf = new Float32Array(an.fftSize);
      setInterval(() => { an.getFloatTimeDomainData(buf); let s = 0; for (const v of buf) s += v * v; micLvl = Math.min(100, Math.sqrt(s / buf.length) * 600); }, 50);
    } catch (e) { /* level meter is optional */ }
  }
  function bestAlt(r) {                       // the alternative that makes the clearest full command, snapped to the deck
    let best = r[0].transcript.trim(), bs = -1;
    for (let k = 0; k < r.length; k++) {
      const u = P().understand(r[k].transcript, DECK);
      const s = (u.complete ? 2 : u.acts.length ? 1 : 0) + (u.snapped ? u.score : 1.01) - k * 0.001;
      if (s > bs) { bs = s; best = u.acts.length ? u.text : r[k].transcript.trim(); }
    }
    return best;
  }
  function startVoice() {
    if (!SR) { ev.push({ t: "log", text: "this browser has no speech recognition - use Chrome or Edge, or type commands" }); chip(); return; }
    if (voiceOn) { voiceOn = false; try { rec.stop(); } catch (e) { } chip(); return; }
    rec = new SR(); rec.lang = "en-US"; rec.continuous = true; rec.interimResults = true; rec.maxAlternatives = 4;
    rec.onresult = e => {
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) send(bestAlt(r), now());
        else if (r[0].transcript.trim()) ev.push({ t: "partial", text: r[0].transcript.trim() });
      }
    };
    rec.onspeechstart = () => { speaking = true; chip(); };
    rec.onspeechend = () => { speaking = false; chip(); };
    rec.onerror = e => {
      if (e.error === "not-allowed" || e.error === "service-not-allowed") { voiceOn = false; ev.push({ t: "partial", text: "⚠ microphone blocked - allow it in the address bar, or type commands" }); }
      else if (e.error === "no-speech") { /* restarts below */ }
      else ev.push({ t: "log", text: "speech: " + e.error });
      chip();
    };
    rec.onend = () => { speaking = false; if (voiceOn) setTimeout(() => { try { rec.start(); } catch (e) { } }, 150); chip(); };
    try { rec.start(); voiceOn = true; } catch (e) { voiceOn = false; }
    if (voiceOn && !micLvl) startLevel();
    chip();
  }

  /* ---------------- auto demo ---------------- */
  // spoken-style lines for whatever is in hand right now (a scripted list would ask for cards that cycled out)
  const SAY = {
    giant: ["giant right bridge", "giant left bridge"], musketeer: ["musketeer behind the king", "musketeer right tower"],
    archers: ["archers left bridge", "archers in the middle"], knight: ["knight in the middle", "knight right bridge"],
    "mini pekka": ["mini pekka left bridge", "mini on the right"], fireball: ["fireball their right tower", "fireball the left tower"],
    arrows: ["arrows on their left tower", "arrows enemy king"], minions: ["minions right bridge", "minions left bridge"],
  };
  let autoT = null, autoI = 0;
  function nextLine() {
    const troop = hand.findIndex(h => P().ctype(h) === "T");
    if (troop >= 0 && Math.random() < .12) return `card ${["one", "two", "three", "four"][troop]} behind the king`;
    const c = hand.slice().sort((a, b) => P().cost(a) - P().cost(b) + (Math.random() - .5) * 3)[0];
    return SAY[c][autoI++ % 2];
  }
  function autoDemo(btn) {
    if (autoT) { clearInterval(autoT); autoT = null; btn.textContent = "▶ Auto demo"; return; }
    btn.textContent = "■ Stop demo";
    const say = () => {
      const s = nextLine(), words = s.split(" ");
      words.forEach((_, k) => setTimeout(() => ev.push({ t: "partial", text: words.slice(0, k + 1).join(" ") }), k * 140));
      setTimeout(() => send(s, now()), words.length * 140 + 120);
    };
    say(); autoT = setInterval(say, 4200);
  }

  /* ---------------- page tweaks for the web ---------------- */
  function decorate() {
    const st = document.createElement("style");
    st.textContent = `#bmin,#bx{display:none}
      #win{gap:.6em;align-items:center}
      #win .wb{width:auto;height:2.3em;padding:0 1em;border-radius:.8em;border:2.5px solid #2b2119;color:#fff;cursor:pointer;
        background:linear-gradient(180deg,#ffd75e,#ffc23a 45%,#e8961c);box-shadow:0 3px 0 #2b2119,inset 0 2px 0 rgba(255,255,255,.5);
        font:400 .95em "Lilita One","Arial Black",sans-serif;letter-spacing:.02em;text-shadow:0 2px 0 rgba(90,45,0,.55);
        display:flex;align-items:center;gap:.4em;text-decoration:none;white-space:nowrap}
      #win .wb:hover{filter:brightness(1.06)}
      #win .wb:active{transform:translateY(2px);box-shadow:0 1px 0 #2b2119}
      #win .wb svg{filter:drop-shadow(0 1px 0 rgba(90,45,0,.6))}
      #win .tag{font-size:.8em;color:#5a4632;font-weight:800;white-space:nowrap}
      #nf{cursor:pointer}
      #nf.cta{animation:cta 1.6s ease-in-out infinite}
      @keyframes cta{50%{box-shadow:0 3px 0 #2b2119,0 0 0 5px rgba(255,194,58,.55)}}
      #narrow{display:none;position:fixed;inset:auto 0 0 0;z-index:9;padding:.7em 1em;background:#2b2119;color:#ffe9b8;font-size:13px;font-weight:700;text-align:center}
      @media (max-width:820px),(max-height:520px){#narrow{display:block}}
      html.embed #narrow,html.embed #win .wb,html.embed #win .tag{display:none!important}`;
    if (new URLSearchParams(location.search).has("embed")) document.documentElement.classList.add("embed");
    document.head.appendChild(st);
    const win = $("win");
    const tag = document.createElement("span"); tag.className = "tag"; tag.textContent = "Web demo · simulated arena · not affiliated with Supercell";
    const demo = document.createElement("button"); demo.className = "wb"; demo.textContent = "▶ Auto demo"; demo.onclick = () => autoDemo(demo);
    const gh = document.createElement("a"); gh.className = "wb"; gh.href = GITHUB; gh.target = "_blank"; gh.rel = "noopener";
    gh.innerHTML = '<svg width="14" height="14" viewBox="0 0 16 16" fill="currentColor"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38v-1.34c-2.23.48-2.7-1.07-2.7-1.07-.36-.92-.89-1.17-.89-1.17-.73-.5.06-.49.06-.49.8.06 1.23.83 1.23.83.71 1.22 1.87.87 2.33.66.07-.52.28-.87.5-1.07-1.78-.2-3.65-.89-3.65-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82a7.6 7.6 0 0 1 4 0c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.66 3.95.29.25.54.73.54 1.48v2.2c0 .21.15.46.55.38A8 8 0 0 0 16 8c0-4.42-3.58-8-8-8z"/></svg>Desktop app';
    const home = document.createElement("a"); home.className = "wb"; home.href = "./"; home.textContent = "⌂ Home"; home.title = "Human / AI agent start page";
    win.prepend(tag, home, demo, gh);
    if (new URLSearchParams(location.search).has("auto")) setTimeout(() => autoDemo(demo), 600);   // shareable ?auto link
    $("nf").onclick = startVoice;
    $("nf").title = "Browser speech recognition. The desktop app runs fully offline with an AI noise filter (DTLN + Silero VAD).";
    // keyboard: the mic chip is a real button, and "M" toggles the mic anywhere outside the text box
    Object.assign($("nf"), { tabIndex: 0 });
    $("nf").setAttribute("role", "button");
    $("nf").setAttribute("aria-label", "Microphone: start or stop listening (shortcut M)");
    $("nf").addEventListener("keydown", e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); startVoice(); } });
    addEventListener("keydown", e => {
      if ((e.key === "m" || e.key === "M") && !e.ctrlKey && !e.altKey && !e.metaKey && !/INPUT|TEXTAREA/.test(document.activeElement.tagName)) startVoice();
    });
    cv.setAttribute("aria-hidden", "true");                 // described by #frame, which it is drawn over
    $("frame").setAttribute("aria-label", "Simulated training arena: your towers at the bottom, enemy towers at the top, your 4 cards and elixir below. Results are announced in the command panel.");
    const stats = $("stats"); stats.innerHTML = stats.innerHTML.replace("vision", "arena");
    $("type").placeholder = "type a command + Enter";
    $("mirrorhint").style.display = "none";
    const n = document.createElement("div"); n.id = "narrow"; n.textContent = "Best on a laptop or desktop in Chrome or Edge (landscape).";
    document.body.appendChild(n);
    chip();
  }

  /* ---------------- programmatic API: phone remote (remote.js) + agent test page (agent.html) ---------------- */
  function state() {
    const hp = {}; for (const t of towers) hp[t.id] = Math.round(t.hp);
    return {
      hand: hand.slice(), next: queue[0], elixir: +el.toFixed(1), crowns: Math.min(3, crowns), deck: DECK.slice(),
      towers: { enemy: { left: hp.eL, king: hp.eK, right: hp.eR }, mine: { left: hp.pL, king: hp.pK, right: hp.pR } },
    };
  }
  let ridN = 0;
  const TERMINAL = /DEPLOYED|NOT IN HAND|not enough|skipped/;
  /** Run one command exactly like a spoken one. Resolves when every play in it is deployed / refused (max 12 s). */
  function practiceSetup(acts) {           // practice mode: named deck cards are drawn into the hand, elixir is full
    el = 10;
    const want = acts.map(a => a.kind === "play" ? a.card : a.kind === "repeat" && lastPlay ? lastPlay.card : null)
      .filter(c => c && DECK.includes(c));
    for (const c of want) {
      if (hand.includes(c)) continue;
      const k = hand.findIndex(h => !want.includes(h)), q = queue.indexOf(c);
      if (k < 0 || q < 0) continue;
      queue[q] = hand[k]; hand[k] = c;
    }
  }
  function runCmd(text, src, opts) {
    text = String(text || "").trim();
    return new Promise(resolve => {
      const rid = ++ridN, acts = P().parse(text, DECK);
      if (opts && opts.practice) practiceSetup(acts);
      const plays = acts.filter((a, i) => a.kind === "play" || a.kind === "cycle"
        || (a.kind === "repeat" && (lastPlay || acts.slice(0, i).some(b => b.kind === "play")))).length;
      const out = { command: text, understood: P().describe(acts), actions: acts, results: [], ok: false, practice: !!(opts && opts.practice) };
      let done = 0, fin = false, to = null;
      const finish = () => {
        if (fin) return; fin = true; subs.delete(f); clearTimeout(to);
        const spell = out.results.some(r => r.deployed && r.spell);     // let the spell land, so tower HP shows the hit
        // ok: something was played - or, for "cancel", the command was understood and done
        setTimeout(() => { out.ok = plays > 0 ? out.results.some(r => r.deployed) : acts.length > 0; out.state = state(); resolve(out); }, spell ? 700 : 0);
      };
      const f = e => {
        if (e.t !== "act" || e.rid !== rid) return;
        const st = e.status.replace(/\s+/g, " ").trim();
        const prev = out.results.find(r => r.action === e.label && !TERMINAL.test(r.status));
        const r = prev || { action: e.label, card: e.card || null, place: e.pos || null };
        r.status = st; r.deployed = /DEPLOYED/.test(st);
        if (e.at) { r.at = e.at; r.ms = e.ms; r.spell = !!e.spell; r.slot = e.slot + 1; }
        if (!prev) out.results.push(r);
        if (TERMINAL.test(st) && ++done >= plays) finish();
      };
      subs.add(f);
      to = setTimeout(finish, 12000);
      if (src) ev.push({ t: "log", text: `${src}: “${text}”` });
      curRid = rid;
      try { send(text, now()); } finally { curRid = null; }
      if (!plays) finish();
    });
  }
  window.CRSim = { run: runCmd, state, parse: t => P().parse(t, DECK), log: text => ev.push({ t: "log", text }) };

  /* ---------------- API used by ui/neon.html ---------------- */
  window.WEB_API = {
    init() { decorate(); requestAnimationFrame(loop); return Promise.resolve({ dev: DEV, wait }); },
    poll() {
      const n = lats.length, l = lats;
      return Promise.resolve({
        ev: ev.splice(0, ev.length),
        hand: hand.map(h => ({ name: title(h), cost: P().cost(h) })),
        el, mic: Math.round(micLvl), vms: renderMs.toFixed(1), fresh: true, noise: null,
        lat: n ? { last: l[n - 1], avg: Math.round(l.reduce((a, b) => a + b, 0) / n), best: Math.min(...l), n } : null,
      });
    },
    send(text) { send(text, now()); return Promise.resolve(); },
    set_wait(on) { wait = !!on; return Promise.resolve(); },
    slot(x, y, w, h, dpr) {
      if (!cv.parentNode) document.body.appendChild(cv);
      ADPR = dpr || 1; AW = w; AH = h;
      cv.width = Math.round(w * ADPR); cv.height = Math.round(h * ADPR);
      Object.assign(cv.style, { left: x + "px", top: y + "px", width: w + "px", height: h + "px" });
      return Promise.resolve();
    },
    minimize() { return Promise.resolve(); },
    close() { return Promise.resolve(); },
  };
})();
