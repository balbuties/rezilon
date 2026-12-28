"""Gets the big files Reze needs, from the places listed in downloads.json. The setup runs this, and it is safe to run again.

Every file is checked against its fingerprint before it is used, and a broken download carries on where it stopped.
Nothing downloaded here is ever started as a program. Progress goes out as one line of JSON at a time.
"""

import argparse
import hashlib
import json
import re
import shutil
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import places

OLLAMA = "http://127.0.0.1:11434"
AGENT = {"User-Agent": "Rezilon-Setup"}


def tell(**what):
    print(json.dumps(what), flush=True)


def fingerprint(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def download(url, to, size, sha256, moved=lambda done: None):
    """Leaves a file at `to` only if it is exactly the right one."""
    if to.exists() and to.stat().st_size == size and fingerprint(to) == sha256:
        return moved(size)
    to.parent.mkdir(parents=True, exist_ok=True)
    part, problem = to.with_name(to.name + ".part"), None
    for attempt in range(6):
        have = part.stat().st_size if part.exists() else 0
        if have > size:
            part.unlink()
            have = 0
        try:
            if have < size:
                ask = urllib.request.Request(url, headers={**AGENT, **({"Range": f"bytes={have}-"} if have else {})})
                with urllib.request.urlopen(ask, timeout=30) as r, open(part, "ab" if have and r.status == 206 else "wb") as f:
                    have = f.tell()
                    while block := r.read(1 << 18):
                        f.write(block)
                        have += len(block)
                        if have > size:
                            raise OSError("the file is bigger than it should be")
                        moved(have)
            if part.stat().st_size == size:
                if fingerprint(part) == sha256:
                    part.replace(to)
                    return moved(size)
                part.unlink()          # not the file we asked for: start over
                problem = "the file didn't match its fingerprint"
            else:
                problem = "the connection stopped early"
        except (OSError, urllib.error.URLError) as e:
            problem = str(getattr(e, "reason", e))
        time.sleep(min(2 ** attempt, 15))
    raise RuntimeError(f"Couldn't download {to.name}: {problem}")


def get(name, group, root):
    """One group of files, shown as one step."""
    total = sum(f["size"] for f in group["files"])
    done, last = 0, [0.0]
    for f in group["files"]:
        def moved(n, before=done):
            if time.monotonic() - last[0] > .15 or before + n == total:
                last[0] = time.monotonic()
                tell(step=name, done=before + n, total=total)
        to = root / f["to"]
        if inside := f.get("unpack"):
            wanted = [(root / u["to"], u) for u in inside]
            if all(p.exists() and fingerprint(p) == u["sha256"] for p, u in wanted):
                moved(f["size"])
            else:
                download(f["url"], to, f["size"], f["sha256"], moved)
                with tarfile.open(to) as t:
                    for p, u in wanted:          # only the files we know, each checked, never "everything in there"
                        p.parent.mkdir(parents=True, exist_ok=True)
                        with t.extractfile(u["from"]) as src, open(p, "wb") as out:
                            shutil.copyfileobj(src, out)
                        if fingerprint(p) != u["sha256"]:
                            p.unlink()
                            raise RuntimeError(f"{p.name} didn't match its fingerprint")
                to.unlink()
        else:
            download(f["url"], to, f["size"], f["sha256"], moved)
        done += f["size"]


def brain(model):
    """Asks Ollama for her brain. Ollama does the download and the checking, and picks up where it left off."""
    names = json.load(urllib.request.urlopen(OLLAMA + "/api/tags", timeout=10))["models"]
    if any(m["name"] == model for m in names):
        return tell(step="brain", done=1, total=1)
    ask = urllib.request.Request(OLLAMA + "/api/pull", json.dumps({"model": model}).encode(), {"Content-Type": "application/json"})
    parts, last, finished = {}, 0.0, False
    with urllib.request.urlopen(ask, timeout=120) as r:
        for line in r:
            news = json.loads(line)
            if news.get("error"):
                raise RuntimeError(f"Ollama couldn't get her brain: {news['error']}")
            finished = finished or news.get("status") == "success"
            if news.get("total"):
                parts[news["digest"]] = (news.get("completed", 0), news["total"])
                if time.monotonic() - last > .2:
                    last = time.monotonic()
                    tell(step="brain", done=sum(a for a, _ in parts.values()), total=sum(b for _, b in parts.values()))
    if not finished:
        raise RuntimeError("Ollama stopped before her brain was complete.")
    tell(step="brain", done=1, total=1)


def choose(model):
    """Writes down the chosen brain. Everything else in your settings stays exactly as it is."""
    places.DATA.mkdir(parents=True, exist_ok=True)
    line = f'model = "{model}"'
    if not places.SETTINGS.exists():
        text = f"# Your own settings. They win over the ones in app\\config.toml. An update only ever changes the brain you pick.\n\n[brain]\n{line}\n"
    else:
        cfg, trouble = places.settings()
        if trouble:
            raise RuntimeError(f"{trouble}. Fix or delete {places.SETTINGS}, then try again.")
        if cfg["brain"]["model"] == model:
            return
        text = places.SETTINGS.read_text(encoding="utf-8-sig")
        if part := re.search(r"(?m)^[ \t]*\[brain\][^\n]*(?:\n(?![ \t]*\[)[^\n]*)*", text):
            old = part[0]
            new, n = re.subn(r"(?m)^[ \t]*model[ \t]*=[^\n]*", lambda _: line, old, count=1)
            text = text[:part.start()] + (new if n else old.replace("]", "]\n" + line, 1)) + text[part.end():]
        else:
            text = text.rstrip() + f"\n\n[brain]\n{line}\n"
    places.SETTINGS.write_text(text, encoding="utf-8")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--brain", default="")
    a.add_argument("--body", action="store_true")
    a = a.parse_args()
    known = json.loads((places.APP / "downloads.json").read_text(encoding="utf-8"))
    try:
        for name in ("ears", "voice", "wake"):
            get(name, known[name], places.MODELS)
        if a.body:
            try:
                get("body", known["body"], places.BODY)
            except RuntimeError as e:          # she works without it, so this never stops the setup
                shutil.rmtree(places.BODY, ignore_errors=True)
                tell(note=f"Her 3D body isn't available right now, so she'll be a small light instead. {e}")
        if a.brain:
            if a.brain not in known["brains"]:
                raise RuntimeError(f"{a.brain} isn't a brain this version knows")
            brain(a.brain)
            choose(a.brain)
        tell(ok=True)
    except Exception as e:
        tell(error=str(e) or type(e).__name__)
        sys.exit(1)


if __name__ == "__main__":
    main()
