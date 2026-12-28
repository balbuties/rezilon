"""What Reze does: she sleeps until you say "Hey Reze", then listens, thinks and answers.

What you see is in cafe_app.py and the ui folder.
"""

import os
import queue
import random
import re
import threading
import time
from http.server import SimpleHTTPRequestHandler
from pathlib import Path

import faces
import logbook
import memory
import places
import script
from brain import Brain
from feelings import mood_of
from speech import Ears, Voice
from tools import NOTES, Tools
from wake import ASLEEP, BUSY, Listener

ROOT = Path(__file__).parent
UI = ROOT / "ui"


class Reze:
    """Public methods without an underscore can be called by the window."""

    def __init__(self):
        cfg, self._trouble = places.settings()
        idle = cfg["idle"]["unload_after_seconds"]
        self._follow_up = cfg["idle"]["follow_up_seconds"]
        self._idle_after, self._idle_timer = cfg["idle"].get("idle_after_seconds", 30), None
        self._state, self._muted, self._closing, self._last_line = "asleep", False, False, None
        self._events, self._jobs = queue.Queue(), queue.Queue()
        self._quiet, self._sure = None, False
        self._turn = threading.RLock()      # never call the listener while holding this: it calls back here with its own lock
        self._leaving = False       # you said bye while she was busy
        self._sent_off = False      # you put her to sleep yourself, so she frees the memory right away
        self._tools = Tools(on_timer=lambda label: self._jobs.put(("timer", label)))
        self._tools.anything = cfg.get("music", {}).get("anything") or self._tools.anything
        self._brain = Brain(cfg["brain"], self._tools)
        self._tools.on_music = lambda: self._send("music", None)
        self._ears = Ears(idle)
        self._voice = Voice(cfg["voice"], idle, notify=lambda message: self._show("note", message))
        self._voice.on_play = lambda levels: self._send("mouth", levels)
        self._listener = Listener(on_wake=lambda: self._jobs.put(("greet", None)),
                                  on_speech=lambda audio: self._jobs.put(("audio", audio)),
                                  on_quiet=self._gone_quiet, on_name=self._name_heard, on_aside=self._aside)

    # --- to the window ---
    def _send(self, kind, data):
        self._events.put({"kind": kind, "data": data})

    def _show(self, who, text):
        self._send("message", {"who": who, "text": text})

    def _set(self, state):
        with self._turn:                 # one change at a time, so the last one really is the last
            before, self._state = self._state, state
            if before == "asleep" != state:
                logbook.event("woke up")
            elif state == "asleep" != before:
                logbook.event("went to sleep")
            if before == "talking" != state:
                threading.Thread(target=logbook.usage, args=("just answered",), daemon=True).start()
            if before == "asleep" != state or state == "listening":
                self._sent_off = False
            for timer in (self._quiet, self._idle_timer):
                if timer:
                    timer.cancel()
            if state == "asleep" and not self._closing:
                self._idle_timer = threading.Timer(1 if self._sent_off else self._idle_after, lambda: self._jobs.put(("idle", None)))
                self._idle_timer.daemon = True
                self._idle_timer.start()
            if state == "asleep" and self._brain._unread and not self._closing:
                self._quiet = threading.Timer(.3 if self._sent_off else 10, lambda: self._jobs.put(("learn", None)))      # once you've stopped talking
                self._quiet.daemon = True
                self._quiet.start()
            self._send("state", state)

    # --- from the window ---
    def start(self):
        threading.Thread(target=self._work, daemon=True).start()
        self._mic_on()
        if self._trouble:
            self._show("note", self._trouble)

    def wait_for_events(self):
        """Hands over what happened. Waits quietly when nothing does, so a sleeping window costs nothing."""
        try:
            found = [self._events.get(timeout=25)]
        except queue.Empty:
            return []
        while not self._events.empty():
            found.append(self._events.get())
        return found

    def type(self, text):
        text = str(text).strip()[:2000]
        if text:
            self._voice.stop()
            self._listener.busy()
            self._get_ready()
            self._jobs.put(("text", text))

    def ring(self):
        if self._state == "talking":
            self._hush()
        elif self._state == "listening":
            self._sent_off = True
            self._listener.sleep()
            self._set("asleep")
        elif self._state == "asleep":
            if self._muted:
                self._mic_on()
            if not self._muted:
                self._get_ready()
                self._listener.listen(self._follow_up)
                self._set("listening")

    def sleep_now(self):
        """She stops on the spot, whatever she is doing, and only wakes when you call her."""
        logbook.event("sleep button pressed")
        self._leaving = self._sent_off = True      # drops the answer she may still be working on
        waiting = []
        while not self._jobs.empty():
            waiting.append(self._jobs.get())
        for job in waiting:
            if job[0] in ("timer", "learn", "idle"):      # your timers still ring
                self._jobs.put(job)
        self._hush()
        self._listener.sleep()
        self._set("asleep")
        for _ in range(10):                  # in case she was just about to say something
            time.sleep(.05)
            if not self._leaving or self._state != "asleep":
                break
            self._voice.stop()

    def toggle_mic(self):
        if self._muted:
            self._mic_on()
            return
        self._muted = True
        self._listener.close_mic()
        self._send("mic", False)
        if self._state == "listening":
            self._set("asleep")

    def notes(self):
        """Newest first."""
        return [n.removeprefix("- ") for n in reversed(NOTES.read_text(encoding="utf-8").splitlines()[-40:])] if NOTES.exists() else []

    def write_note(self, text):
        self._tools.run("add_note", {"text": str(text)[:1000]})

    def timers(self):
        now = time.time()
        return sorted(({"id": n, "label": label, "left": max(0, ends - now)}
                       for n, (label, ends, _) in list(self._tools.timers.items())), key=lambda t: t["left"])

    def memories(self):
        return [m["text"] for m in reversed(self._brain.memory.all())]

    def forget_memory(self, text):
        self._brain.memory.forget_line(str(text))

    def cancel_timer(self, number):
        self._tools.cancel_timer(int(number))

    def touch_coffee(self):
        if self._state in ("asleep", "listening"):
            self._listener.busy()
            self._jobs.put(("coffee", None))

    # --- inside ---
    def _mic_on(self):
        try:
            self._listener.open_mic()
            self._muted = False
        except Exception as e:
            self._muted = True
            self._show("note", f"I can't reach your microphone: {e}")
        self._send("mic", not self._muted)

    def _hush(self):
        self._voice.stop()
        self._send("mouth", [])

    def _aside(self, audio, after_name=False):
        """Something short you said while she was thinking or talking. Only a goodbye counts."""
        def check():
            text = self._ears.transcribe(audio)
            if after_name:                   # it can start with the end of her name
                bye = re.search(r"\b(good ?)?bye\W*$", text, re.I)
                ends = time.time() + 3
                while bye and self._state != "talking" and self._listener.mode == BUSY and time.time() < ends:
                    time.sleep(.02)
            else:
                bye = script.is_bye(text)
            if not bye and text and not after_name:
                logbook.event("heard something while busy, not a goodbye")
            # Right after her name her hearing may still be loading, so she can already be past her hello.
            if bye and self._state in (("thinking", "talking", "listening") if after_name else ("thinking", "talking")):
                logbook.event("heard a goodbye while busy")
                self._leaving = self._sent_off = True
                self._hush()
                self._listener.sleep()
                self._set("asleep")
        threading.Thread(target=check, daemon=True).start()

    def _gone_quiet(self):
        """Nobody is talking."""
        self._set("asleep")

    def _name_heard(self):
        self._hush()
        self._voice.silent = self._listener.whisper       # "Whisper mode" or "Hey Reze"
        self._get_ready()
        self._set("listening")

    def _get_ready(self):
        """Load her brain, ears and voice while you are still talking, so the answer comes sooner."""
        for load in (self._brain.preload, self._ears.preload, self._voice.preload):
            threading.Thread(target=load, daemon=True).start()

    def _work(self):
        self._brain.unload()      # start asleep, even if the brain was left loaded
        threading.Thread(target=self._tools.apps, daemon=True).start()   # list your apps once, up front
        while True:
            kind, data = self._jobs.get()
            keep_listening, self._leaving = False, False
            if kind == "idle":               # after "learn", which still needs her brain
                if self._state == "asleep":
                    self._brain.unload()
                    self._ears.model.unload()
                    self._voice.model.unload()
                    logbook.event("went idle")
                    if self._state != "asleep":      # you called her just as she let go
                        self._get_ready()
                continue
            if kind == "learn":
                try:
                    if self._state == "asleep" and self._brain.learn():
                        self._send("learned", None)
                except Exception:
                    pass      # nothing you need to see; she just didn't write it down
                continue
            try:
                keep_listening = self._job(kind, data)
            except Exception as e:
                logbook.problem(e, kind)
                self._show("note", f"Something went wrong: {e}")
            # If you said her name meanwhile, the listener has already moved on.
            if self._listener.mode == BUSY and self._jobs.empty():
                if keep_listening and not self._muted and not self._leaving:
                    self._listener.listen(self._follow_up)
                    self._set("listening")
                if not keep_listening or self._muted or self._leaving:      # also if you said bye in this very moment
                    self._listener.sleep()
                    self._set("asleep")
            elif self._listener.mode == ASLEEP:
                self._set("asleep")

    def _say(self, text, saved=False, mood=None):
        if self._leaving:
            return
        self._show("reze", text)
        self._send("feeling", mood or mood_of(text))
        with self._turn:
            if self._leaving:                # you sent her to sleep in this very moment
                return
            self._set("talking")
        (self._voice.speak_saved if saved else self._voice.speak)(text)

    def _about_memory(self, data):
        """Handles remember, recall and forget. Returns her answer, or None if it was about something else."""
        t, store = script.tidy(data), self._brain.memory
        sure, self._sure = self._sure, False
        if sure:
            if re.match(r"(yes|yeah|yep|sure|do it|i'?m sure)\b", t):
                store.forget_all()
                self._brain.history.clear()
                self._brain._unread.clear()
                return script.FORGOT_ALL
            return script.KEPT
        if re.fullmatch(r"(please )?(forget|delete|erase) (everything|all|all of it)( about me| you know| you remember)*", t):
            self._sure = True
            return script.SURE
        if m := re.fullmatch(r"(?:please )?(?:can you )?remember(?: that|:)? (.{4,200})", script.tidy(data, keep_case=True), re.I):
            fact = script.about_you(m[1])
            if memory.SECRET.search(fact):
                return script.NO_SECRETS
            store.add(fact)
            return random.choice(script.REMEMBERED)
        if m := re.fullmatch(r"(?:please )?forget (?:about |that )?(.{3,120})", t):
            if t in ("forget it", "forget about it", "forget that"):
                return None
            return script.FORGOT if store.forget(script.about_you(m[1])) else script.NOTHING_THERE
        if re.fullmatch(r"(what do you (remember|know) about me|do you (remember|know) (anything|something) about me|what have you learned about me)", t):
            items = [m["text"].rstrip(".") for m in store.all()][-6:]
            return " ".join(f"{x}." for x in items) + " " + script.RECALL_END if items else script.NOTHING_YET
        return None

    def _about_window(self, data):
        """For a window that can change by voice, like the video call. Returns her answer, or None."""
        return None

    def _pull_face(self, face):
        if face != "show":
            self._say(script.FACES[face], mood=face)
            time.sleep(1)
            return
        self._say(script.SHOW_START, mood="teasing")
        for mood, seconds in faces.SHOW:
            if self._state != "talking":      # you hushed her or said her name
                return
            self._send("feeling", mood)
            time.sleep(seconds)
        self._say(script.SHOW_END, mood="teasing")

    def _job(self, kind, data):
        """Do one thing. Returns True if she should keep listening for a reply."""
        if kind == "greet":
            self._say(random.choice(script.WHISPERING) if self._voice.silent else script.greeting(), saved=True, mood="hello")
            if (question := self._brain.memory.due()) and self._listener.mode == BUSY:
                self._say(question, mood="listening")
                self._brain.history.append({"role": "assistant", "content": question})
            return True
        if kind == "coffee":
            self._say(random.choice(script.COFFEE), mood="teasing")
            return False
        if kind == "timer":
            if data.lower() != "timer":
                self._show("note", f"Timer: {data}")
            self._say(random.choice(script.TIME_UP), saved=True, mood="cheerful")
            return False
        self._set("thinking")
        if kind == "audio":
            data = self._ears.transcribe(data)
            if self._voice.silent:
                data = re.sub(r"^\W*mode\b[\s,.!?]*", "", data, flags=re.I)      # the end of "whisper mode, open Discord"
            if not data:
                return False
        self._show("you", data)
        wish, data = script.about_quiet(data)
        if wish:
            self._voice.silent = wish == "whisper"
            if not data:
                self._say(random.choice(script.WHISPERING) if self._voice.silent else script.OUT_LOUD, saved=True, mood="hello")
                return kind == "audio"
        if script.is_bye(data):
            self._sent_off = True
            self._sure = False
            _, line = script.small_talk("good night" if "night" in data.lower() else "bye")
            line = self._brain.goodbye(data) or line      # her own words if she can, a ready-made line if not
            self._last_line = line
            self._say(line, mood="teasing")
            return False                     # your rule: after "bye bye" she sleeps
        if known := self._about_memory(data):
            self._say(known, mood="neutral")
            return kind == "audio"
        if said := self._about_window(data):
            self._say(said, mood="cheerful")
            return kind == "audio"
        if face := faces.asked_for(data):
            self._pull_face(face)
            return kind == "audio"
        if chat := script.small_talk(data, self._last_line):
            mood, quick = chat
        elif quick := self._tools.quick(data):
            mood = mood_of(quick)
            if self._tools.detail:
                self._show("note", self._tools.detail)
        words = quick
        if quick:
            self._last_line = quick
            self._brain.reply(data, quick)        # so she remembers it later
        else:
            mood, words = self._brain.reply(data)
        self._say(words, mood=mood)
        return kind == "audio"

    def _shut_down(self):
        if not self._closing:
            self._closing = True
            logbook.event("closed")
            self._voice.stop()
            self._listener.close_mic()
            self._brain.unload()      # give the GPU back straight away, for games


class Files(SimpleHTTPRequestHandler):
    """Serves the ui folder to her own window. Only this PC can reach it."""

    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript"}

    def __init__(self, *args):
        super().__init__(*args, directory=str(UI))

    def translate_path(self, path):
        """Her 3D body is not part of the program: the setup gets it from its creator, into a folder of its own."""
        real = super().translate_path(path)
        inside = os.path.relpath(real, UI).replace("\\", "/")
        return str(places.BODY / inside.removeprefix("body/")) if inside.startswith("body/") else real

    def do_GET(self):
        # The 3D engine imports "./graph" and means graph.js or graph/index.js.
        url = self.path.split("?")[0].rstrip("/")
        if url.startswith("/engine/dist/") and not os.path.isfile(self.translate_path(url)):
            for real in (url + ".js", url + "/index.js"):
                if os.path.isfile(self.translate_path(real)):
                    self.send_response(302)
                    self.send_header("Location", real)
                    self.end_headers()
                    return
        super().do_GET()

    def log_message(self, *args):
        pass
