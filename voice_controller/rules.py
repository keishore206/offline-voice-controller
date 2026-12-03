"""Fast, deterministic planner for common phrasings.

Turns "Open my Physics folder, find yesterday's lab report, copy the final table,
and paste it into a new message draft for Arjun" into a list of tool calls in
milliseconds, with no model at all. Works on unpunctuated speech-to-text output
too. Anything it does not fully understand returns None and goes to the LLM.
"""
from __future__ import annotations

import re

Step = tuple[str, dict]

# Verbs that start a new clause even without "and"/"then"/a comma (STT output has no punctuation).
CLAUSE_VERBS = (r"(?:open|find|locate|search for|search|look for|copy|paste|send|click|double click|right click|press|"
                r"scroll|read|launch|close|wait|tell|inform|look up|play|draw|sketch|select|choose|pick|download|go to|"
                r"save|rename|move|zip|compress|delete|mute|unmute|pause|resume|lock|take a screenshot|subscribe|"
                r"set a timer|make a|sing|mail|email)")
PAYLOAD_MARKERS = re.compile(r"\b(?:saying|that says|type|with the text|remind me|"
                             r"(?:write|draft|prepare)\s+(?:me\s+)?an?\s+(?=(?:\w+\s+){0,3}(?:letter|application|"
                             r"essay|story|poem|speech|report|notes?|resume|cv|article|paragraph|summary)\b))")
# "tell arjun that we should open the lab at 3" - everything after "that" is the message
TELL_THAT = re.compile(r"\b(?:tell|message|text|email|e-mail|inform)\s+[a-z][\w.-]*(?:\s+know)?\s+(that)\b"
                       r"|\blet\s+[a-z][\w.-]*\s+know\s+(that)?")

FILLER = re.compile(r"^(?:please|can you|could you|would you|will you|hey|ok|okay|now|and|then|also|computer|"
                    r"i want to|i wanna|i need to|i'd like to|i would like to|help me|go ahead and|just|"
                    r"let'?s|i want you to|i need you to)\b[\s,]*")

DATE_WORDS = [
    (re.compile(r"\b(?:from\s+)?last week'?s?\b"), "last_week"),
    (re.compile(r"\b(?:from\s+)?this week'?s?\b"), "this_week"),
    (re.compile(r"\b(?:from\s+)?yesterday'?s?\b"), "yesterday"),
    (re.compile(r"\b(?:from\s+)?today'?s?\b"), "today"),
    (re.compile(r"\b(?:latest|newest|most recent|recent|last)\b"), "latest"),
]


COMMAND_WORDS = ["download", "downloads", "select", "search", "choose", "picture", "pictures", "image", "images",
                 "google", "draw", "paint", "open", "notepad", "folder", "message", "copy", "paste", "scroll",
                 "click", "press", "find", "save", "youtube", "photo", "photos", "wallpaper", "then",
                 # newer commands: real words, so they're never "corrected" into something else
                 "pause", "resume", "mute", "unmute", "volume", "brightness", "rename", "delete", "remind",
                 "timer", "reminder", "reminders", "whatsapp", "subscribe", "channel", "screenshot", "battery",
                 "shutdown", "restart", "lock", "word", "excel", "letter", "write", "table", "sheet", "song",
                 "music", "video", "next", "previous", "play", "move", "copy", "zip", "compress", "routine",
                 "again", "repeat", "louder", "quieter"]


HINGLISH = [
    (r"\b(?:kam ?karo|kam kar do|ghatao|kurai|korai)\b", "down"),
    (r"\b(?:badhao|badha do|zyada karo|jyada karo|tez karo|athigam)\b", "up"),
    (r"\b(?:band karo|band kar do|ruko|niruthu|nirutthu)\b", "stop"),
    (r"\b(?:kholo|khol do|thira|thirakka)\b", "open"),
    (r"\b(?:chalao|chala do|bajao|podu|play pannu)\b", "play"),
    (r"\b(?:gaana|gana|paattu|pattu|paadal)\b", "song"),
    (r"\b(?:agla|adutha)\b", "next"),
]


# ordinary words that look like command words but must never be "corrected"
SAFE_WORDS = {"start", "stare", "starts", "shut", "shutter", "folders", "selection", "selected", "searching",
              "message", "messages", "pictured", "imaging", "images", "letters", "sheets", "videos", "songs",
              "reminded", "timers", "locker", "locked", "copying", "pasted", "printer", "remove", "removed",
              "restore", "result", "results", "reset"}


def fix_typos(text: str) -> str:
    """Typed commands often have typos ('seclecct', 'dowanloat'): fix words close to command words only.
    A word that is a real variant of a command word ('selected', 'opens') is left alone."""
    import difflib

    out = []
    for w in text.split():
        core = w.strip(",.;:")
        single = re.sub(r"(.)\1+", r"\1", core)  # "openn" -> "open", "plaay" -> "play"
        if core not in COMMAND_WORDS and single != core and single in COMMAND_WORDS + ["play", "song"]:
            out.append(w.replace(core, single))
            continue
        if len(core) >= 5 and core.isalpha() and core not in COMMAND_WORDS and core not in SAFE_WORDS:
            # only long command words are targets: short ones ("word", "timer") are too close to
            # ordinary words ("world", "tiger") to guess safely
            best = difflib.get_close_matches(core, [w for w in COMMAND_WORDS if len(w) >= 6], n=1, cutoff=0.78)
            # never turn a word into a longer word that contains it ("start" -> "restart")
            if best and core not in best[0] and not (core.startswith(best[0]) or best[0].startswith(core[:-1])):
                w = w.replace(core, best[0])
            elif best and core.startswith(best[0]) and core[len(best[0]):] in ("e", "ee", "t"):
                w = w.replace(core, best[0])  # "downloade" -> "download"
        out.append(w)
    return " ".join(out)


def normalize(text: str) -> str:
    text = text.lower().replace("’", "'").replace("‘", "'")
    text = re.sub(r"[\"!?]", "", text)
    text = fix_typos(" ".join(text.split()))
    text = re.sub(r"\byt\b", "youtube", text)  # "open yt"
    for pattern, english in HINGLISH:  # words Whisper sometimes leaves untranslated
        text = re.sub(pattern, english, text)
    # "and the download it" - a slip for "and then"
    text = re.sub(r"\band the (?=(?:download|open|click|select|save|search|go|type|press|find|copy|paste|draw|"
                  r"send|choose)\b)", "then ", text)
    return text


def split_clauses(text: str) -> list[str]:
    chunks = re.split(r"\s*(?:[,;]|\.(?:\s|$)|\band then\b|\bthen\b)\s*", text)
    clauses: list[str] = []
    for chunk in chunks:
        chunk = chunk.strip()
        if not chunk:
            continue
        # Don't split inside a payload ("type hello and open sesame").
        m = PAYLOAD_MARKERS.search(chunk)
        cut = m.start() if m else None
        t = TELL_THAT.search(chunk)
        if t:
            t_cut = t.end()
            cut = t_cut if cut is None else min(cut, t_cut)
        head, tail = (chunk[:cut], chunk[cut:]) if cut is not None else (chunk, "")
        # "save in my downloads": after my/the/to/in a verb-word is a thing, not a new step
        parts = re.split(rf"(?<!\bdouble)(?<!\bright)(?<!\bmy)(?<!\bthe)(?<!\bto)(?<!\bin)(?<!\binto)(?<!\byour)"
                         rf"(?<!\ba)(?<!\ban)"
                         rf"\s+(?:and\s+)?(?={CLAUSE_VERBS}\b)", head)
        if tail and re.match(r"(?:type|remind|write|draft|prepare)\b", tail) and head.strip():
            parts.append(tail)  # "open notepad and type hello": typing is its own step
        elif tail:
            parts[-1] = (parts[-1] + " " + tail).strip()
        clauses.extend(p.strip() for p in parts if p.strip())
    return [c for c in (clean(c) for c in clauses) if c]


LOCATION_NOISE = re.compile(r"\s+(?:in|on|from)\s+(?:my|this|the)\s+(?:pc|computer|laptop|system|machine|device)\b")


def clean(clause: str) -> str:
    prev = None
    while prev != clause:
        prev = clause
        clause = FILLER.sub("", clause).strip()
    clause = LOCATION_NOISE.sub("", clause)  # "open word in my pc" -> "open word"
    clause = re.sub(r"\s+for me$", "", clause)
    return re.sub(r"\s+(?:and|please)$", "", clause).strip(" .")


def extract_date(q: str) -> tuple[str, str | None]:
    for pattern, label in DATE_WORDS:
        if pattern.search(q):
            return " ".join(pattern.sub(" ", q).split()), label
    return q, None


def keys_from_speech(k: str) -> str:
    k = re.sub(r"\s+plus\s+|\s*\+\s*", "+", k.strip())
    k = re.sub(r"\b(?:the|key|keys|button)\b", "", k).strip()
    return "+".join(k.split()) if "+" not in k else k.replace(" ", "")


MESSAGE = r"(?:message|email|e-mail|mail|text|note)"


WEB_PLACES = r"(?:google images|google maps|google|youtube|wikipedia|amazon|flipkart|maps|the web|the internet|internet|online|web)"
SITES = (r"youtube|yt|gmail|google|wikipedia|github|facebook|instagram|linkedin|twitter|amazon|flipkart|netflix|"
         r"google maps|google drive|whatsapp web|google news|chatgpt")


GENERIC_SONG = re.compile(r"^(?:(?:a|an|some|any|the|me|my)\s+)*(?:nice\s+|good\s+|new\s+|latest\s+|popular\s+)?"
                          r"(?:song|songs|music|video|videos|track|something|anything)$")


def play_query(q: str) -> str:
    """'a song' -> 'popular songs'; 'a song by arijit singh' -> 'arijit singh songs'; else as said."""
    q = re.sub(r"\s+(?:on|in|from|using)\s+(?:youtube|the browser|chrome|edge)$", "", q.strip())
    if GENERIC_SONG.match(q):
        return "popular songs"
    m = re.match(r"^(?:(?:a|an|some|any|the)\s+)?(?:songs?|music|videos?)\s+(?:by|of|from|sung by)\s+(?P<x>.+)$", q)
    if m:
        return f"{m['x']} songs"
    # "a song stonkzz" / "the song called believer" / "song shape of you" -> just the name
    return re.sub(r"^(?:(?:a|an|some|any|the|me)\s+)*(?:song|songs|music|video|track)\s+(?:called\s+|named\s+)?",
                  "", q).strip() or "popular songs"


def parse_web(c: str, ctx: dict | None = None) -> list[Step] | None:
    """Internet features: they open in the browser and only work while the PC is online."""
    ctx = {} if ctx is None else ctx
    # "play a song" / "play shape of you" / "play arijit singh songs on youtube" / "watch cat videos"
    m = re.match(r"^(?:play|watch|listen to|put on|sing)\s+(?P<q>.+)$", c)
    if m and not re.search(r"\b(?:in|on|with)\s+(?:vlc|media player|spotify|groove)\b", c):
        return [("play_youtube", {"query": play_query(m["q"])})]
    # after "open youtube": "search shape of you" searches YouTube, not your files
    site = ctx.get("site")
    if site:
        m = re.match(r"^(?:search|search for|find|look for|look up|type)\s+(?P<q>.+)$", c)
        if m and not _NOT_WEB.search(c):
            return [("web_search", {"query": m["q"], "site": site})]
    m = (re.match(rf"^(?:search|look up|find)\s+(?:on\s+|in\s+)?(?P<s>{WEB_PLACES})\s+for\s+(?P<q>.+)$", c)
         or re.match(rf"^(?:search(?:\s+for)?|look up|find)\s+(?P<q>.+?)\s+(?:on|in|using)\s+(?P<s>{WEB_PLACES})$", c)
         or re.match(r"^(?P<s>google)\s+(?!chrome\b|maps\b|drive\b|news\b)(?P<q>.+)$", c)
         or re.match(rf"^search\s+(?P<s>{WEB_PLACES})\s+(?P<q>.+)$", c)
         or re.match(r"^(?:search(?:\s+for)?|look up|find)\s+(?P<q>.+?)\s+(?P<s>online)$", c))
    if m:
        q, site = m["q"], m["s"]
        pic = picture_subject(q)  # "search google for car images" -> Google Images for "car"
        if pic:
            q, site = pic, "images"
        return [("web_search", {"query": q, "site": site})]
    m = re.match(rf"^(?:open|go to|visit|launch|show me)\s+(?:the\s+)?(?:website\s+)?(?P<w>(?:{SITES})|"
                 r"(?:https?://)?[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|in|io|edu|gov|co|ai|dev|app)(?:/\S*)?)"
                 r"(?:\s+website|\s+site)?$", c)
    if m:
        return [("open_website", {"site": m["w"]})]
    return None


PIC = r"(?:images?|pictures?|photos?|pics?|wallpapers?)"
ORD = r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th)?)"
_ORD_N = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7,
          "eighth": 8, "ninth": 9, "tenth": 10}
_NOT_WEB = re.compile(r"\b(?:my|folder|file|files|documents|downloads folder)\b")


def ordinal(word: str | None) -> int:
    if not word:
        return 1
    m = re.match(r"\d+", word)
    return int(m.group()) if m else _ORD_N.get(word, 1)


def picture_subject(text: str) -> str | None:
    """'car images' / 'pictures of a red car' / 'cat photo' -> the subject, else None."""
    t = text.strip()
    m = re.match(rf"^(?:some\s+|an?\s+|the\s+)?{PIC}\s+of\s+(?:an?\s+|the\s+|some\s+)?(?P<q>.+)$", t) or \
        re.match(rf"^(?:some\s+|an?\s+|the\s+)?(?P<q>.+?)\s+{PIC}$", t)
    if not m:
        return None
    q = re.sub(r"^(?:on\s+|in\s+)?google(?:\s+images)?\s+(?:for\s+)?", "", m["q"]).strip()
    q = re.sub(r"\s+(?:from|on|in|using)\s+(?:google(?:\s+images)?|the internet|internet|the web|online)$", "", q)
    return q or None


def parse_pictures(c: str, ctx: dict) -> list[Step] | None:
    """Google Images: search, select picture N, save it to Downloads - in the browser, like a person."""
    where = r"(?:\s+(?:from|on|in|using)\s+(?:google(?:\s+images)?|the internet|internet|the web|online))?"
    to_dl = r"(?:\s+(?:to|in|into|on)\s+(?:my\s+|the\s+)?(?:downloads?|download folder|pc|computer|laptop)" \
            r"(?:\s+folder)?)?"
    # "download a car image" / "save the second picture of a tiger to my downloads"
    m = re.match(rf"^(?:download|save|get|grab)\s+(?:me\s+)?(?:an?\s+|the\s+|some\s+|one\s+)?(?:(?P<o>{ORD})\s+)?"
                 rf"(?P<q>(?:{PIC}\s+of\s+.+?|.+?\s+{PIC})){where}{to_dl}$", c)
    if m and not re.match(rf"^(?:it|that|this|them|one)\b", m["q"]):
        q = picture_subject(m["q"])
        if q:
            steps: list[Step] = [] if ctx.get("query") == q else [("web_search", {"query": q, "site": "images"})]
            ctx.update(query=q, web=True, downloaded=True)
            return steps + [("download_image", {"query": q, "which": ordinal(m["o"])})]
    # "go to car images" / "search pictures of tigers" / (after "open google") "type car images"
    m = re.match(r"^(?P<v>search|look|find|show me|show|get|type|go to|open)\s+(?:for\s+|up\s+)?(?P<rest>.+)$", c)
    if m:
        q = picture_subject(m["rest"])
        web_ok = ctx.get("web") or (m["v"] not in ("type", "open") and not _NOT_WEB.search(c))
        if q and web_ok:
            ctx.update(query=q, web=True, downloaded=False)
            return [("web_search", {"query": q, "site": "images"})]
    if not ctx.get("query"):
        return None
    # "select the image" / "choose the second one" / "click on the 3rd picture"
    m = re.match(rf"^(?:select|choose|pick|click(?:\s+on)?|open)\s+(?:the\s+|an?\s+|one\s+)?(?:(?P<o>{ORD})\s+)?"
                 rf"(?:{PIC}|one|result)(?:\s+(?:from|on|of)\s+.+)?$", c)
    if m:
        ctx["which"] = ordinal(m["o"])
        return []  # remembered; "download it" will use it
    # "download it" / "save it in my downloads" / "download the first one"
    m = re.match(rf"^(?:download|save|get|grab|keep)(?:\s+(?:it|that|this|that one|this one|one|them|"
                 rf"the\s+(?:(?P<o>{ORD})\s+)?(?:one|{PIC})|(?:an?\s+|one\s+)?{PIC}|(?P<o2>{ORD})\s+(?:one|{PIC})))?"
                 rf"{to_dl}$", c)
    if m:
        which = ordinal(m["o"] or m["o2"]) if (m["o"] or m["o2"]) else ctx.get("which", 1)
        if ctx.get("downloaded") and not (m["o"] or m["o2"]):
            return []  # "...and save it in my downloads" after the download: already there
        ctx.update(downloaded=True)
        return [("download_image", {"query": ctx["query"], "which": which})]
    return None


NUM = r"(\d+)\s*(?:%|percent|per cent)?"


def _n(m) -> str | None:
    """The number in a volume/brightness match (whichever alternative matched)."""
    return next((g for g in m.groups() if g and g.isdigit()), None)


def parse_actions(c: str, ctx: dict) -> list[Step] | None:
    """Media, PC settings, files, WhatsApp, documents, timers, YouTube channels, web pages."""
    # ---- media
    if re.match(r"^(?:pause|stop)(?:\s+(?:the|this|my))?(?:\s+(?:song|music|video|playback|it|that))?$", c):
        return [("media", {"action": "pause"})]
    if re.match(r"^(?:resume|continue|unpause)(?:\s+(?:the|my))?(?:\s+(?:song|music|video|playing|it))?$|"
                r"^play\s+(?:it|it again|again)$", c):
        return [("media", {"action": "play"})]
    if re.match(r"^(?:(?:play|go to)\s+)?(?:the\s+)?(?:next|skip)(?:\s+(?:the\s+)?(?:song|track|video|one|this|it))?$|"
                r"^skip\s+(?:this|it|the)\s+(?:song|track|video)$", c):
        return [("media", {"action": "next"})]
    if re.match(r"^(?:(?:play|go to)\s+)?(?:the\s+)?(?:previous|prev|last)\s+(?:song|track|video)$|^previous$", c):
        return [("media", {"action": "previous"})]

    # ---- volume and brightness
    m = re.match(r"^(?:(?:set|put|turn)\s+)?(?:the\s+)?(?P<k>volume|sound|brightness)\s+(?:at|to)\s+"
                 r"(?P<w>half|full|max|maximum|zero|minimum|fifty percent)$", c)
    if m:
        v = {"half": "50", "fifty percent": "50", "full": "100", "max": "100", "maximum": "100"}.get(m["w"], "0")
        return [("system", {"action": "set_brightness" if m["k"] == "brightness" else "set_volume", "value": v})]
    m = re.match(rf"^(?:set\s+)?(?:the\s+)?(?:volume|sound)\s+(?:to|at)\s+{NUM}$|^(?:set\s+)?(?:the\s+)?volume\s+{NUM}$", c)
    if m:
        return [("system", {"action": "set_volume", "value": _n(m)})]
    m = re.match(rf"^(?:(?:turn|make|put)\s+)?(?:the\s+)?(?:volume|sound|it)\s+(?P<d>up|down|louder|quieter|higher|lower)"
                 rf"(?:\s+(?:by\s+)?{NUM})?$|^(?P<d2>increase|decrease|raise|lower|reduce)\s+(?:the\s+)?(?:volume|sound)"
                 rf"(?:\s+by\s+{NUM})?$|^(?P<d3>louder|quieter|softer)$", c)
    if m:
        d = m["d"] or m["d2"] or m["d3"]
        up = d in ("up", "louder", "higher", "increase", "raise")
        return [("system", {"action": "volume_up" if up else "volume_down", "value": _n(m) or "10"})]
    m = re.match(rf"^(?:increase|raise|reduce|decrease|lower)\s+(?:the\s+)?(?:volume|sound)\s+to\s+{NUM}$", c)
    if m:
        return [("system", {"action": "set_volume", "value": _n(m)})]
    m = re.match(r"^(?P<a>mute|unmute)(?:\s+(?:the\s+)?(?:sound|volume|audio|pc|computer|laptop|it|speakers?))?$", c)
    if m:
        return [("system", {"action": m["a"]})]
    m = re.match(rf"^(?:set\s+)?(?:the\s+)?(?:screen\s+)?brightness\s+(?:to\s+)?{NUM}$|"
                 rf"^(?:increase|decrease|raise|lower|reduce|set)\s+(?:the\s+)?(?:screen\s+)?brightness\s+to\s+{NUM}$", c)
    if m:
        return [("system", {"action": "set_brightness", "value": _n(m)})]
    m = re.match(rf"^(?:(?:turn|make)\s+)?(?:the\s+)?(?:screen\s+)?brightness\s+(?P<d>up|down|higher|lower)(?:\s+(?:by\s+)?{NUM})?$|"
                 rf"^(?P<d2>increase|decrease|raise|lower|reduce)\s+(?:the\s+)?(?:screen\s+)?brightness(?:\s+by\s+{NUM})?$|"
                 r"^(?P<d3>dim|brighten)\s+(?:the\s+)?screen$|^make\s+the\s+screen\s+(?P<d4>brighter|darker|dimmer)$", c)
    if m:
        d = m["d"] or m["d2"] or m["d3"] or m["d4"]
        up = d in ("up", "higher", "increase", "raise", "brighten", "brighter")
        return [("system", {"action": "brightness_up" if up else "brightness_down", "value": _n(m) or "20"})]

    # ---- PC
    if re.match(r"^(?:take|capture|grab|save|make)\s+(?:a\s+)?(?:screenshot|screen\s*shot|screen capture|snapshot)"
                r"(?:\s+of\s+(?:the|my|this)\s+screen)?$|^screenshot$", c):
        return [("system", {"action": "screenshot"})]
    if re.match(r"^lock\s+(?:my\s+|the\s+|this\s+)?(?:pc|computer|laptop|screen|system)$|^lock$", c):
        return [("system", {"action": "lock"})]
    if re.match(r"^(?:what(?:'s| is)\s+(?:my\s+|the\s+)?)?battery(?:\s+(?:level|status|percentage|left|charge))?$|"
                r"^how much (?:battery|charge)(?: is left| do i have)?$|^(?:check|show)\s+(?:the\s+)?battery$", c):
        return [("system", {"action": "battery"})]
    if re.match(r"^(?:what(?:'s| is)\s+)?(?:the\s+)?time(?:\s+now|\s+is it)?$|^what time is it(?: now)?$|"
                r"^(?:tell me|say)\s+the\s+time$", c):
        return [("system", {"action": "time"})]
    if re.match(r"^(?:what(?:'s| is)\s+)?(?:the\s+|today'?s\s+)?(?:date|day)(?:\s+today)?$|^what day is (?:it|today)$", c):
        return [("system", {"action": "date"})]
    if re.match(r"^(?:cancel|stop|abort)\s+(?:the\s+)?(?:shut\s*down|restart|reboot)$", c):
        return [("system", {"action": "cancel_shutdown"})]
    pc = r"(?:\s+(?:my|the|this))?(?:\s+(?:pc|computer|laptop|system))?$"
    if re.match(rf"^(?:shut\s*down|turn off|switch off|power off|shutdown){pc}", c):
        return [("power", {"action": "shutdown"})]
    if re.match(rf"^(?:restart|reboot){pc}", c):
        return [("power", {"action": "restart"})]
    if re.match(rf"^(?:put\s+(?:my\s+|the\s+|this\s+)?(?:pc|computer|laptop)\s+to\s+sleep|sleep{pc})", c):
        return [("power", {"action": "sleep"})]
    if re.match(r"^(?:sign|log)\s*(?:out|off)$", c):
        return [("power", {"action": "sign_out"})]

    # ---- files (the one you just found)
    it = r"(?:it|that|this|the file|that file|this file)"
    m = re.match(rf"^rename\s+{it}\s+(?:to|as)\s+(?P<n>.+)$", c)
    if m:
        return [("rename_file", {"new_name": m["n"]})]
    m = re.match(rf"^(?P<v>move|copy)\s+{it}\s+(?:to|into|in)\s+(?:my\s+|the\s+)?(?P<f>.+?)(?:\s+folder)?$", c)
    if m:
        return [("move_file" if m["v"] == "move" else "copy_file", {"folder": m["f"]})]
    if re.match(rf"^(?:zip|compress)(?:\s+(?:{it}|the folder|this folder))?$", c):
        return [("zip_file", {"path": "folder" if "folder" in c else "last"})]
    if re.match(rf"^(?:delete|remove|trash|bin)\s+{it}$", c):
        return [("delete_file", {})]

    # ---- WhatsApp
    m = re.match(r"^(?P<send>send\s+)?(?:a\s+)?whatsapp(?:\s+message)?\s+(?:to\s+)?(?P<to>[a-z][\w.-]*)\s+"
                 r"(?:saying|that says|that)\s+(?P<b>.+)$", c) or \
        re.match(r"^(?P<send>send\s+)?(?:message|text|tell|msg)\s+(?P<to>[a-z][\w.-]*)\s+on\s+whatsapp\s+"
                 r"(?:saying|that says|that)\s+(?P<b>.+)$", c)
    if m:
        steps: list[Step] = [("whatsapp_message", {"to": m["to"], "text": m["b"]})]
        return steps + ([("send_message", {})] if m["send"] else [])

    # ---- documents and sheets (written by the local AI)
    m = re.match(r"^(?:write|draft|create|make|prepare|type)\s+(?:me\s+)?(?:a\s+|an\s+)?(?P<t>.+?)\s+(?:in|on|using)\s+"
                 r"(?:ms\s+|microsoft\s+)?word$", c) or \
        re.match(r"^(?:write|draft|prepare)\s+(?:me\s+)?(?:a|an)\s+(?P<t>(?:\w+\s+){0,3}(?:letter|application|essay|"
                 r"story|poem|speech|report|notes?|resume|cv|article|paragraph|summary)\b.*)$", c)
    if m:
        return [("write_document", {"topic": m["t"]})]
    m = re.match(r"^(?:make|create|build|prepare)\s+(?:me\s+)?(?:a\s+|an\s+)?(?:excel\s+)?(?P<t>(?:sheet|spreadsheet|"
                 r"table|timetable|time table|list)\s+(?:of|for|with|about)\s+.+?)(?:\s+in\s+excel)?$", c) or \
        re.match(r"^(?:make|create|put|prepare)\s+(?:me\s+)?(?:a\s+|an\s+)?(?P<t>.+?)\s+in(?:to)?\s+(?:an?\s+)?excel"
                 r"(?:\s+sheet)?$", c)
    if m:
        return [("make_spreadsheet", {"topic": m["t"]})]

    # ---- timers and reminders
    unit = r"(?P<u>seconds?|secs?|minutes?|mins?|hours?|hrs?)"
    amount = r"(?P<n>\d+(?:\.\d+)?|a|an|one|half an?)"
    m = re.match(rf"^(?:set|start|put)\s+(?:a\s+|an\s+)?(?:timer|alarm)\s+(?:for\s+)?{amount}\s*{unit}"
                 rf"(?:\s+(?:for|to|called)\s+(?P<l>.+))?$", c) or \
        re.match(rf"^(?:set\s+|start\s+)?(?:a\s+|an\s+)?{amount}[\s-]*{unit}\s+timer(?:\s+(?:for|to|called)\s+(?P<l>.+))?$", c)
    if m:
        n = {"a": 1, "an": 1, "one": 1, "half a": 0.5, "half an": 0.5}.get(m["n"]) or float(m["n"])
        mins = n / 60 if m["u"].startswith("s") else n * 60 if m["u"].startswith("h") else n
        return [("set_timer", {"minutes": round(mins, 3), "label": m["l"] or ""})]
    m = re.match(r"^remind\s+me\s+(?:to\s+|about\s+)?(?P<t>.+?)\s+(?P<w>(?:at|in|tomorrow|tonight|by)\b.+)$", c) or \
        re.match(r"^remind\s+me\s+(?P<w>(?:at|in|tomorrow|tonight)\b.+?)\s+(?:to|about)\s+(?P<t>.+)$", c)
    if m:
        return [("set_reminder", {"text": m["t"], "at": m["w"]})]
    if re.match(r"^(?:list|show|what are|read)\s+(?:my\s+|the\s+)?(?:timers|reminders|alarms)(?:\s+and\s+\w+)?$", c):
        return [("list_reminders", {})]
    if re.match(r"^(?:cancel|clear|delete|remove|stop)\s+(?:all\s+)?(?:my\s+|the\s+)?(?:timers?|reminders?|alarms?)"
                r"(?:\s+and\s+\w+)?$", c):
        return [("cancel_reminders", {})]

    # ---- YouTube channels and web pages (the assistant browser)
    m = re.match(r"^(?:subscribe)\s+to\s+(?!it$|this|that|the channel|him$|her$|them$)(?P<n>.+?)(?:'s)?"
                 r"(?:\s+(?:youtube\s+)?channel)?(?:\s+on\s+youtube)?$", c)
    if m:
        ctx["web"] = True
        return [("youtube_channel", {"name": m["n"]}), ("web_click", {"text": "Subscribe"})]
    if re.match(r"^subscribe(?:\s+to\s+(?:it|this|that|the channel|this channel|him|her|them))?$", c):
        return [("web_click", {"text": "Subscribe"})]
    m = re.match(r"^(?:open|go to|show me|visit|find)\s+(?:the\s+)?(?P<n>.+?)(?:'s)?\s+(?:youtube\s+)?channel"
                 r"(?:\s+on\s+youtube)?$", c)
    if m:
        ctx["web"] = True
        return [("youtube_channel", {"name": m["n"]})]
    if re.match(r"^(?:read|what does)\s+(?:this|the)\s+(?:web\s*)?page(?:\s+say)?$|^what(?:'s| is) on (?:this|the) page$", c):
        return [("web_read", {})]
    if ctx.get("web"):
        m = re.match(r"^(?:click|tap|press|select)\s+(?:on\s+)?(?:the\s+)?(?P<t>.+?)(?:\s+(?:button|link|tab|option))?$", c)
        if m:
            return [("web_click", {"text": m["t"]})]
        m = re.match(r"^type\s+(?P<t>.+?)\s+(?:in|into)\s+(?:the\s+)?(?P<f>[\w\s]+?)\s*(?:box|bar|field)$", c)
        if m:
            return [("web_type", {"text": m["t"], "field": m["f"], "enter": True})]
    return None


DRAWABLE = r"(?:house|home|hut|car|tree|sun|star|heart|circle|square|rectangle|triangle|smiley(?: face)?|person|" \
           r"stick (?:man|figure)|line)"


def parse_draw(c: str) -> list[Step] | None:
    m = re.match(r"^(?:draw|sketch|paint)\s+(?:me\s+)?(?:a\s+|an\s+|the\s+|some\s+)?(?P<s>.+?)"
                 r"(?:\s+(?:in|on|using|with)\s+(?:ms\s+|microsoft\s+)?paint)?$", c)
    # translated speech often says "make a house" for "draw a house"
    m = m or re.match(rf"^(?:make|create)\s+(?:a\s+|an\s+)?(?:picture of\s+(?:a\s+|an\s+)?)?(?P<s>{DRAWABLE})"
                      r"(?:\s+(?:in|on|using)\s+(?:ms\s+|microsoft\s+)?paint)?$", c)
    return [("draw", {"shape": m["s"]})] if m else None


def parse_clause(c: str, ctx: dict | None = None) -> list[Step] | None:
    ctx = {} if ctx is None else ctx
    pics = parse_pictures(c, ctx)
    if pics is not None:
        return pics
    draw = parse_draw(c)
    if draw:
        return draw
    acts = parse_actions(c, ctx)
    if acts:
        return acts
    web = parse_web(c, ctx)
    if web:
        return web

    m = re.match(r"^(?:read|describe)\s+(?:the\s+|my\s+|this\s+)?screen$|^what(?:'s| is) on (?:the |my )?screen$", c)
    if m:
        return [("read_screen", {})]

    m = re.match(r"^(?:open|go to|show(?: me)?)\s+(?:up\s+)?(?:my\s+|the\s+)?(?P<n>.+?)\s+folder$", c) or \
        re.match(r"^open\s+(?:the\s+)?folder\s+(?:called\s+|named\s+)?(?P<n>.+)$", c)
    if m:
        return [("open_folder", {"name": m["n"]})]

    if re.match(r"^open\s+(?:it|that|this|the file|that file|this file|the document|the report)$", c):
        return [("open_file", {"path": "last"})]

    # "open my ohms law report" / "pull up yesterday's chem notes" -> a file, not an app
    m = re.match(r"^(?:open|pull up|show me|bring up)\s+(?:me\s+)?(?:my\s+|the\s+)?(?P<q>.+?\b(?:report|notes|file|document|doc|"
                 r"assignment|essay|sheet|spreadsheet|presentation|slides|pdf|worksheet|homework))$", c)
    if m:
        q, mod = extract_date(m["q"])
        args = {"query": re.sub(r"^(?:my|the|a)\s+", "", q).strip()}
        if mod:
            args["modified"] = mod
        return [("find_file", args), ("open_file", {"path": "last"})]

    m = re.match(r"^(?:find|locate|search for|look for)\s+(?:me\s+)?(?P<q>.+?)"
                 r"(?:\s+in\s+(?:my\s+|the\s+)?(?P<f>[\w\s-]+?)\s+folder)?$", c)
    if m:
        q, mod = extract_date(m["q"])
        q = re.sub(r"^(?:my|the|a)\s+", "", q).strip()
        args: dict = {"query": q}
        if mod:
            args["modified"] = mod
        if m["f"]:
            args["folder"] = m["f"]
        return [("find_file", args)]

    m = re.match(r"^copy\s+(?:the\s+)?(?:(?P<w>final|last|first|second|third|fourth|fifth|\d+(?:st|nd|rd|th)?)\s+)?"
                 r"table(?:\s+(?:from|in)\s+(?:it|the file|the report))?$", c)
    if m:
        return [("copy_table", {"which": m["w"] or "final"})]
    if re.match(r"^copy(?:\s+(?:it|that|this|the selection|selection))?$", c):
        return [("press_keys", {"keys": "ctrl+c"})]

    # "mail the second table to priya" / "send the final table to arjun"
    m = re.match(r"^(?:mail|email|e-mail|send)\s+(?:the\s+)?(?:(?P<w>final|last|first|second|third|fourth|fifth|"
                 r"\d+(?:st|nd|rd|th)?)\s+)?table\s+(?:from\s+it\s+)?to\s+(?P<to>.+)$", c)
    if m:
        return [("copy_table", {"which": m["w"] or "final"}), ("compose_message", {"to": m["to"], "body": "clipboard"})]

    m = re.match(rf"^paste\s+(?:it\s+|that\s+|this\s+|the table\s+)?(?:in|into|to)\s+(?:a\s+)?(?:new\s+)?{MESSAGE}"
                 r"(?:\s+draft)?\s+(?:for|to)\s+(?P<to>.+)$", c)
    if m:
        return [("compose_message", {"to": m["to"], "body": "clipboard"})]
    if re.match(r"^paste(?:\s+(?:it|that|this|here))?$", c):
        return [("press_keys", {"keys": "ctrl+v"})]

    m = re.match(rf"^(?P<v>write|draft|compose|create|start|make|send)\s+(?:a\s+|an\s+)?(?:new\s+)?{MESSAGE}"
                 r"(?:\s+draft)?\s+(?:to|for)\s+(?P<to>.+?)(?:\s+(?:saying|that says|with the text)\s+(?P<b>.+))?$", c)
    if m:
        steps: list[Step] = [("compose_message", {"to": m["to"], "body": m["b"] or "clipboard"})]
        if m["v"] == "send":
            steps.append(("send_message", {}))
        return steps

    # "tell arjun that the lab moved to 3pm" / "let priya know the lab moved" / "text arjun saying hi"
    m = re.match(r"^(?:tell|message|text|email|e-mail|inform|let)\s+(?P<to>[a-z][\w.-]*)\s+"
                 r"(?:know(?:\s+that)?|that|saying)\s+(?P<b>.+)$", c)
    if m:
        return [("compose_message", {"to": m["to"], "body": m["b"]})]

    # "send arjun a message saying hi"
    m = re.match(rf"^send\s+(?P<to>[a-z][\w.-]*)\s+(?:a\s+|an\s+)?{MESSAGE}\s+(?:saying|that says)\s+(?P<b>.+)$", c)
    if m:
        return [("compose_message", {"to": m["to"], "body": m["b"]}), ("send_message", {})]

    if re.match(rf"^send(?:\s+(?:it|that|this|the {MESSAGE}|the draft))?(?:\s+now)?$", c):
        return [("send_message", {})]

    m = re.match(r"^(?P<k>double |right )?(?:click|tap|select|press on)\s+(?:on\s+)?(?:the\s+)?(?P<t>.+?)"
                 r"(?:\s+(?:button|link|tab|icon|option))?$", c)
    if m:
        args = {"text": m["t"]}
        if m["k"] == "double ":
            args["double"] = True
        if m["k"] == "right ":
            args["right"] = True
        return [("click_text", args)]

    m = re.match(r"^type\s+(?P<t>.+?)(?P<e>\s+and\s+press\s+enter)?$", c)
    if m:
        return [("type_text", {"text": m["t"], "enter": bool(m["e"])})]

    m = re.match(r"^press\s+(?P<k>.+)$", c)
    if m:
        return [("press_keys", {"keys": keys_from_speech(m["k"])})]

    m = re.match(r"^scroll\s+(?P<d>up|down)(?:\s+(?:by\s+)?(?P<n>\d+))?", c)
    if m:
        return [("scroll", {"direction": m["d"], "amount": int(m["n"] or 5)})]

    m = re.match(r"^wait(?:\s+(?:for\s+)?(?P<n>\d+(?:\.\d+)?)\s*(?:seconds?|secs?)?)?$", c)
    if m:
        return [("wait", {"seconds": float(m["n"] or 2)})]

    if re.match(r"^save(?:\s+(?:it|this|that|the file|the document|the note|my work))?$", c):
        return [("press_keys", {"keys": "ctrl+s"})]

    if re.match(r"^close\s+(?:this|the|it)?\s*(?:window|app|tab)?$", c):
        return [("press_keys", {"keys": "alt+f4"})]

    m = re.match(r"^(?:open|launch|start|run)\s+(?:up\s+)?(?:the\s+|my\s+)?(?P<a>[\w\s.-]+?)(?:\s+app)?$", c)
    if m and " and " not in f" {m['a']} " and len(m["a"].split()) <= 4:
        return [("open_app", {"name": m["a"]})]

    return None


def plan(command: str) -> list[Step] | None:
    clauses = split_clauses(normalize(command))
    if not clauses:
        return None
    steps: list[Step] = []
    ctx: dict = {}
    for c in clauses:
        parsed = parse_clause(c, ctx)
        if parsed is None:
            return None  # partial understanding is worse than none: hand the whole thing to the LLM
        for name, args in parsed:
            if name == "type_text" and steps and steps[-1][0] == "open_website" \
                    and steps[-1][1].get("site") in ("google", "youtube", "wikipedia", "amazon", "flipkart"):
                # "open google and type best physics books" -> a Google search for it
                steps[-1] = ("web_search", {"query": args["text"], "site": steps[-1][1]["site"]})
                continue
            if name in ("web_search", "play_youtube") and steps and steps[-1][0] == "open_website" and \
                    steps[-1][1].get("site") in ("google", "youtube", "yt"):
                steps.pop()  # the search / video opens the site anyway
            if name in ("open_website", "web_search"):
                ctx["web"] = True
                site = args.get("site")
                if name == "open_website" and site in ("google", "youtube", "wikipedia", "amazon", "flipkart"):
                    ctx["site"] = site
            steps.append((name, args))
    if not steps:
        return None
    first_draw = next((i for i, (n, _) in enumerate(steps) if n == "draw"), None)
    if first_draw is not None and not any(n == "open_app" and "paint" in a.get("name", "")
                                          for n, a in steps[:first_draw]):
        steps.insert(first_draw, ("open_app", {"name": "paint"}))  # "draw a house" -> open Paint first
    return steps
