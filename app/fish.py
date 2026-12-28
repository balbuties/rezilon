"""Reze's online voice (Fish Audio). Only the text she says is sent, never your mic audio."""

import ctypes
from ctypes import wintypes

import httpx
import numpy as np

import places

KEY_FILE = places.DATA / "fish_key.txt"
URL = "https://api.fish.audio/v1/tts"
RATE = 24000
# Fish bills any misspelled model name as the paid one, so only exact names get through.
MODELS = {"s3-pro-free", "s3-pro"}
PROBLEMS = {401: "it rejected the key", 402: "it wants payment", 400: "it didn't accept the voice ID",
            429: "too many requests right now", 503: "it's overloaded"}


class FishError(Exception):
    pass


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def load_key():
    """Read the key saved by 'Set Fish key.bat'. Windows only unlocks it for this user account."""
    if not KEY_FILE.exists():
        return None
    raw = bytes.fromhex(KEY_FILE.read_text(encoding="utf-8-sig").strip())
    source, out = _Blob(len(raw), ctypes.create_string_buffer(raw, len(raw))), _Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 0,
                                                    ctypes.byref(out)):
        raise FishError("the saved key can't be unlocked")
    try:
        return ctypes.string_at(out.data, out.size).decode("utf-16-le").strip()
    finally:
        ctypes.windll.kernel32.LocalFree(out.data)


def make(text, cfg):
    """Turn one sentence into sound. Returns (samples, rate), like the local voice does."""
    if cfg["model"] not in MODELS:
        raise FishError(f"'{cfg['model']}' isn't a model I know")
    key = load_key()
    if not key:
        raise FishError("no key is saved yet")
    if not cfg["voice_id"]:
        raise FishError("no voice ID is set in settings.toml")
    try:
        r = httpx.post(URL, timeout=httpx.Timeout(30, connect=5),
                       headers={"Authorization": f"Bearer {key}", "model": cfg["model"]},
                       json={"text": f"{cfg['style']} {text}".strip(), "reference_id": cfg["voice_id"], "format": "pcm",
                             "sample_rate": RATE, "latency": "balanced"})
    except httpx.HTTPError as e:
        raise FishError("I couldn't reach it") from e
    if r.status_code != 200:
        raise FishError(PROBLEMS.get(r.status_code, f"error {r.status_code}"))
    samples = np.frombuffer(r.content[:len(r.content) // 2 * 2], "<i2").astype("float32") / 32768
    if len(samples) < RATE * 0.1:
        raise FishError("it sent back no sound")
    return samples, RATE
