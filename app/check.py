"""A silent look at whether everything works on this PC. It plays no sound, and doesn't load her brain."""

import json
import sys


def main():
    found = []

    def look(name, fn):
        try:
            found.append((name, True, fn() or ""))
        except Exception as e:
            found.append((name, False, f"{type(e).__name__}: {e}"))
        print(json.dumps({"check": name, "ok": found[-1][1], "detail": str(found[-1][2])[:300]}), flush=True)

    heard = {}

    def voice():
        import places
        import speech
        cfg, trouble = places.settings()
        if trouble:
            raise RuntimeError(trouble)
        heard["sound"], heard["rate"] = speech.Voice(cfg["voice"], 60).make("Open the window, it is raining outside.")
        return f"{len(heard['sound']) / heard['rate']:.1f} seconds of speech"

    def ears():
        import numpy as np
        import speech
        sound, rate = heard["sound"], heard["rate"]
        spots = np.arange(0, len(sound) - 1, rate / speech.MIC_RATE)
        text = speech.Ears(60).transcribe(np.interp(spots, np.arange(len(sound)), sound).astype("float32"))
        if "window" not in text.lower() or "raining" not in text.lower():
            raise RuntimeError(f"misheard a test sentence as '{text}'")
        return text

    def wake():
        import wake
        wake.Listener(lambda: None, lambda a: None, lambda: None)

    def microphone():
        import sounddevice as sd
        sd.check_input_settings(samplerate=16000, channels=1, dtype="float32")
        return sd.query_devices(kind="input")["name"]

    def speakers():
        import sounddevice as sd
        return sd.query_devices(kind="output")["name"]

    def window():
        import cafe_app  # noqa: F401
        import winreg
        for root, path in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
                           (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}")):
            try:
                with winreg.OpenKey(root, path) as k:
                    return "WebView2 " + winreg.QueryValueEx(k, "pv")[0]
            except OSError:
                continue
        raise RuntimeError("Microsoft Edge WebView2 is missing. Get it from microsoft.com/edge/webview2")

    def brain():
        import urllib.request
        import places
        model = places.settings()[0]["brain"]["model"]
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=10) as r:
            if model not in [m["name"] for m in json.load(r)["models"]]:
                raise RuntimeError(f"Ollama doesn't have {model}")
        return model

    for name, fn in (("voice", voice), ("ears", ears), ("wake word", wake), ("microphone", microphone), ("speakers", speakers), ("window", window), ("brain", brain)):
        look(name, fn)
    sys.exit(0 if all(ok for _, ok, _ in found) else 1)


if __name__ == "__main__":
    main()
