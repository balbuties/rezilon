"""Finds the window of an app that is already open, brings it to the front and makes it big."""

import ctypes
import os
import re
import time
from ctypes import wintypes as w
from pathlib import PureWindowsPath

# Private copies of the Windows libraries, so these settings can't disturb anyone else's.
user32, kernel32, dwmapi = (ctypes.WinDLL(n) for n in ("user32", "kernel32", "dwmapi"))
CALLBACK = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
user32.EnumWindows.argtypes = [CALLBACK, w.LPARAM]
user32.GetWindow.argtypes, user32.GetWindow.restype = [w.HWND, w.UINT], w.HWND
user32.GetForegroundWindow.restype = w.HWND
user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
user32.GetWindowLongW.argtypes = [w.HWND, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
user32.ShowWindowAsync.argtypes = [w.HWND, ctypes.c_int]
for f in ("IsWindowVisible", "IsIconic", "IsZoomed", "SetForegroundWindow"):
    getattr(user32, f).argtypes = [w.HWND]
kernel32.OpenProcess.argtypes, kernel32.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
kernel32.CloseHandle.argtypes = [w.HANDLE]
dwmapi.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]

GW_OWNER, GWL_STYLE, GWL_EXSTYLE, CLOAKED = 4, -16, -20, 14
TOOL_WINDOW, HAS_MAXIMIZE = 0x80, 0x10000
MAXIMIZE, RESTORE = 3, 9
ALT, KEY_UP = 0x12, 2


def _squash(text):
    return re.sub(r"[^\w]", "", text).lower()


def _pid(hwnd):
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _program(pid):
    """The program's file name without .exe, like 'discord'."""
    handle = kernel32.OpenProcess(0x1000, False, pid)      # may only ask its name
    if not handle:
        return ""
    try:
        path, size = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
        worked = kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size))
        return _squash(PureWindowsPath(path.value).stem) if worked else ""
    finally:
        kernel32.CloseHandle(handle)


def _on_screen(hwnd):
    cloaked = w.DWORD()
    dwmapi.DwmGetWindowAttribute(hwnd, CLOAKED, ctypes.byref(cloaked), 4)
    return bool(user32.IsWindowVisible(hwnd)) and not cloaked.value


def _all():
    """Every main window as (hwnd, pid, title), front to back. Includes ones hidden in the tray."""
    found = []

    def add(hwnd, _):
        title = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, title, 512)
        if (title.value not in ("", "Program Manager") and not user32.GetWindow(hwnd, GW_OWNER)
                and not user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & TOOL_WINDOW):
            found.append((hwnd, _pid(hwnd), title.value))
        return True

    user32.EnumWindows(CALLBACK(add), 0)
    return [f for f in found if f[1] != os.getpid()]


def find(name, app_id):
    """The app's (window on screen or None, whether it is running at all)."""
    file = re.search(r"([^\\.]+)\.exe(?:\.\d+)?$", app_id, re.I)      # ...\Steam.exe, or ...WINWORD.EXE.15
    programs = {_squash(name), _squash(file[1] if file else app_id)}
    wanted = name.lower()
    by_program, by_title = [], []
    for hwnd, pid, title in _all():
        title = title.replace("\u200b", "").lower()
        program = _program(pid)
        if program == "explorer" and not _on_screen(hwnd):
            continue      # Windows keeps a spare File Explorer window hidden, which isn't really open
        if program in programs:
            by_program.append(hwnd)
        elif title == wanted or re.search(rf"\s[-–—|]\s(mozilla )?{re.escape(wanted)}$", title):
            by_title.append(hwnd)
    matches = by_program + by_title
    return next((h for h in matches if _on_screen(h)), None), bool(matches)


def _in_front(hwnd):
    front = user32.GetForegroundWindow()
    return bool(front) and (front == hwnd or _pid(front) == _pid(hwnd))


def enlarge(hwnd):
    """Bring a window to the front and fill the screen. True only if it really happened."""
    can_grow = bool(user32.GetWindowLongW(hwnd, GWL_STYLE) & HAS_MAXIMIZE)
    if can_grow and not user32.IsZoomed(hwnd):
        user32.ShowWindowAsync(hwnd, MAXIMIZE)
    elif user32.IsIconic(hwnd):
        user32.ShowWindowAsync(hwnd, RESTORE)      # fixed-size windows and games only come back up

    def done():
        return _in_front(hwnd) and not user32.IsIconic(hwnd) and (not can_grow or bool(user32.IsZoomed(hwnd)))

    for _ in range(15):
        time.sleep(0.1)
        if done():
            return True
        if not _in_front(hwnd) and not user32.SetForegroundWindow(hwnd):
            # Windows only lets a program switch windows right after a key press, so tap Alt.
            user32.keybd_event(ALT, 0, 0, 0)
            user32.SetForegroundWindow(hwnd)
            user32.keybd_event(ALT, 0, KEY_UP, 0)
    return done()
