/*
 * Phone <-> laptop relay for the QR remote. Works across ANY networks (different Wi-Fi, mobile data): both pages talk
 * to a public pub/sub topic (ntfy.sh, HTTPS + Server-Sent Events), so the static site needs no server of its own.
 * Same-browser tabs also get messages instantly over BroadcastChannel. Only short text commands are sent, never audio.
 *   const r = CRRelay.connect("K7Q2ZP", "laptop-ab12", msg => ..., status => ...);   r.send({ t: "cmd", text: "..." })
 */
"use strict";
(function () {
  const ALPHA = "ABCDEFGHJKMNPQRSTUVWXYZ23456789";       // no 0/O, 1/I/L: easy to read out and type
  const BASE = "https://ntfy.sh/";

  function newRoom(n = 6) {
    const r = crypto.getRandomValues(new Uint32Array(n));
    return Array.from(r, v => ALPHA[v % ALPHA.length]).join("");
  }
  const clean = code => String(code || "").toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 8);
  const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 7);

  function connect(room, me, onMsg, onStatus) {
    const topic = "crvoice-" + clean(room).toLowerCase() + "-v1";
    const seen = new Set();
    const status = s => { try { onStatus && onStatus(s); } catch (e) { } };
    const deliver = m => {
      if (!m || typeof m !== "object" || m.from === me || seen.has(m.mid)) return;
      if (m.to && m.to !== me) return;                       // addressed to another device in the room
      seen.add(m.mid);
      try { onMsg(m); } catch (e) { console.error(e); }
    };
    let bc = null;
    try { bc = new BroadcastChannel(topic); bc.onmessage = e => deliver(e.data); } catch (e) { }

    let es = null, closed = false;
    function open() {
      if (closed) return;
      try { es = new EventSource(BASE + topic + "/sse"); } catch (e) { status("offline"); return; }
      es.onopen = () => status("online");
      es.onerror = () => status(navigator.onLine === false ? "offline" : "reconnecting");
      es.onmessage = e => {
        let d; try { d = JSON.parse(e.data); } catch (x) { return; }
        if (d.event !== "message" || !d.message) return;
        try { deliver(JSON.parse(d.message)); } catch (x) { }
      };
    }
    open();

    async function send(obj) {
      const m = Object.assign({ mid: uid(), from: me, ts: Date.now() }, obj);
      try { bc && bc.postMessage(m); } catch (e) { }
      try {
        // plain text body, no custom headers: a "simple" CORS request, so no preflight round trip
        const r = await fetch(BASE + topic, { method: "POST", body: JSON.stringify(m) });
        return r.ok;
      } catch (e) { return false; }
    }
    return { send, topic, close() { closed = true; try { es && es.close(); } catch (e) { } try { bc && bc.close(); } catch (e) { } } };
  }

  window.CRRelay = { newRoom, clean, connect, uid };
})();
