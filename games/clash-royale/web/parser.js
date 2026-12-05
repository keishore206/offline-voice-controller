/* Port of parser.py + cards.py helpers: natural callout -> list of actions. Needs cards.js (window.CR_CARDS). */
"use strict";
(function () {
  const CARDS = window.CR_CARDS, SLOT_PHRASES = window.CR_SLOTS;
  const SPLIT = /\b(?:then|and then|and|after that|also|next)\b|[,;.]/;
  const FILLER = new Set(["drop", "play", "put", "place", "deploy", "send", "use", "cast", "throw", "in", "the",
    "on", "at", "to", "a", "of", "it", "please", "now", "go", "my", "our"]);
  const ENEMY_WORDS = ["enemy", "enemies", "enemys", "their", "theirs", "opponent", "opponents", "opposite", "his",
    "them", "rival", "attack"];
  const OWN_WORDS = ["my", "our", "own", "mine"];
  const CENTRE_WORDS = ["middle", "center", "centre", "mid", "central", "main"];
  const MODIFIER_WORDS = new Set([...ENEMY_WORDS, ...OWN_WORDS]);
  const POS_WORDS = new Set(["left", "right", "bridge", "middle", "center", "centre", "mid", "central", "main", "king",
    "tower", "towers", "behind", "back", "front", "lane", "enemy", "enemies", "enemys", "their", "theirs", "opponent",
    "opponents", "opposite", "them", "rival", "attack", "own", "mine"]);
  const has = (w, list) => list.some(x => w.has(x));
  const wordRe = p => new RegExp("\\b" + p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\b");

  const cost = n => (CARDS[n] || [0])[0];
  const ctype = n => (CARDS[n] || [0, "T"])[1];
  const canGoAnywhere = n => ctype(n) === "S" || ctype(n) === "A";

  let PHRASES = null;
  function allPhrases() {                       // [[phrase, card]] longest first, incl. plural/singular variants
    if (PHRASES) return PHRASES;
    const out = [], owner = {};
    for (const [name, [, , aliases]] of Object.entries(CARDS))
      for (const p of [name, ...aliases]) if (!(p in owner)) { owner[p] = name; out.push([p, name]); }
    for (const [p, name] of out.slice()) {
      const v = p.endsWith("s") ? p.slice(0, -1) : p + "s";
      if (v.length > 2 && !(v in owner)) { owner[v] = name; out.push([v, name]); }
    }
    out.sort((a, b) => b[0].length - a[0].length);
    return (PHRASES = out);
  }

  // rapidfuzz-style partial_ratio: best Indel similarity of the shorter string against windows of the longer
  function lcs(a, b) {
    let prev = new Array(b.length + 1).fill(0);
    for (let i = 1; i <= a.length; i++) {
      const cur = [0];
      for (let j = 1; j <= b.length; j++) cur[j] = a[i - 1] === b[j - 1] ? prev[j - 1] + 1 : Math.max(prev[j], cur[j - 1]);
      prev = cur;
    }
    return prev[b.length];
  }
  function partialRatio(s1, s2) {
    if (!s1 || !s2) return 0;
    if (s1.length > s2.length) [s1, s2] = [s2, s1];
    const m = s1.length, n = s2.length;
    const score = sub => 200 * lcs(s1, sub) / (m + sub.length);
    let best = 0;
    for (let i = 1; i < m; i++) best = Math.max(best, score(s2.slice(0, i)), score(s2.slice(n - i)));
    for (let i = 0; i + m <= n; i++) { best = Math.max(best, score(s2.slice(i, i + m))); if (best === 100) break; }
    return best;
  }

  function findCard(seg, deck) {
    const allowed = deck ? new Set(deck) : null;
    const phrases = allPhrases().filter(([, c]) => !allowed || allowed.has(c));
    for (const [p, c] of phrases) if (wordRe(p).test(seg)) return [c, p];
    const words = seg.split(" ").filter(w => w && !FILLER.has(w) && !POS_WORDS.has(w));
    if (!words.length) return [null, null];
    const q = words.join(" ");
    let best = null, bs = -1;
    for (const [p, c] of phrases) if (p.length >= 4) { const s = partialRatio(q, p); if (s > bs) { bs = s; best = [c, p]; } }
    return bs >= 80 ? best : [null, null];
  }

  function findPosition(seg, card) {
    const w = new Set(seg.split(" ").filter(Boolean));
    const spell = card != null && canGoAnywhere(card);
    const own = has(w, OWN_WORDS);
    const enemy = !own && has(w, ENEMY_WORDS);
    const centre = has(w, CENTRE_WORDS), tower = has(w, ["tower", "towers"]), attack = enemy || (spell && !own);
    let side = w.has("left") ? "left" : w.has("right") ? "right" : null;
    if (w.has("bridge")) return `${side || "left"} bridge`;
    if (has(w, ["behind", "back"])) {
      if (w.has("king")) return "behind king";
      if (tower && side) return `behind ${side} tower`;
      return side ? `back ${side}` : "behind king";
    }
    if (w.has("king") || (tower && !side && centre)) return attack ? "enemy king" : "front king";   // centre tower = king tower
    if (tower) { side = side || "left"; return attack ? `enemy ${side} tower` : `${side} tower`; }
    if (side) return !enemy ? side : spell ? `enemy ${side} tower` : `enemy ${side}`;
    if (enemy) return spell ? "enemy king" : "enemy middle";
    return "middle";
  }

  // a full command: a play with a place word; strict = not ending on "enemy" / "their" / "my" ... (keep listening)
  function isComplete(text, deck, strict) {
    const a = parse(text, deck);
    if (!a.length) return false;
    if (a[a.length - 1].kind !== "play") return true;
    const ws = normalize(text).trim().split(/[\s,;.]+/);
    if (strict && ws.length && (MODIFIER_WORDS.has(ws[ws.length - 1]) || FILLER.has(ws[ws.length - 1]))) return false;
    return ws.some(x => POS_WORDS.has(x));
  }

  function normalize(t) {
    t = t.toLowerCase().replace(/-/g, " ").replace(/p\.e\.k\.k\.a/g, "pekka");
    return t.replace(/[^a-z ,;.]/g, " ");
  }

  function parse(text, deck) {
    const actions = [];
    for (let seg of normalize(text).split(SPLIT)) {
      seg = (seg || "").split(/\s+/).filter(Boolean).join(" ");
      if (!seg) continue;
      const w = new Set(seg.split(" "));
      if (has(w, ["cancel", "stop", "clear"])) { actions.push({ kind: "cancel" }); continue; }
      if (has(w, ["again", "repeat"]) || seg === "same") { actions.push({ kind: "repeat" }); continue; }
      if (w.has("cycle")) { actions.push({ kind: "cycle" }); continue; }
      const slot = Object.entries(SLOT_PHRASES).find(([p]) => wordRe(p).test(seg));
      if (slot) { actions.push({ kind: "play", card: null, slot: slot[1], pos: findPosition(seg.replace(slot[0], " "), null) }); continue; }
      const [card, phrase] = findCard(seg, deck);
      if (card == null) {
        const last = actions[actions.length - 1];
        if (last && last.kind === "play" && [...w].some(x => POS_WORDS.has(x)))
          actions.push({ kind: "play", card: last.card, pos: findPosition(seg, last.card) });
        continue;
      }
      actions.push({ kind: "play", card, pos: findPosition(seg.replace(new RegExp(wordRe(phrase).source, "g"), " "), card) });
    }
    return actions;
  }

  function describe(acts) {
    return acts.map(a => a.kind !== "play" ? a.kind.toUpperCase()
      : `${(a.card || (a.slot != null ? "card " + (a.slot + 1) : "?")).toUpperCase()} @ ${a.pos}`).join("  →  ") || "(no command understood)";
  }

  /* ---------- understanding free speech (browser speech recognition on a phone or laptop) ----------
     A general-purpose recognizer does not know the deck, so it writes what it *hears*: "Jayant height" (giant right),
     "minipacker" (mini pekka), "a rose is a right" (arrows right), "minion slept" (minions left). understand() keeps a
     command that already parses cleanly; otherwise it compares the words by sound with every valid "card + place"
     command and snaps to the closest one if it is close enough. The desktop and phone apps do not need this: their
     offline recognizers only allow deck words in the first place. */
  const SPOKEN_PLACES = ["left bridge", "right bridge", "left", "right", "middle", "centre", "behind the king", "back left",
    "back right", "left tower", "right tower", "front of the king", "enemy king", "enemy centre tower", "enemy left tower",
    "enemy right tower", "enemy left", "enemy right", "enemy middle"];
  const SOUND_FILLER = new Set([...FILLER, "is", "an", "and", "s", "uh", "um", "er", "like", "okay", "ok"]);
  const FIXES = [                                                 // splits / joins a recognizer often makes
    [/\bfire ?balls?\b/g, "fireball"], [/\bmini ?(?:p\.?e\.?k\.?k\.?a|pekka|peka|pecka|pekker|packer|pecker|packet|packaret)\b/g, "mini pekka"],
    [/\bmusk ?a ?teers?\b/g, "musketeer"], [/\bcent(?:er|re) (?:in|and|on|n) tower\b/g, "centre tower"],
    [/\b(?:write|rite|wright|height|alright)\b/g, "right"], [/\b(?:lift|laughed|loft)\b/g, "left"],
  ];
  function soundKey(phrase) {                                     // crude "sounds like" key per word, words joined
    return phrase.split(" ").filter(w => w && !SOUND_FILLER.has(w)).map(w => {
      w = w.replace(/ph/g, "f").replace(/ck/g, "k").replace(/q/g, "k").replace(/x/g, "ks").replace(/^wr/, "r").replace(/^kn/, "n")
        .replace(/gh/g, "").replace(/dg/g, "j").replace(/c(?=[eiy])/g, "s").replace(/c/g, "k").replace(/g(?=[eiy])/g, "j")
        .replace(/z/g, "s").replace(/th/g, "t").replace(/([aeiouy])[wh]/g, "$1").replace(/(.)\1+/g, "$1")
        .replace(/(.[^aeiouy])e$/, "$1");                         // silent final e: write / rite / right
      if (!w) return "";
      return w[0] + w.slice(1).replace(/[aeiouy]+/g, "a");
    }).join("").replace(/(.)\1+/g, "$1");
  }
  function lev(a, b) {
    const d = Array.from({ length: b.length + 1 }, (_, j) => j);
    for (let i = 1; i <= a.length; i++) {
      let prev = d[0]; d[0] = i;
      for (let j = 1; j <= b.length; j++) { const t = d[j]; d[j] = Math.min(d[j] + 1, d[j - 1] + 1, prev + (a[i - 1] === b[j - 1] ? 0 : 1)); prev = t; }
    }
    return d[b.length];
  }
  const candCache = new Map();
  function candidates(deck) {
    const k = deck ? deck.slice().sort().join("|") : "*";
    if (candCache.has(k)) return candCache.get(k);
    const out = [];
    for (const [p, card] of allPhrases()) {
      if ((deck && !deck.includes(card)) || p.length < 3) continue;
      out.push({ text: p, key: soundKey(p) });                   // card alone: never invent a place the player did not say
      for (const place of SPOKEN_PLACES) { const text = `${p} ${place}`; out.push({ text, key: soundKey(text) }); }
    }
    candCache.set(k, out);
    return out;
  }
  function cleanSegment(seg, deck) {                              // a card said exactly + a place word
    const acts = parse(seg, deck);
    if (!acts.length) return false;
    if (acts.some(a => a.kind !== "play")) return true;            // cancel / repeat / cycle / "card two ..."
    const words = seg.split(" ");
    if (acts.some(a => a.slot != null)) return words.some(x => POS_WORDS.has(x));
    const exact = allPhrases().some(([p, c]) => (!deck || deck.includes(c)) && wordRe(p).test(seg));
    return exact && words.some(x => POS_WORDS.has(x));
  }
  function snapSegment(seg, deck) {
    const key = soundKey(seg);
    if (key.length < 3) return null;
    let best = null, bs = 0;
    for (const c of candidates(deck)) {
      const s = 1 - lev(key, c.key) / Math.max(key.length, c.key.length);
      if (s > bs) { bs = s; best = c; }
    }
    return best && bs >= 0.72 ? { text: best.text, score: +bs.toFixed(2) } : null;
  }
  /** Free speech -> { text (what to run), acts, snapped, score, complete }. */
  function understand(text, deck) {
    let t = normalize(text).replace(/\s+/g, " ").trim();
    for (const [re, to] of FIXES) t = t.replace(re, to);
    // two cards in one breath without "then": "minion slept fireball centre tower" -> split before the second card
    const hits = [];
    for (const [p, c] of allPhrases()) {
      if (deck && !deck.includes(c)) continue;
      const m = new RegExp(wordRe(p).source, "g"); let r;
      while ((r = m.exec(t))) if (!hits.some(h => r.index < h.e && r.index + p.length > h.s)) hits.push({ s: r.index, e: r.index + p.length });
    }
    hits.sort((a, b) => b.s - a.s);
    for (const h of hits.slice(0, -1)) { const before = t.slice(0, h.s).trim(); if (before && !/\b(then|and)$/.test(before)) t = before + " then " + t.slice(h.s); }
    let snapped = false, score = 1;
    const segs = t.split(SPLIT).map(s => (s || "").trim()).filter(Boolean).map(seg => {
      if (cleanSegment(seg, deck)) return seg;
      const s = snapSegment(seg, deck);
      if (!s) return seg;
      snapped = true; score = Math.min(score, s.score);
      return s.text;
    });
    const out = segs.join(" then ");
    const acts = parse(out, deck);
    return { text: out, acts, snapped, score, complete: isComplete(out, deck) };
  }

  window.CRParser = { parse, describe, isComplete, understand, soundKey, cost, ctype, canGoAnywhere, allPhrases, partialRatio };
})();
