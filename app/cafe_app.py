"""Reze as you see her every day: a small glowing bar that pops up on "Hey Reze".

This is what the Rezilon shortcut opens. Everything she can do lives in app.py; this only changes what you see.
"Let's do a video call" opens the cafe, where you see her properly. Hanging up, or closing the cafe, brings the bar back.
The cafe is only loaded during a call. The icon next to the clock closes her completely.
"""

import ctypes
import ctypes.wintypes as wt
import os
import queue
import sys
import threading
import time
from http.server import ThreadingHTTPServer

import webview

import app
import logbook
import script

TITLE = os.environ.get("REZILON_TITLE", "Rezilon")      # the app is called Rezilon; she is still Reze
MINI = f"{TITLE} bar {os.getpid()}"      # never shown; the number makes sure she only ever finds her own window
QUIET = "--quiet" in sys.argv              # started by Windows: she stays idle until you call her
SIZE = (720, 230)                         # the bar's window, before Windows scaling
user32 = ctypes.WinDLL("user32")
gdi32 = ctypes.WinDLL("gdi32")
for name, res, args in (("FindWindowW", wt.HWND, [wt.LPCWSTR, wt.LPCWSTR]), ("WindowFromPoint", wt.HWND, [wt.POINT]), ("GetAncestor", wt.HWND, [wt.HWND, wt.UINT]),
                        ("GetWindowRect", wt.BOOL, [wt.HWND, ctypes.POINTER(wt.RECT)]), ("IsIconic", wt.BOOL, [wt.HWND]), ("ShowWindow", wt.BOOL, [wt.HWND, ctypes.c_int]),
                        ("SetWindowPos", wt.BOOL, [wt.HWND, wt.HWND] + [ctypes.c_int] * 4 + [wt.UINT]), ("GetDpiForWindow", wt.UINT, [wt.HWND]), ("SetForegroundWindow", wt.BOOL, [wt.HWND]),
                        ("SystemParametersInfoW", wt.BOOL, [wt.UINT, wt.UINT, ctypes.c_void_p, wt.UINT]), ("SetWindowRgn", ctypes.c_int, [wt.HWND, wt.HRGN, wt.BOOL]),
                        ("GetWindowLongPtrW", ctypes.c_ssize_t, [wt.HWND, ctypes.c_int]), ("SetWindowLongPtrW", ctypes.c_ssize_t, [wt.HWND, ctypes.c_int, ctypes.c_ssize_t])):
    f = getattr(user32, name)
    f.restype, f.argtypes = res, args
gdi32.CreateRectRgn.restype, gdi32.CreateRectRgn.argtypes = wt.HRGN, [ctypes.c_int] * 4


class BlurBehind(ctypes.Structure):
    _fields_ = [("flags", wt.DWORD), ("enable", wt.BOOL), ("region", wt.HRGN), ("maximized", wt.BOOL)]


def see_through(window, handle):
    """Makes the empty parts of the bar's window really empty: Windows then treats plain black as nothing."""
    from System import Action
    from System.Drawing import Color
    form = window.native

    def black():
        form.BackColor = Color.Black

    form.Invoke(Action(black))
    # The window library turns on Windows' own backdrop, which would show as a dark box around her.
    ctypes.windll.dwmapi.DwmSetWindowAttribute(wt.HWND(handle), 38, ctypes.byref(ctypes.c_int(1)), 4)
    nothing = gdi32.CreateRectRgn(0, 0, -1, -1)
    ctypes.windll.dwmapi.DwmEnableBlurBehindWindow(wt.HWND(handle), ctypes.byref(BlurBehind(3, True, nothing, False)))


def rect(handle):
    r = wt.RECT()
    user32.GetWindowRect(handle, ctypes.byref(r))
    return r


class CafeReze(app.Reze):
    """Sends what happens to the cafe, or to the bar when you can't see the cafe."""

    def __init__(self):
        self._mini_events, self._on_bar, self._bar, self._stay, self._before = queue.Queue(), False, None, False, {}
        self._lamp_turn, self._lamp_lock, self._one_at_a_time = 0, threading.Lock(), threading.RLock()
        self._port, self._cafe, self._on_screen, self._hang_up, self._started, self._past = 0, None, False, False, False, []
        super().__init__()

    def _set(self, state):
        with self._one_at_a_time:        # two changes at once must reach the window in the right order
            super()._set(state)

    def lamp(self, line):
        """You clicked the lamp. She only says something if she was asleep, so she never talks over herself or you."""
        if line not in script.LAMP or self._state != "asleep" or not self._voice.recording(line).exists():
            return False
        self._lamp_turn += 1
        self._voice.stop()
        threading.Thread(target=self._lamp_say, args=(line, self._lamp_turn), daemon=True).start()
        return True

    def _lamp_say(self, line, turn):
        with self._lamp_lock:
            if turn == self._lamp_turn and self._state == "asleep":
                self._voice.speak_saved(line)

    def _cafe_visible(self):
        """True if you are on a call and can see at least half of the cafe."""
        if not self._on_screen:
            return False
        handle = user32.FindWindowW(None, TITLE)
        if not handle or user32.IsIconic(handle):
            return False
        r = rect(handle)
        spots = [(r.left + (r.right - r.left) * x // 4, r.top + (r.bottom - r.top) * y // 4) for x in (1, 2, 3) for y in (1, 2, 3)]
        return sum(user32.GetAncestor(user32.WindowFromPoint(wt.POINT(*s)), 2) == handle for s in spots) >= 5

    def _send(self, kind, data):
        if kind == "mouth" and data:                 # she starts a sentence: its words and its sound, for the subtitles
            self._send("saying", {"text": self._voice.saying, "levels": data})
        if kind == "state" and data != "asleep" and not self._on_bar and not self._stay and self._bar and self._bar._ready and not self._cafe_visible():
            self._on_bar = True
            self._bar._pop_up()
            for early in self._before.values():      # what she says is sent just before she starts talking
                self._mini_events.put(early)
        event = {"kind": kind, "data": data}
        if kind == "message":
            self._past = self._past[-199:] + [[data["who"], data["text"]]]
        if kind == "feeling" or kind == "message" and data["who"] == "reze":
            self._before[kind] = event
        elif kind == "state":
            self._before = {}
        if self._on_bar:
            self._mini_events.put(event)
        if self._cafe and (not self._on_bar or kind in ("message", "mic", "learned")):       # behind the bar, the cafe keeps the history but stays asleep
            self._events.put(event)
        if kind == "state" and data == "asleep":
            self._on_bar = self._stay = False

    # --- the video call ---
    def start(self):
        """The cafe asks this when it opens. Gives it what was said before."""
        if not self._started:
            self._started = True
            super().start()
        while not self._events.empty():        # already in what is handed over here
            self._events.get()
        return self._past

    def _hello(self):
        """Pops up to show you she is running, unless she is busy with you."""
        if self._state == "asleep":
            self._listener.busy()
            self._jobs.put(("greet", None))

    def on_screen(self):
        """The cafe has loaded: show it, and she moves there, even mid-sentence."""
        if not self._cafe:
            return
        own_icon(self._cafe)
        self._cafe.show()
        dark_title()
        self._on_screen, self._on_bar, self._stay = True, False, self._state != "asleep"       # she stays there until she sleeps
        self._mini_events.put({"kind": "state", "data": "asleep"})
        self._events.put({"kind": "mic", "data": not self._muted})
        self._events.put({"kind": "state", "data": self._state})
        self._to_front()

    def _to_front(self):
        handle = user32.FindWindowW(None, TITLE)
        user32.ShowWindow(handle, 9)
        user32.SetForegroundWindow(handle)

    def _call(self):
        if self._cafe:
            if self._on_screen:
                moved, self._on_bar, self._stay = self._on_bar, False, self._state != "asleep"
                self._to_front()
                if moved:
                    self._mini_events.put({"kind": "state", "data": "asleep"})
                    self._events.put({"kind": "state", "data": self._state})
            return
        self._events = queue.Queue()       # a new cafe never gets what an old one missed
        self._cafe = webview.create_window(TITLE, f"http://127.0.0.1:{self._port}/warm.html", js_api=self, width=1000, height=700, min_size=(860, 580), background_color="#0f0906", hidden=True)
        self._cafe.events.closed += self._call_over

    def _call_over(self):
        """However the call ended. She is still here, in the bar."""
        self._cafe, self._on_screen, self._stay = None, False, False

    def sleep_now(self):
        """This also ends a video call."""
        super().sleep_now()
        if self._cafe:
            self._cafe.destroy()

    def _about_window(self, data):
        wish = script.about_call(data)
        if wish == "start":
            if self._on_screen and self._cafe_visible():
                return script.ON_CALL
            self._call()
            return script.CALLING
        if wish == "end" and self._cafe:
            self._hang_up = True
            return script.HUNG_UP
        return None

    def _job(self, kind, data):
        keep_listening = super()._job(kind, data)
        if self._hang_up:
            self._hang_up = False
            if self._cafe:
                self._cafe.destroy()
            return False
        return keep_listening


class Bar:
    """The glass bar's window. It never takes the keyboard from what you are doing."""

    def __init__(self, reze):
        self._reze, self._handle, self._ready, self._picture, self._hiding = reze, None, False, "", 0
        reze._bar = self

    # --- from the page ---
    def ready(self):
        self._handle = user32.FindWindowW(None, MINI)
        style = user32.GetWindowLongPtrW(self._handle, -20)
        user32.ShowWindow(self._handle, 0)
        user32.SetWindowLongPtrW(self._handle, -20, (style | 0x08000080) & ~0x00040000)     # no taskbar button, never focused
        see_through(self._window, self._handle)
        self._ready = True
        self._reze.start()
        if not QUIET:
            self._reze._hello()      # so you can see she has started

    def wait_for_events(self):
        q = self._reze._mini_events
        try:
            found = [q.get(timeout=25)]
        except queue.Empty:
            return []
        while not q.empty():
            found.append(q.get())
        return found

    def shape(self, width, height):
        """Clicks land on the bar only; everything around it stays yours."""
        if not self._ready:       # still rehearsing
            return
        k, r = self._scale(), rect(self._handle)
        w, h = r.right - r.left, r.bottom - r.top
        user32.SetWindowRgn(self._handle, gdi32.CreateRectRgn(int(max(0, w / 2 - width * k / 2)), int(max(0, h - height * k)), int(min(w, w / 2 + width * k / 2)), h), True)

    def move(self, dx, dy):
        k, r = self._scale(), rect(self._handle)
        user32.SetWindowPos(self._handle, None, int(r.left + dx * k), int(r.top + dy * k), 0, 0, 0x0015)

    def gone(self):
        """Hides once she has dropped away, unless you called her again meanwhile."""
        if self._ready and not self._reze._on_bar:
            user32.ShowWindow(self._handle, 0)

    def ring(self):
        self._reze.ring()

    def open_cafe(self):
        self._reze._call()

    # --- inside ---
    def _scale(self):
        return user32.GetDpiForWindow(self._handle) / 96

    def _pop_up(self):
        area = wt.RECT()
        user32.SystemParametersInfoW(48, 0, ctypes.byref(area), 0)       # the screen without the taskbar
        k = self._scale()
        w, h = int(SIZE[0] * k), int(SIZE[1] * k)
        x, y = (area.left + area.right - w) // 2, area.bottom - h
        self._reze._mini_events.put({"kind": "hello", "data": None})
        user32.SetWindowPos(self._handle, wt.HWND(-1), x, y, w, h, 0x0010)
        user32.ShowWindow(self._handle, 8)       # show without taking focus


def open_bar(reze, port):
    reze._port, bar = port, Bar(reze)
    bar._window = webview.create_window(MINI, f"http://127.0.0.1:{port}/mini.html", js_api=bar, width=SIZE[0], height=SIZE[1], x=-4000, y=0, frameless=True, easy_drag=False, resizable=False,
                          on_top=True, focus=False, shadow=False, transparent=True)
    return bar


def clock_icon(reze, window, close):
    """The small icon next to the clock: call her, close her ears, or close her completely."""
    from System import Action
    from System.Drawing import Icon
    from System.Windows.Forms import ContextMenuStrip, NotifyIcon

    def add():
        icon, menu = NotifyIcon(), ContextMenuStrip()
        icon.Icon, icon.Text = Icon(str(app.UI / "rezilon.ico")), "Rezilon"

        def later(act):         # never hold up the window
            return lambda *_: threading.Thread(target=act, daemon=True).start()

        def leave():
            icon.Visible = False
            close()

        menu.Items.Add("Video call").Click += later(reze._call)
        ears = menu.Items.Add("Microphone")
        ears.Click += later(reze.toggle_mic)
        menu.Items.Add("Close Reze").Click += later(leave)

        def opening(*_):
            ears.Text = "Turn microphone on" if reze._muted else "Turn microphone off"

        menu.Opening += opening
        icon.DoubleClick += later(reze._call)
        icon.ContextMenuStrip, icon.Visible = menu, True
        reze._icon = icon

    window.native.Invoke(Action(add))


def own_icon(window):
    from System import Action
    from System.Drawing import Icon

    def put():
        window.native.Icon = Icon(str(app.UI / "rezilon.ico"))

    window.native.Invoke(Action(put))


def dark_title():
    if handle := user32.FindWindowW(None, TITLE):
        ctypes.windll.dwmapi.DwmSetWindowAttribute(wt.HWND(handle), 20, ctypes.byref(ctypes.c_int(1)), 4)


def only_one():
    """Starting her twice doesn't make two of her: the second one asks the first to say hi. Returns the bell it rings."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateEventW.restype, kernel32.CreateEventW.argtypes = wt.HANDLE, [ctypes.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
    kernel32.SetEvent.argtypes, kernel32.WaitForSingleObject.argtypes = [wt.HANDLE], [wt.HANDLE, wt.DWORD]
    bell = kernel32.CreateEventW(None, False, False, f"{TITLE} is running")
    if ctypes.get_last_error() == 183:
        if not QUIET:
            kernel32.SetEvent(bell)
        sys.exit()
    return lambda: kernel32.WaitForSingleObject(bell, 0xFFFFFFFF)


if __name__ == "__main__":
    rung = only_one()
    logbook.start()
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(TITLE)       # her own place on the taskbar, not Python's
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.Files)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    reze = CafeReze()
    bar = open_bar(reze, server.server_port)

    def close():
        reze._shut_down()
        os._exit(0)

    def answer():
        while True:
            rung()
            if bar._ready:
                reze._hello()

    threading.Thread(target=answer, daemon=True).start()
    bar._window.events.loaded += lambda: clock_icon(reze, bar._window, close)
    webview.start()
    close()
