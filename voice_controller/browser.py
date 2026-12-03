"""The assistant's own Chrome window, controlled reliably through Chrome's DevTools port.

Instead of reading the screen and guessing where to click, the assistant asks the page itself:
"find the button called Subscribe and click it". This works even when text is small, hidden behind
another window, or still loading.

* It is a separate Chrome window with its own profile in `chrome-profile/`, because Chrome doesn't
  allow controlling your everyday profile. Sign in to YouTube/Google there once and it remembers you.
* The control connection is to 127.0.0.1 only - it passes the offline guard. The browser itself
  goes online, exactly like when you use it.
"""
from __future__ import annotations

import itertools
import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

from .config import resolve

APP_PATHS = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"


class BrowserError(Exception):
    pass


def find_browser(prefer: str = "chrome", strict: bool = False) -> str | None:
    """Path of chrome.exe (or msedge.exe) from the registry or the usual install folders.
    strict=True: only the browser asked for - no falling back to the other one."""
    names = ["msedge.exe", "chrome.exe"] if prefer == "edge" else ["chrome.exe", "msedge.exe"]
    if strict:
        names = names[:1]
    try:
        import winreg

        for name in names:
            for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    with winreg.OpenKey(hive, f"{APP_PATHS}\\{name}") as k:
                        path = winreg.QueryValue(k, None)
                        if path and os.path.exists(path.strip('"')):
                            return path.strip('"')
                except OSError:
                    continue
    except ImportError:
        pass
    local = os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")
    known = {"chrome.exe": [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe", local],
             "msedge.exe": [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]}
    for name in names:
        for p in known[name]:
            if os.path.exists(p):
                return p
    return None


# Finds the best element for a spoken name and clicks it. Runs inside the page.
_CLICK_JS = r"""
(target, nth) => {
  const norm = s => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const compact = s => norm(s).replace(/[^a-z0-9]/g, '');
  const t = norm(target), tc = compact(target);
  const sel = 'a,button,[role=button],[role=link],[role=tab],[role=menuitem],[role=option],[role=checkbox],' +
              'input[type=submit],input[type=button],input[type=checkbox],summary,label,[onclick],' +
              'yt-formatted-string,#video-title,h3';
  const all = [];
  const walk = root => {
    root.querySelectorAll(sel).forEach(e => all.push(e));
    root.querySelectorAll('*').forEach(e => { if (e.shadowRoot) walk(e.shadowRoot); });
  };
  walk(document);
  const hits = [];
  for (const el of all) {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || st.opacity === '0') continue;
    const labels = [el.innerText, el.getAttribute('aria-label'), el.getAttribute('title'), el.value,
                    el.getAttribute('alt')].map(norm).filter(Boolean);
    let s = 0;
    for (const l of labels) {
      const lc = l.replace(/[^a-z0-9]/g, '');
      let v = 0;
      if (l === t || (lc && lc === tc)) v = 100;
      else if (l.startsWith(t) || (tc && lc.startsWith(tc))) v = 80 - Math.min(30, (l.length - t.length) / 4);
      else if (l.includes(t) || (tc.length > 3 && lc.includes(tc))) v = 60 - Math.min(30, (l.length - t.length) / 4);
      s = Math.max(s, v);
    }
    if (s <= 0) continue;
    if (el.matches('a,button,[role=button],[role=link],input')) s += 6;   // really clickable
    if (r.top >= 0 && r.top < innerHeight) s += 4;                        // already on screen
    hits.push({el, s, top: r.top + scrollY, left: r.left});
  }
  if (!hits.length) {
    const seen = all.map(e => norm(e.innerText || e.getAttribute('aria-label') || ''))
                    .filter(x => x && x.length < 40);
    return {ok: false, visible: [...new Set(seen)].slice(0, 30)};
  }
  hits.sort((a, b) => b.s - a.s || a.top - b.top || a.left - b.left);
  const best = hits[Math.min(nth, hits.length) - 1].el;
  best.scrollIntoView({block: 'center'});
  const target_el = best.closest('a,button,[role=button],[role=link],[role=tab],[role=menuitem],label') || best;
  target_el.click();
  return {ok: true, label: norm(best.innerText || best.getAttribute('aria-label') || best.title || best.value).slice(0, 90)};
}
"""

# Focuses the text box that best matches a name ("search", "email"), or the page's search box.
_FOCUS_JS = r"""
(field) => {
  const norm = s => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const f = norm(field);
  const boxes = [...document.querySelectorAll('input,textarea,[contenteditable=true],[role=textbox],[role=searchbox],[role=combobox]')]
    .filter(e => { const r = e.getBoundingClientRect(); const ty = (e.type || '').toLowerCase();
                   return r.width > 2 && r.height > 2 && !['hidden','submit','button','checkbox','radio'].includes(ty); });
  const label = e => norm([e.getAttribute('placeholder'), e.getAttribute('aria-label'), e.name, e.id, e.title,
                           e.labels && e.labels[0] && e.labels[0].innerText].join(' '));
  let best = null;
  if (f) best = boxes.find(e => label(e).includes(f));
  if (!best) best = boxes.find(e => /search|query|^q$|search_query/.test(label(e)) || (e.type || '') === 'search');
  if (!best) best = boxes[0];
  if (!best) return {ok: false};
  best.scrollIntoView({block: 'center'});
  best.focus();
  if ('value' in best) { best.select && best.select(); }
  return {ok: true, label: label(best).slice(0, 60)};
}
"""


class Tab:
    """One browser tab, spoken to over its DevTools websocket."""

    def __init__(self, ws_url: str, timeout: float = 20.0):
        import websocket

        self.ws = websocket.create_connection(ws_url, timeout=timeout, suppress_origin=True)
        self._ids = itertools.count(1)

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass

    def send(self, method: str, params: dict | None = None, timeout: float = 20.0) -> dict:
        mid = next(self._ids)
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        end = time.time() + timeout
        while time.time() < end:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise BrowserError(f"{method}: {msg['error'].get('message')}")
                return msg.get("result", {})
        raise BrowserError(f"{method}: no answer from the browser")

    def eval(self, js: str, timeout: float = 20.0):
        r = self.send("Runtime.evaluate", {"expression": js, "returnByValue": True, "awaitPromise": True},
                      timeout=timeout)
        if r.get("exceptionDetails"):
            raise BrowserError(r["exceptionDetails"].get("text", "script error"))
        return r.get("result", {}).get("value")

    def call(self, fn_js: str, *args):
        return self.eval(f"({fn_js})(...{json.dumps(list(args))})")

    def wait_loaded(self, timeout: float = 20.0) -> None:
        end = time.time() + timeout
        while time.time() < end:
            try:
                if self.eval("document.readyState") == "complete":
                    time.sleep(0.8)  # let scripts draw the page
                    return
            except Exception:
                pass
            time.sleep(0.3)

    def wait_for(self, js_condition: str, timeout: float = 12.0):
        end = time.time() + timeout
        while time.time() < end:
            try:
                v = self.eval(js_condition)
                if v:
                    return v
            except Exception:
                pass
            time.sleep(0.4)
        return None


class AssistantBrowser:
    def __init__(self, cfg: dict):
        b = cfg.get("browser", {})
        self.port = int(b.get("port", 9334))
        self.profile = resolve(b.get("profile", "chrome-profile"))
        self.prefer = str(b.get("app", "chrome")).lower()
        self.base = f"http://127.0.0.1:{self.port}"

    # ---- process
    def _get(self, path: str, method: str = "GET"):
        req = urllib.request.Request(self.base + path, method=method)
        with urllib.request.urlopen(req, timeout=3) as r:
            return json.loads(r.read() or b"null")

    def running(self) -> bool:
        try:
            info = self._get("/json/version")
        except Exception:
            return False
        who = str(info.get("Browser", ""))
        if self.prefer == "chrome" and ("Edg" in who or "Chrome" not in who):
            raise BrowserError(f"port {self.port} is used by another browser ({who}) - close it or change "
                               "[browser] port in config.toml")
        return True

    def ensure(self, url: str = "about:blank") -> bool:
        """Start the assistant browser if needed. Returns True if it was started now."""
        if self.running():
            return False
        exe = find_browser(self.prefer, strict=True)
        if not exe:
            raise BrowserError(f"{'Google Chrome' if self.prefer == 'chrome' else 'Edge'} is not installed")
        Path(self.profile).mkdir(parents=True, exist_ok=True)
        subprocess.Popen([exe, f"--remote-debugging-port={self.port}", f"--user-data-dir={self.profile}",
                          "--remote-allow-origins=*", "--no-first-run", "--no-default-browser-check",
                          "--autoplay-policy=no-user-gesture-required", "--start-maximized", url])
        end = time.time() + 20
        while time.time() < end:
            time.sleep(0.5)
            if self.running():
                time.sleep(1.0)
                return True
        raise BrowserError("the assistant browser didn't start")

    # ---- tabs
    def _pages(self) -> list[dict]:
        return [t for t in self._get("/json/list") if t.get("type") == "page"
                and not t.get("url", "").startswith(("devtools://", "edge://", "chrome-extension://"))]

    def tab(self) -> Tab:
        self.ensure()
        pages = self._pages()
        if not pages:
            self._get("/json/new?about:blank", method="PUT")
            time.sleep(0.5)
            pages = self._pages()
        if not pages:
            raise BrowserError("the assistant browser has no open tab")
        return Tab(pages[0]["webSocketDebuggerUrl"])  # the most recently used tab comes first

    def front(self, tab: Tab | None = None) -> None:
        """Bring the assistant browser window to the front, so you can watch it."""
        try:
            if tab:
                tab.send("Page.bringToFront")
            import pygetwindow as gw

            from .tools import bring_to_front
            title = tab.eval("document.title") if tab else ""
            wins = [w for w in gw.getAllWindows() if w.title and (title and w.title.startswith(title[:40]))]
            if wins:
                bring_to_front(wins[0])
        except Exception:
            pass

    # ---- actions
    def open(self, url: str) -> tuple[str, str]:
        started = self.ensure(url)
        t = self.tab()
        try:
            if not started:
                t.send("Page.navigate", {"url": url})
            t.wait_loaded()
            self.front(t)
            return t.eval("document.title") or "", t.eval("location.href") or url
        finally:
            t.close()

    def click(self, text: str, nth: int = 1) -> str:
        t = self.tab()
        try:
            t.wait_loaded(8)
            r = None
            for _ in range(3):  # the page may still be drawing what you asked for
                r = t.call(_CLICK_JS, text, max(1, int(nth)))
                if r and r.get("ok"):
                    break
                time.sleep(1.2)
            if not r or not r.get("ok"):
                seen = ", ".join((r or {}).get("visible", [])[:20])
                raise BrowserError(f"I can't find '{text}' on the page. I can see: {seen}")
            time.sleep(1.0)
            t.wait_loaded(10)
            self.front(t)
            return r.get("label") or text
        finally:
            t.close()

    def type(self, text: str, field: str = "", enter: bool = False) -> str:
        t = self.tab()
        try:
            t.wait_loaded(8)
            r = t.call(_FOCUS_JS, field)
            if not r or not r.get("ok"):
                raise BrowserError("there's no text box on this page")
            t.send("Input.insertText", {"text": text})
            if enter:
                for kind in ("keyDown", "keyUp"):
                    t.send("Input.dispatchKeyEvent", {"type": kind, "key": "Enter", "code": "Enter",
                                                      "windowsVirtualKeyCode": 13, "text": "\r"})
                time.sleep(1.0)
                t.wait_loaded(10)
            self.front(t)
            return r.get("label") or "the text box"
        finally:
            t.close()

    def read(self, max_chars: int = 2500) -> str:
        t = self.tab()
        try:
            t.wait_loaded(8)
            title = t.eval("document.title") or ""
            text = t.eval("(document.querySelector('main') || document.body).innerText") or ""
            text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
            return f"page: {title}\n{text[:max_chars]}"
        finally:
            t.close()

    def title(self) -> str:
        try:
            t = self.tab()
        except Exception:
            return ""
        try:
            return t.eval("document.title") or ""
        finally:
            t.close()

    # ---- YouTube, done through the page instead of the screen
    def youtube_play(self, query: str) -> str:
        import urllib.parse

        self.open("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query))
        t = self.tab()
        try:
            href = t.wait_for("(() => { const a = document.querySelector('ytd-video-renderer a#video-title, "
                              "ytd-video-renderer a#thumbnail'); return a && a.href; })()", 15)
            if not href:
                raise BrowserError("I couldn't find a video in the YouTube results")
            t.send("Page.navigate", {"url": href})
            t.wait_loaded()
            # skip ads and make sure it's playing (for up to ~20 s)
            for _ in range(40):
                state = t.eval("""(() => {
                    const skip = document.querySelector('.ytp-skip-ad-button, .ytp-ad-skip-button, .ytp-ad-skip-button-modern');
                    if (skip && skip.offsetParent) { skip.click(); return 'skipped'; }
                    const ad = document.querySelector('.ad-showing');
                    const v = document.querySelector('video');
                    if (!ad && v && v.paused) { v.play(); }
                    return ad ? 'ad' : (v && !v.paused ? 'playing' : 'loading');
                })()""")
                if state == "playing":
                    break
                time.sleep(0.5)
            self.front(t)
            name = t.wait_for("(() => { const h = document.querySelector('h1.ytd-watch-metadata, "
                              "#title h1'); return h && h.innerText.trim(); })()", 8)
            return name or t.eval("document.title.replace(/ - YouTube$/, '')") or query
        finally:
            t.close()

    def youtube_channel(self, name: str) -> str:
        import urllib.parse

        # sp=EgIQAg%3D%3D = YouTube's "Channels only" search filter
        self.open("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(name) +
                  "&sp=EgIQAg%253D%253D")
        t = self.tab()
        try:
            found = t.wait_for("(() => { const c = document.querySelector('ytd-channel-renderer'); if (!c) return null;"
                               " const a = c.querySelector('a#main-link, a.channel-link, a'); "
                               " const n = c.querySelector('#channel-title, #text'); "
                               " return a && {href: a.href, name: (n && n.innerText.trim()) || ''}; })()", 15)
            if not found:
                raise BrowserError(f"I couldn't find a YouTube channel called '{name}'")
            t.send("Page.navigate", {"url": found["href"]})
            t.wait_loaded()
            self.front(t)
            return found.get("name") or name
        finally:
            t.close()

    def media(self, action: str) -> str | None:
        """Pause / play / next on the video in the assistant browser. None if there's no video."""
        if not self.running():
            return None
        t = self.tab()
        try:
            return t.eval("""((a) => {
                const v = document.querySelector('video'); if (!v) return null;
                if (a === 'pause') { v.pause(); return 'paused'; }
                if (a === 'play') { v.play(); return 'playing'; }
                if (a === 'toggle') { if (v.paused) { v.play(); return 'playing'; } v.pause(); return 'paused'; }
                if (a === 'next') { const n = document.querySelector('.ytp-next-button'); if (n) { n.click(); return 'next video'; } return null; }
                return null; })(%s)""" % json.dumps(action))
        finally:
            t.close()
