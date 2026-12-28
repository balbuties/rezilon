"""Reze's brain: a local model served by Ollama, plus the tools it may call."""

import json
import os
import random
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

import ollama

import feelings
import inner
import memory
import places
from tools import NO_WINDOW, SCHEMAS

ROOT = Path(__file__).parent


class Brain:
    def __init__(self, cfg, tools):
        self.cfg, self.tools = cfg, tools
        self.client = ollama.Client(host="http://127.0.0.1:11434", timeout=180)
        self.history, self._worked = [], None
        self.memory, self._unread = memory.Memory(), []      # what you said since she last wrote things down

    def ensure_server(self):
        try:
            self.client.list()
            return
        except Exception:
            pass
        exe = shutil.which("ollama") or os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")
        if not Path(exe).exists():
            raise RuntimeError("Ollama isn't installed.")
        subprocess.Popen([exe, "serve"], creationflags=NO_WINDOW,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(40):
            time.sleep(0.5)
            try:
                self.client.list()
                return
            except Exception:
                continue
        raise RuntimeError("Ollama didn't start.")

    def _system(self, said=""):
        parts = [f.read_text(encoding="utf-8") for f in (ROOT / "personality.md", places.DATA / "about_me.md") if f.exists()]
        parts.append(self.memory.prompt(said))
        parts.append(inner.now(said))
        parts.append("A message may end with a slash command like /no_think. Your own software adds it; they never said it. Ignore it and never mention it.")
        parts.append(f"It is {datetime.now():%A, %d %B %Y, %I:%M %p}.")
        return {"role": "system", "content": "\n\n".join(parts)}

    def _chat(self, messages, **extra):
        return self.client.chat(model=self.cfg["model"], messages=messages, think=False,
                                keep_alive=self.cfg["keep_loaded"],
                                options={"num_ctx": self.cfg["context"], "temperature": 0.6,
                                         "num_predict": 400}, **extra)

    def awake(self):
        """Is the model already on the GPU? Never loads anything."""
        try:
            return any(m.model == self.cfg["model"] for m in self.client.ps().models)
        except Exception:
            return False

    def preload(self):
        """Load the model and read in her personality, ready for the first question."""
        try:
            self.ensure_server()
            if not self.awake():
                self.client.chat(model=self.cfg["model"], think=False, tools=SCHEMAS,
                                 messages=[self._system(), {"role": "user", "content": "hi"}],
                                 keep_alive=self.cfg["keep_loaded"],
                                 options={"num_ctx": self.cfg["context"], "num_predict": 1})
        except Exception:
            pass      # the real question will report any problem

    def unload(self):
        """Free the GPU right away."""
        try:
            if self.awake():
                self.client.generate(model=self.cfg["model"], keep_alive=0)
        except Exception:
            pass

    def reply(self, text, answer=None):
        """Returns (mood, words). A simple command may already have an answer; that only gets remembered."""
        if answer is None:
            self.ensure_server()
            answer = feelings.clean(self._think(text))
            if self._worked is None and inner.PROMISE.search(answer):      # she said she would, but didn't
                again = feelings.clean(self._think(text, [{"role": "assistant", "content": answer}, {"role": "user", "content": "(You only said it. Call the tool now, or say you can't.)"}]))
                answer = again if self._worked is not None else answer
            answer = self._in_character(text, answer)
        else:
            self._worked = None
        self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": answer}]
        self.history = self.history[-12:]
        self._unread = (self._unread + [(text, answer)])[-20:]
        return feelings.after(text, answer, self._worked), answer

    def goodbye(self, text):
        """One short goodbye of her own, or None if her brain is asleep, slow or has nothing good to say."""
        night = re.search(r"night|sleep", text, re.I)
        hint = ("(" + ("They are going to bed. Wish them good night" if night else "They are heading off for now, not to bed, so no good night. Say bye")
                + " in one short, warm sentence of your own, to them. "
                + ("Touch lightly on what you two just talked about, without adding anything new to it. " if self.history
                   else "You haven't talked about anything yet, so don't mention any topic, plan or earlier talk. ")
                + "No question, and don't ask them to stay.)")
        try:
            quick = ollama.Client(host="http://127.0.0.1:11434", timeout=8)      # never keeps you waiting long
            if not any(m.model == self.cfg["model"] for m in quick.ps().models):
                return None
            words = quick.chat(model=self.cfg["model"], think=False, keep_alive=self.cfg["keep_loaded"],
                               messages=[self._system(text), *self.history, {"role": "user", "content": f"{text}\n{hint}"}],
                               options={"num_ctx": self.cfg["context"], "temperature": 0.6, "num_predict": 80}).message.content
        except Exception:
            return None
        words = feelings.clean(words or "")
        bad = inner.slips(text, words, " ".join(m["content"] for m in self.history if m["role"] == "user"))
        good = [s for s in re.split(r"(?<=[.!?])\s+", words) if s not in bad and re.search(r"[.!]$", s)
                and (night or not re.search(r"good ?night|sweet dreams|sleep (well|tight)", s, re.I))]
        answer = next((" ".join(s.split()) for s in good if re.search(r"\b(bye|see you|later|take care|night|dreams|sleep)\b", s, re.I)), "")       # one real goodbye, no chatting on
        if not 8 <= len(answer) <= 80:
            return None
        self.history = (self.history + [{"role": "user", "content": text}, {"role": "assistant", "content": answer}])[-12:]
        return answer

    def learn(self):
        """After a talk, write down what is worth remembering. Returns the new memories."""
        talk, self._unread = self._unread, []
        said = " ".join(t for t, _ in talk)
        if len(memory.words(said)) < 2 or not self.awake():
            return []
        chat = "\n".join(f"User: {t}" for t, _ in talk)      # only your words, or she mixes herself up with you
        out = self.client.chat(model=self.cfg["model"], think=False, format=memory.SHAPE, keep_alive=self.cfg["keep_loaded"],
                               messages=[{"role": "system", "content": memory.learn_prompt()}, {"role": "user", "content": chat}],
                               options={"num_ctx": self.cfg["context"], "temperature": 0, "num_predict": 400}).message.content
        try:
            facts = json.loads(out)["facts"]
        except (ValueError, KeyError, TypeError):
            return []
        return [f["fact"] for f in facts if memory.grounded(f["fact"], said) and self.memory.add(f["fact"], *memory.follow_up(f["fact"], f["ask"], f["ask_on"]))]

    def _in_character(self, text, answer):
        """If she slips into sounding like a machine, she gets one more try, then the bad sentence is cut."""
        earlier = " ".join(m["content"] for m in self.history[-4:] if m["role"] == "user")
        bad = inner.slips(text, answer, earlier)
        if bad and self._worked is None:       # never repeat something a tool already did
            hint = "(Say that again as yourself, Reze, warm and fond of them. Leave this out completely: " + " ".join(bad) + ")"
            answer = feelings.clean(self._think(text, [{"role": "assistant", "content": answer}, {"role": "user", "content": hint}]))
            bad = inner.slips(text, answer, earlier)
        for sentence in bad:
            answer = answer.replace(sentence, "")
        if self._worked is None:
            answer = inner.trim(text, answer)
        return " ".join(answer.split()) or "Mm. Ask me again, I was somewhere else for a second."

    def _think(self, text, more=()):
        self._worked = None      # did her tools work? None means she only talked
        messages = [self._system(text), *self.history, {"role": "user", "content": text}, *more]
        for _ in range(5):
            msg = self._chat(messages, tools=SCHEMAS).message
            if not msg.tool_calls:
                return (msg.content or "").strip() or "Hm. I lost my train of thought. Say that again?"
            messages.append(msg)
            for call in msg.tool_calls:
                worked, result = self.tools.run(call.function.name, dict(call.function.arguments))
                self._worked = worked and self._worked is not False
                messages.append({"role": "tool", "tool_name": call.function.name,
                                 "content": ("OK: " if worked else "FAILED: ") + result})
        return "I kept going in circles on that one. Try asking me a simpler way?"
