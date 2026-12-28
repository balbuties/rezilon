"""Her log: how much of the PC she uses, when she wakes, sleeps and closes, and what went wrong.

It never holds what you say or what she answers. It stays in the logs folder on this PC, and old lines
make way for new ones: two files of at most 1 MB. Nothing is written until start() is called.
"""

import ctypes
import ctypes.wintypes as wt
import json
import logging
import os
import sys
import threading
import time
import traceback
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path

import places

FILE = places.DATA / "logs" / "reze.log"
EVERY = 60
MB = 1024 * 1024
_log, _lock, _before = None, threading.Lock(), {}
k = ctypes.WinDLL("kernel32", use_last_error=True)


class _Entry(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("usage", wt.DWORD), ("pid", wt.DWORD), ("heap", ctypes.c_size_t), ("module", wt.DWORD), ("threads", wt.DWORD),
                ("parent", wt.DWORD), ("priority", wt.LONG), ("flags", wt.DWORD), ("name", wt.WCHAR * 260)]


class _Memory(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("faults", wt.DWORD)] + [(n, ctypes.c_size_t) for n in ("peak", "now", "a", "b", "c", "d", "e", "f")]


for _name, _res, _args in (("CreateToolhelp32Snapshot", wt.HANDLE, [wt.DWORD, wt.DWORD]), ("Process32FirstW", wt.BOOL, [wt.HANDLE, ctypes.POINTER(_Entry)]),
                           ("Process32NextW", wt.BOOL, [wt.HANDLE, ctypes.POINTER(_Entry)]), ("OpenProcess", wt.HANDLE, [wt.DWORD, wt.BOOL, wt.DWORD]),
                           ("CloseHandle", wt.BOOL, [wt.HANDLE]), ("K32GetProcessMemoryInfo", wt.BOOL, [wt.HANDLE, ctypes.POINTER(_Memory), wt.DWORD]),
                           ("GetProcessTimes", wt.BOOL, [wt.HANDLE] + [ctypes.POINTER(ctypes.c_ulonglong)] * 4)):
    _f = getattr(k, _name)
    _f.restype, _f.argtypes = _res, _args


def _running():
    """Every program as (pid, parent, name)."""
    snap, e, found = k.CreateToolhelp32Snapshot(2, 0), _Entry(), []
    e.size = ctypes.sizeof(e)
    more = k.Process32FirstW(snap, ctypes.byref(e))
    while more:
        found.append((e.pid, e.parent, e.name.lower()))
        more = k.Process32NextW(snap, ctypes.byref(e))
    k.CloseHandle(snap)
    return found


def _use(pid):
    """(bytes of memory, processor time used so far) of one program."""
    handle = k.OpenProcess(0x1000, False, pid)
    if not handle:
        return 0, 0
    try:
        m, t = _Memory(), [ctypes.c_ulonglong() for _ in range(4)]
        m.size = ctypes.sizeof(m)
        k.K32GetProcessMemoryInfo(handle, ctypes.byref(m), m.size)
        k.GetProcessTimes(handle, *map(ctypes.byref, t))
        return m.now, (t[2].value + t[3].value) / 1e7
    finally:
        k.CloseHandle(handle)


def measure():
    """Everything that belongs to her, in MB, and her share of the whole processor since the last look."""
    everything, me = _running(), os.getpid()
    hers = {me}
    for _ in range(5):
        hers |= {pid for pid, parent, _ in everything if parent in hers}
    brain = {pid for pid, _, name in everything if name.startswith(("ollama", "llama-server"))} - hers
    now, busy, memory = time.time(), {}, {"self": 0, "window": 0, "brain": 0}
    for pid in hers | brain:
        used, spent = _use(pid)
        memory["self" if pid == me else "brain" if pid in brain else "window"] += used / MB
        busy[pid] = spent
    with _lock:
        since, old = _before.get("time"), _before.get("busy", {})
        _before.update(time=now, busy=busy)
    share = sum(max(0, v - old.get(p, v)) for p, v in busy.items()) / max(.001, now - since) / (os.cpu_count() or 1) * 100 if since else 0
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=1) as r:
            card = sum(m.get("size_vram", 0) for m in json.load(r)["models"]) / MB
    except Exception:
        card = 0
    return {**memory, "total": sum(memory.values()), "cpu": share, "card": card}


def usage(when="waiting"):
    if not _log:
        return
    try:
        u = measure()
        _log.info(f"USAGE  {when}: {u['total']:.0f} MB memory (Reze {u['self']:.0f}, her window {u['window']:.0f}, her brain {u['brain']:.0f}), "
                  f"processor {u['cpu']:.1f}%, her brain on the graphics card {u['card']:.0f} MB")
    except Exception as e:
        _log.info(f"USAGE  couldn't look: {type(e).__name__}")


def event(what):
    if _log:
        _log.info(f"EVENT  {what}")


def problem(error, where=""):
    """What kind of error and where, but not its text: that could hold something you said."""
    if _log:
        places = " < ".join(f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in reversed(traceback.extract_tb(error.__traceback__)[-6:]))
        _log.error(f"ERROR  {where + ': ' if where else ''}{type(error).__name__} at {places or 'unknown'}")


def start():
    global _log
    if _log:
        return
    FILE.parent.mkdir(parents=True, exist_ok=True)
    book = RotatingFileHandler(FILE, maxBytes=MB, backupCount=1, encoding="utf-8")
    book.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%Y-%m-%d %H:%M:%S"))
    log = logging.getLogger("reze")
    log.setLevel(logging.INFO)
    log.propagate = False
    log.addHandler(book)
    _log = log
    event("started")
    old_thread, old_main = threading.excepthook, sys.excepthook
    threading.excepthook = lambda a: (a.exc_value and problem(a.exc_value, "in the background"), old_thread(a))
    sys.excepthook = lambda t, e, tb: (problem(e, "main"), old_main(t, e, tb))

    def watch():
        while True:
            usage()
            time.sleep(EVERY)

    threading.Thread(target=watch, daemon=True).start()
