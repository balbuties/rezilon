"""Everything Reze can do on your PC.

Nothing here deletes, sends or buys, and no text from the model reaches a shell.
Each tool returns (worked, message).
"""

import ctypes
import difflib
import json
import os
import random
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path

from PIL import ImageGrab

import places
import script
import sums
import windows

NOTES = places.DATA / "notes" / "notes.md"
SHOTS = places.DATA / "screenshots"
HOME = Path.home()
SEARCH_DIRS = ["Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos",
               "OneDrive/Desktop", "OneDrive/Documents", "OneDrive/Pictures"]
SKIP_DIRS = {"node_modules", ".git", ".venv", "__pycache__", "AppData"}
READABLE = {".txt", ".md", ".log", ".csv", ".json", ".py", ".js", ".html", ".css", ".srt"}
# Documents and media only, so she can never launch a program or script this way.
OPENABLE = {".txt", ".md", ".pdf", ".docx", ".xlsx", ".pptx", ".csv", ".png", ".jpg",
            ".jpeg", ".gif", ".webp", ".mp3", ".wav", ".flac", ".mp4", ".mkv", ".mov"}
NO_WINDOW = 0x08000000
YT_MUSIC = r"[\s,]*(?:on|from|in|off|using) (?:youtube|yt) music"
# "Play" can also mean something other than music; then the brain decides.
NOT_MUSIC = r"(it|that|this|again|dead|along|nice|fair|around|with (me|you|us)|(a |the |some |any |my )?(video )?games?|.*\b(a game|games?|chess|cards|hide and seek|truth or dare) with (me|you|us)|(the )?(next|previous|last)( (one|song|track))?|.*\b(video|movie|film|trailer|episode|stream)s?\b.*)"
STARTING = ["Coming right up.", "Opening it now."]      # both from script.OPENED, so already recorded


def _schema(name, description, /, **params):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object",
                       "properties": {k: {"type": t, "description": d} for k, (t, d) in params.items()},
                       "required": list(params)}}}


SCHEMAS = [
    _schema("open_app", "Open an installed app or game. If it is already open, this brings it to the front and enlarges it.", name=("string", "App name, e.g. Discord")),
    _schema("play_music", "Play a song, artist, album or kind of music on YouTube Music. Always use this for music.",
            query=("string", "Song and artist, or the kind of music")),
    _schema("play_youtube", "Find a video on YouTube and play it in the browser. Only for videos, not for music.",
            query=("string", "Video to search for")),
    _schema("take_screenshot", "Save a picture of the screen. You cannot see the picture."),
    _schema("find_files", "Find the user's files by words in the file name.",
            query=("string", "Words from the file name")),
    _schema("open_file", "Open a document, picture, song or video.",
            path=("string", "Full path returned by find_files")),
    _schema("read_file", "Read a text file so you can answer questions about it.",
            path=("string", "Full path returned by find_files")),
    _schema("add_note", "Save a note for the user.", text=("string", "The note")),
    _schema("read_notes", "Read the user's most recent notes."),
    _schema("calculate", "Work out a sum exactly. Always use this for any arithmetic.",
            expression=("string", "Only numbers and + - * / ( ), like 12*12 or 3*450+99")),
    _schema("set_timer", "Start a countdown timer.",
            minutes=("number", "Length in minutes; 0.5 is 30 seconds"),
            label=("string", "What it is for, or 'timer'")),
]


class Tools:
    def __init__(self, on_timer):
        self.on_timer = on_timer
        self._apps, self.detail, self._played = None, None, False
        self.on_music = lambda: None
        self.anything = ["lofi chill"]      # what "play some music" may pick from; see config.toml
        self.timers = {}         # number: (label, when it ends, the timer itself)
        self._apps_lock = threading.Lock()

    def run(self, name, args):
        if name not in {s["function"]["name"] for s in SCHEMAS}:
            return False, f"There is no tool called {name}."
        try:
            return getattr(self, name)(**(args or {}))
        except TypeError:
            return False, f"Wrong details given to {name}."
        except Exception as e:
            return False, f"{name} failed: {e}"

    # --- apps ---
    def apps(self):
        """Installed apps as {lowercase name: (name, id)}, straight from the Start menu."""
        with self._apps_lock:
            if self._apps is None:
                out = subprocess.run(
                    ["powershell", "-NoProfile", "-Command",
                     "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json"],
                    capture_output=True, encoding="utf-8", timeout=30, creationflags=NO_WINDOW)
                found = json.loads(out.stdout)
                self._apps = {a["Name"].lower(): (a["Name"], a["AppID"]) for a in found
                              if "uninstall" not in a["Name"].lower()
                              and not a["AppID"].lower().startswith("http")}
            return self._apps

    def match_app(self, name):
        wanted = re.sub(r"[^\w\s+#.-]", "", name).strip().lower()
        if not wanted:
            return None
        apps = self.apps()
        if wanted in apps:
            return apps[wanted]
        whole = [k for k in apps if re.search(rf"\b{re.escape(wanted)}\b", k)]
        if whole:
            return apps[min(whole, key=len)]
        squashed = {k.replace(" ", ""): k for k in apps}
        close = difflib.get_close_matches(wanted.replace(" ", ""), squashed, n=1, cutoff=0.8)
        return apps[squashed[close[0]]] if close else None

    def open_app(self, name):
        app = self.match_app(name)
        if not app:
            return False, f"No installed app matches '{name}'."
        window, running = windows.find(*app)
        if not window:
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app[1]}"])
            if not running:
                return True, f"Starting {app[0]}. It may take a moment to show up."
            stop = time.monotonic() + 6      # it was tucked away in the tray, so wait for it to come out
            while not window and time.monotonic() < stop:
                time.sleep(0.2)
                window, _ = windows.find(*app)
        if window and windows.enlarge(window):
            return True, f"{app[0]} was already open. It's in front and enlarged now."
        return False, f"{app[0]} is already open, but its window wouldn't come up."

    # --- youtube ---
    def find_video(self, query):
        url = "https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": query})
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
        with urllib.request.urlopen(req, timeout=10) as r:
            page = r.read().decode("utf-8", "replace")
        m = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})"', page)
        return m.group(1) if m else None

    def play_youtube(self, query):
        video = self.find_video(query)
        if not video:
            return False, f"Couldn't find a YouTube video for '{query}'."
        webbrowser.open(f"https://www.youtube.com/watch?v={video}")
        self.on_music()
        return True, f"Opened the top YouTube result for '{query}'."

    # --- youtube music ---
    def find_song(self, query):
        """The best match among songs, as (id, title, artist). Needs no account."""
        ask = {"context": {"client": {"clientName": "WEB_REMIX", "clientVersion": "1.20241201.01.00", "hl": "en"}},
               "query": query, "params": "EgWKAQIIAWoKEAkQBRAKEAMQBA=="}      # songs only
        req = urllib.request.Request("https://music.youtube.com/youtubei/v1/search?prettyPrint=false", json.dumps(ask).encode(),
                                     {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0", "Origin": "https://music.youtube.com"})
        with urllib.request.urlopen(req, timeout=8) as r:
            waiting = [json.load(r)]
        while waiting:
            x = waiting.pop()
            if isinstance(x, dict) and "musicResponsiveListItemRenderer" in x:
                item = x["musicResponsiveListItemRenderer"]
                if video := item.get("playlistItemData", {}).get("videoId"):
                    words = ["".join(r["text"] for r in c["musicResponsiveListItemFlexColumnRenderer"].get("text", {}).get("runs", []))
                             for c in item.get("flexColumns", [])] + ["", ""]
                    return video, words[0], words[1].split(" \u2022 ")[0]
            elif isinstance(x, (dict, list)):
                waiting += reversed(list(x.values()) if isinstance(x, dict) else x)
        return None

    def play_music(self, query):
        q = " ".join(str(query).split())
        q = re.sub(YT_MUSIC + r"\W*$", "", q, flags=re.I)
        q = re.sub(r"^(?:(?:a|an|the|some|any|me|my) )*(?:(?:song|track|music|album|something)s? (?:called|named|by|from|of) |(?:song|track) (?=\w))", "", q, flags=re.I).strip(" .,!?")
        if not q or re.fullmatch(r"(?:(?:a|an|the|some|any|good|nice|random|other|another|different|more|my|favou?rite) )*(?:music|songs?|tunes?|something|anything|one|track)(?: (?:good|nice|else))?", q, re.I):
            q = random.choice(self.anything)
        try:
            song = self.find_song(q)
        except Exception:
            song = None
        if not song:      # YouTube Music may have changed; its own search page always works
            webbrowser.open("https://music.youtube.com/search?" + urllib.parse.urlencode({"q": q}))
            return False, f"Couldn't start '{q}', so YouTube Music's search is open instead."
        video, title, artist = song
        if self._played:                     # her last song may still be on, in another tab
            for up in (0, 2):
                ctypes.windll.user32.keybd_event(0xB2, 0, up, 0)      # the "stop" key for media
            time.sleep(.3)
        self._played = True
        webbrowser.open(f"https://music.youtube.com/watch?v={video}&list=RDAMVM{video}")      # then similar songs
        self.on_music()
        return True, f"Playing {title} by {artist} on YouTube Music."

    # --- screen ---
    def take_screenshot(self):
        SHOTS.mkdir(parents=True, exist_ok=True)
        path = SHOTS / f"{datetime.now():%Y-%m-%d_%H-%M-%S}.png"
        ImageGrab.grab(all_screens=True).save(path)
        return True, f"Saved a screenshot as {path.name} in the screenshots folder."

    # --- files ---
    def find_files(self, query):
        words = re.findall(r"\w+", query.lower())
        if not words:
            return False, "No file name given."
        hits, stop = [], time.monotonic() + 6
        for base in dict.fromkeys((HOME / d).resolve() for d in SEARCH_DIRS):
            for folder, dirs, files in os.walk(base):
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
                hits += [Path(folder) / f for f in files if all(w in f.lower() for w in words)]
                if time.monotonic() > stop:
                    break
        if not hits:
            return False, f"No files found matching '{query}'."
        hits.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return True, "Newest first:\n" + "\n".join(map(str, hits[:5]))

    def _user_file(self, path, allowed):
        p = Path(path).resolve()
        if not any(p.is_relative_to((HOME / d).resolve()) for d in SEARCH_DIRS):
            raise ValueError("that file is outside your personal folders")
        if not p.is_file():
            raise ValueError("that file doesn't exist")
        if p.suffix.lower() not in allowed:
            raise ValueError(f"{p.suffix or 'that'} files aren't allowed here")
        return p

    def open_file(self, path):
        p = self._user_file(path, OPENABLE)
        os.startfile(p)
        return True, f"Opened {p.name}."

    def read_file(self, path):
        p = self._user_file(path, READABLE)
        with open(p, encoding="utf-8", errors="replace") as f:
            text = f.read(5001)
        cut = "\n[Only the first part is shown.]" if len(text) > 5000 else ""
        return True, f"Contents of {p.name}:\n{text[:5000]}{cut}"

    def calculate(self, expression):
        return True, f"{expression} = {sums.say(sums.work_out(sums.to_expression(str(expression)) or str(expression)))}"

    # --- notes and timers ---
    def add_note(self, text):
        NOTES.parent.mkdir(parents=True, exist_ok=True)
        with open(NOTES, "a", encoding="utf-8") as f:
            f.write(f"- {datetime.now():%Y-%m-%d %H:%M}: {' '.join(text.split())}\n")
        return True, "Note saved."

    def read_notes(self):
        if not NOTES.exists():
            return True, "There are no notes yet."
        return True, "\n".join(NOTES.read_text(encoding="utf-8").splitlines()[-10:])

    def set_timer(self, minutes, label="timer"):
        minutes = float(minutes)
        if not 0 < minutes <= 1440:
            return False, "Timers can be up to 24 hours."
        number = max(self.timers, default=0) + 1
        t = threading.Timer(minutes * 60, self._ring, [number, label])
        t.daemon = True
        self.timers[number] = (label, time.time() + minutes * 60, t)
        t.start()
        length = f"{minutes * 60:g} seconds" if minutes < 1 else f"{minutes:g} minute{'s' * (minutes != 1)}"
        return True, f"Timer set for {length}."

    def _ring(self, number, label):
        self.timers.pop(number, None)
        self.on_timer(label)

    def cancel_timer(self, number):
        if found := self.timers.pop(number, None):
            found[2].cancel()

    # --- simple commands that skip the brain ---
    def quick(self, text):
        """Return a spoken reply for an obvious command, or None to let the brain decide."""
        t = re.sub(r"^(hey |hi |ok |okay )?(reze|rezeh|rezzy)?[\s,.!]*", "", text.strip(), flags=re.I)
        t = re.sub(r"^((can|could|will) you |please )+", "", t, flags=re.I)
        t = re.sub(r"[\s,]*(for me|please)?[.!?\s]*$", "", t, flags=re.I)
        if result := sums.answer(t):
            self.detail = None
            return result

        if re.fullmatch(r"take (a |another )?screen ?shot", t, re.I):
            return self._say("take_screenshot", {}, script.SCREENSHOT)
        # Her name can swallow the word "open", leaving just "Discord."
        if app := (self._apps or {}).get(t.lower()):
            return self._open(app)
        if m := (re.fullmatch(r"(?:enlarge|maximi[sz]e|expand) (?:the |my )?([\w .+-]{2,40}?)(?: window| app)?", t, re.I)
                 or re.fullmatch(r"make (?:the |my )?([\w .+-]{2,40}?)(?: window| app)? (?:big|bigger|larger|full ?screen)", t, re.I)):
            if app := self.match_app(m[1]):
                return self._open(app)
        if m := re.fullmatch(r"(?:open|launch|start) ([\w .+-]{2,40})", t, re.I):
            # "open discord and message Sam" is more than one job, so the brain takes it
            if not re.search(r"\b(and|then)\b", m[1], re.I) and (app := self.match_app(m[1])):
                return self._open(app)
        if m := re.fullmatch(r"(?:write down|note down|make a note|take a note|add a note|note)(?: that|:| to)? (.{3,500})", t, re.I):
            return self._say("add_note", {"text": m[1][0].upper() + m[1][1:]}, script.NOTED)
        if m := re.fullmatch(r"(?:open youtube and )?play (?:some |me )*(.{2,100}?)( on youtube)?", t, re.I):
            if m[2] or t.lower().startswith("open youtube "):
                return self._say("play_youtube", {"query": m[1]}, script.PLAYING)
            if app := (self._apps or {}).get(m[1].lower()):      # "play Genshin Impact"
                return self._open(app)
            if not re.fullmatch(NOT_MUSIC, m[1], re.I) and not re.search(r"\b(and|then) (then )?(open|set|take|write|tell|send|start|remind|close)\b", m[1], re.I):
                return self._say("play_music", {"query": m[1]}, script.PLAYING)
        if m := re.fullmatch(r"(?:(?:put|turn) on|i want to (?:hear|listen to)|let'?s (?:hear|listen to)) (?:some |a |an |the )?(.{2,100}?)(" + YT_MUSIC + ")?", t, re.I):
            if m[2] or re.search(r"\b(music|songs?|tunes?|track|album|playlist)\b", m[1], re.I):
                return self._say("play_music", {"query": m[1]}, script.PLAYING)
        if m := re.fullmatch(r"(?:set|start) a (?:timer for )?(\d+)[ -](second|minute|hour)s?(?: timer)?", t, re.I):
            minutes = int(m[1]) * {"second": 1 / 60, "minute": 1, "hour": 60}[m[2].lower()]
            return self._say("set_timer", {"minutes": minutes}, script.TIMER)
        return None

    def _open(self, app):
        said = self._say("open_app", {"name": app[0]}, script.OPENED)
        # Still starting up, so she mustn't say it's done yet
        return random.choice(STARTING) if (self.detail or "").startswith("Starting") else said

    def _say(self, name, args, lines):
        worked, self.detail = self.run(name, args)      # the detail is shown, the line is spoken
        return random.choice(lines if worked else script.FAILED)
