"""Reze's ears (Parakeet) and voice (Kokoro). Both run on the CPU and unload when idle."""

import gc
import hashlib
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import sounddevice as sd

import fish
import places

MODELS, SAVED = places.MODELS, places.DATA / "saved_lines"
RECORDED = Path(__file__).parent / "recorded"      # lines in her own voice
MIC_RATE = 16000


class Lazy:
    """Loads a model on first use and drops it after a quiet spell."""

    def __init__(self, load, idle_seconds):
        self._load, self._idle = load, idle_seconds
        self._model, self._timer = None, None
        self._lock = threading.RLock()

    def use(self, fn):
        with self._lock:
            if self._timer:
                self._timer.cancel()
            if self._model is None:
                self._model = self._load()
            try:
                return fn(self._model)
            finally:
                self._timer = threading.Timer(self._idle, self.unload)
                self._timer.daemon = True
                self._timer.start()

    def unload(self):
        with self._lock:
            self._model = None
            gc.collect()


def _load_ears():
    import onnx_asr
    return onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v2", MODELS / "parakeet",
                               quantization="int8", providers=["CPUExecutionProvider"])


def _load_voice():
    from kokoro_onnx import Kokoro
    return Kokoro(str(MODELS / "kokoro" / "kokoro-v1.0.onnx"),
                  str(MODELS / "kokoro" / "voices-v1.0.bin"))


class Ears:
    def __init__(self, idle_seconds):
        self.model = Lazy(_load_ears, idle_seconds)

    def preload(self):
        self.model.use(lambda m: None)

    def transcribe(self, audio):
        if len(audio) < MIC_RATE * 0.3 or np.abs(audio).max() < 0.005:
            return ""
        text = self.model.use(lambda m: m.recognize(audio, sample_rate=MIC_RATE))
        text = re.sub(r"\bon (you ?two|you ?too|you ?tube|your tube|youth ?(tools?|tube)|u ?tube)\b(?=\W*$)", "on YouTube", text, flags=re.I)
        text = re.sub(r"\b(on|from|in|off|using) (you ?tube|your tube|y\.? ?t\.?|why ?(tea|tee|t)|white ?(tea|tee)|whitey) music\b", r"\1 YouTube Music", text, flags=re.I)
        # Her name isn't in the speech model's vocabulary, so fix the usual mishearings after "hey".
        return re.sub(r"^(hey|hi|okay|ok)([, ]+)(r[ae]y? ?[sz]+(?:ay|ey|eh|[eéiy]))\b", r"\1\2Reze",
                      text.strip(), flags=re.I)


class Voice:
    def __init__(self, cfg, idle_seconds, notify=lambda message: None):
        self.cfg, self.notify, self._last_problem = cfg, notify, None
        self.on_play = lambda levels: None
        self.model = Lazy(_load_voice, idle_seconds)
        self._stop = threading.Event()
        self.saying = ""          # the words being played right now, for subtitles
        self.silent = False       # whisper mode: her words are only shown

    def preload(self):
        if not self.silent:
            self.model.use(lambda m: None)

    def make(self, text, voice=None, pitch=None):
        """Voices joined with + are blended equally. Pitch 1.1 is 10% higher at the same pace."""
        text = re.sub(r"\bReze\b", self.cfg["name_sounds_like"], text)
        names, pitch = (voice or self.cfg["name"]).split("+"), pitch or self.cfg["pitch"]

        def create(m):
            style = np.mean([m.get_voice_style(n.strip()) for n in names], axis=0).astype("float32")
            return m.create(text, voice=style, speed=self.cfg["speed"] / pitch, lang="en-us")

        samples, rate = self.model.use(create)
        if pitch != 1:
            spots = np.arange(0, len(samples) - 1, pitch)
            samples = np.interp(spots, np.arange(len(samples)), samples).astype("float32")
        return samples, rate

    def _play(self, samples, rate, text):
        """Play it, and pass on how loud each moment is so her mouth can follow."""
        self.saying = text
        step = rate // 30
        self.on_play([round(float(np.sqrt(np.mean(samples[i:i + step] ** 2))), 3) for i in range(0, len(samples), step)])
        sd.play(samples, rate)
        sd.wait()

    @staticmethod
    def recording(text):
        """Where this line is kept in her own voice, if it has been recorded."""
        return RECORDED / f"{hashlib.sha1(text.strip().encode()).hexdigest()[:16]}.npz"

    def _speak_recorded(self, text):
        path = self.recording(text)
        if not path.exists():
            return False
        with np.load(path) as f:
            samples, rate = f["samples"], int(f["rate"])
        self._play(samples, rate, text)
        return True

    def _show_only(self, text):
        """Whisper mode: no sound at all. Each sentence stays up long enough to read."""
        for sentence in (s for s in re.split(r"(?<=[.!?])\s+|\n+", text) if re.search(r"\w", s)):
            lit = .25 * len(sentence.split())             # the words light up at an easy reading pace
            self.saying = sentence
            self.on_play([.02] * int(lit * 30) + [0] * 30)
            if self._stop.wait(lit + 1.1):
                return

    def speak(self, text):
        """Speak sentence by sentence, so the first words come out quickly."""
        self._stop.clear()
        if self.silent:
            return self._show_only(text)
        if self._speak_recorded(text):
            return
        clean = re.sub(r"[*_#`~<>|]|[\U0001F000-\U0001FAFF\u2600-\u27BF]", "", text)
        sentences = [s for s in re.split(r"(?<=[.!?])\s+|\n+", clean) if re.search(r"\w", s)]
        ahead = ThreadPoolExecutor(1)                 # get the next sentence ready while this one plays
        try:
            for sentence, sound in [(s, ahead.submit(self._sentence, s)) for s in sentences]:
                while not sound.done() and not self._stop.wait(.03):
                    pass
                if self._stop.is_set():
                    break
                self._play(*sound.result(), sentence)
        finally:
            ahead.shutdown(wait=False, cancel_futures=True)     # hushed: don't wait for a sentence nobody will hear

    def _sentence(self, text):
        """One sentence as sound: from Fish Audio if it's on, or from the local backup voice."""
        cfg = self.cfg["fish"]
        if not cfg["enabled"]:
            return self.make(text)
        look = f"{cfg['voice_id']}|{cfg['style']}|{cfg['model'].removesuffix('-free')}|{text}"
        path = SAVED / f"fish_{hashlib.sha1(look.encode()).hexdigest()[:16]}.npz"
        try:
            if path.exists():                         # said before, so Fish isn't contacted
                with np.load(path) as f:
                    return f["samples"], int(f["rate"])
            samples, rate = fish.make(re.sub(r"\bReze\b", self.cfg["name_sounds_like"], text), cfg)
            SAVED.mkdir(parents=True, exist_ok=True)
            np.savez(path, samples=samples, rate=rate)
            self._last_problem = None
            return samples, rate
        except Exception as e:
            problem = str(e) if isinstance(e, fish.FishError) else f"unexpected problem ({type(e).__name__})"
            if problem != self._last_problem:         # say it once, not on every sentence
                self.notify(f"Using my backup voice. Fish Audio: {problem}.")
            self._last_problem = problem
            return self.make(text)

    def speak_saved(self, text):
        """Say a stock line from a saved recording, so no model has to load."""
        self._stop.clear()
        if self.silent:
            return self._show_only(text)
        if self._speak_recorded(text):
            return
        look = f"{self.cfg['name']}|{self.cfg['speed']}|{self.cfg['pitch']}|{self.cfg['name_sounds_like']}|{text}"
        path = SAVED / f"{hashlib.sha1(look.encode()).hexdigest()[:16]}.npz"
        if path.exists():
            with np.load(path) as f:
                samples, rate = f["samples"], int(f["rate"])
        else:
            samples, rate = self.make(text)
            SAVED.mkdir(parents=True, exist_ok=True)
            np.savez(path, samples=samples, rate=rate)
        if not self._stop.is_set():
            self._play(samples, rate, text)

    def stop(self):
        self._stop.set()
        sd.stop()
