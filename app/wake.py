"""Listens for "Hey Reze" or "Whisper mode" with a tiny model. Nothing else runs while she sleeps.

Sound is checked in memory and dropped. It is never saved, and never leaves the PC.
"""

import collections
import queue
import threading

import numpy as np
import sherpa_onnx
import sounddevice as sd

import places

MODELS = places.MODELS / "wake"
RATE, BLOCK = 16000, 512
ASLEEP, WOKEN, COMMAND, BUSY = "asleep", "woken", "command", "busy"
GREET_AFTER = 0.9        # seconds of quiet after her name before she greets you
MAX_COMMAND = 20
LAST = int(0.3 * RATE / BLOCK)      # how much sound from just before a request is kept with it


class Listener:
    """Calls on_wake() for a bare "Hey Reze", on_speech(audio) for a request, on_quiet() if nobody talks."""

    def __init__(self, on_wake, on_speech, on_quiet, on_name=lambda: None, on_aside=None):
        self.on_wake, self.on_speech, self.on_quiet, self.on_name = on_wake, on_speech, on_quiet, on_name
        self.on_aside = on_aside      # gets short things you say while she is busy, like "bye bye"
        self.mode = ASLEEP
        self.whisper = False          # which of the two woke her last
        self._lock, self._sound, self._mic = threading.RLock(), queue.Queue(maxsize=400), None
        self._spotter = sherpa_onnx.KeywordSpotter(
            tokens=str(MODELS / "tokens.txt"), encoder=str(MODELS / "encoder.onnx"),
            decoder=str(MODELS / "decoder.onnx"), joiner=str(MODELS / "joiner.onnx"),
            keywords_file=str(places.APP / "keywords.txt"), num_threads=1)
        self._stream = self._spotter.create_stream()
        vad = sherpa_onnx.VadModelConfig()
        vad.silero_vad.model = str(MODELS / "vad.onnx")
        vad.silero_vad.min_silence_duration = 0.7
        vad.silero_vad.min_speech_duration = 0.15
        vad.sample_rate = RATE
        self._vad = sherpa_onnx.VoiceActivityDetector(vad, buffer_size_in_seconds=30)
        self._recent = collections.deque(maxlen=int(1.0 * RATE / BLOCK))
        self._lead = []
        self._begin(ASLEEP)

    # --- microphone ---
    def open_mic(self):
        def heard(data, *_):
            try:
                self._sound.put_nowait(data[:, 0].copy())
            except queue.Full:
                pass
        self._mic = sd.InputStream(samplerate=RATE, blocksize=BLOCK, channels=1, dtype="float32", callback=heard)
        self._mic.start()
        threading.Thread(target=self._run, args=(self._mic,), daemon=True).start()

    def close_mic(self):
        mic, self._mic = self._mic, None
        if mic:
            mic.stop()
            mic.close()
        self.sleep()

    def _run(self, mic):
        while self._mic is mic:
            try:
                self.feed(self._sound.get(timeout=0.5))
            except queue.Empty:
                pass

    # --- modes ---
    def _begin(self, mode, limit=0.0):
        self.mode, self._limit = mode, limit
        self._time, self._talking, self._heard, self._follow = 0.0, False, [], False
        self._missed = collections.deque(maxlen=int(10 * RATE / BLOCK))       # what you say while she is busy, in memory only
        self._vad.reset()

    def listen(self, seconds, catch_up=False):
        """Take a request without needing her name. Gives up after this many quiet seconds.
        catch_up: also hear what you said while she was working out your last words."""
        with self._lock:
            missed = list(self._missed) if catch_up else []
            self._begin(COMMAND, seconds)
            self._follow = True
            for block in missed:
                self.feed(block)

    def busy(self):
        with self._lock:
            self._begin(BUSY)

    def sleep(self):
        with self._lock:
            self._stream = self._spotter.create_stream()      # or the last thing it heard can hide the next "Hey Reze"
            self._begin(ASLEEP)

    def _name_heard(self, block):
        self._stream.accept_waveform(RATE, block)
        while self._spotter.is_ready(self._stream):
            self._spotter.decode_stream(self._stream)
            if name := self._spotter.get_result(self._stream):
                self.whisper = name.startswith("WHISPER")
                self._spotter.reset_stream(self._stream)
                return True
        return False

    def feed(self, block):
        with self._lock:
            self._recent.append(block)
            waiting = self.mode in (ASLEEP, BUSY)
            if (waiting or self._follow) and self._name_heard(block):      # also while she waits for your reply
                self._begin(WOKEN)
                self._lead, self._heard = list(self._recent)[:-LAST], list(self._recent)[-LAST:]
                self.on_name()
                return
            if waiting:
                if self.mode == BUSY:
                    self._missed.append(block)
                    if self.on_aside:
                        self._vad.accept_waveform(block)
                        while not self._vad.empty():
                            said = np.array(self._vad.front.samples, dtype="float32")
                            self._vad.pop()
                            if len(said) < 10 * RATE:
                                self.on_aside(said)
                return
            self._time += len(block) / RATE
            self._heard.append(block)
            self._vad.accept_waveform(block)
            speaking = self._vad.is_speech_detected()
            while not self._vad.empty():
                self._vad.pop()
            if self.mode == WOKEN:
                # The tail of her own name can still count as speech for a moment.
                if speaking and self._time > 0.5:
                    self._talking, self.mode = True, COMMAND      # "Hey Reze, open Discord"
                elif self._time > GREET_AFTER:
                    tail = np.concatenate(self._lead + self._heard)
                    self._begin(BUSY)
                    self.on_wake()
                    if self.on_aside:
                        self.on_aside(tail, True)                 # "Hey Reze, bye bye" is too short to count as a request
                return
            self._talking = self._talking or speaking
            if self._talking and (not speaking or self._time > MAX_COMMAND):
                audio = np.concatenate(self._heard)
                self._begin(BUSY)
                self.on_speech(audio)
            elif not self._talking:
                self._heard = self._heard[-20:]                   # keep only the last moment of quiet
                if self._time > self._limit:
                    self.sleep()
                    self.on_quiet()
