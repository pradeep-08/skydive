"""The companion, in two separate parts:
- the flower, with a frosted pill (task name, stop button) and a close button; the top bar turns into it while the helper
  listens or works, so only one of the two is ever on screen;
- the pointer: while the helper acts, the real Windows pointer becomes a black arrow and glides to each spot.

Smoothness comes from three things:
- every frame is drawn once, ahead of time, into a sprite sheet that Windows keeps as one bitmap;
- it runs on its own thread, paced by the desktop compositor (DwmFlush), so it follows the display's refresh rate;
- motion depends on elapsed time, never on a frame count.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import hashlib
import math
import os
import threading
import time

from PIL import Image

import render as R
import winput
from pointer import AgentPointer, restore
from layered import (BITMAPINFOHEADER, BLENDFUNCTION, HWND_TOPMOST, Sprite, WS_EX_TRANSPARENT, gdi32,
                     premultiplied_bgra, user32)

dwmapi = ctypes.WinDLL("dwmapi")
FRAMES = {"idle": 72, "listening": 72}  # frames in one seamless loop: a turn by exactly one petal
FRAMES_REST = 48
PERIOD = 3.2         # seconds for a loop
PERIOD_BUSY = 2.4    # a little livelier while it works
FADE_IN, FADE_OUT = 0.14, 0.18
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "workspace", "frames")
HOME_Y = 40          # logical px from the top of the screen to the flower's centre
PILL_DY = 19         # from there to the top of the pill or card
KINDS = ("idle", "listening", "done", "paused", "error")


def strip(frames: list[Image.Image]) -> Image.Image:
    fw, fh = frames[0].size
    img = Image.new("RGBA", (fw, fh * len(frames)))
    for i, im in enumerate(frames):
        img.paste(im, (0, i * fh))
    return img


def pack(frames: list[Image.Image]) -> tuple:
    return (*frames[0].size, len(frames), premultiplied_bgra(strip(frames)))


class Sheet:
    """Frames of one size stacked in a single bitmap. Create and use it on one thread."""

    def __init__(self, frames):
        """`frames` is a list of images, or the result of pack() made earlier on another thread."""
        self.w, self.h, self.n, data = frames if isinstance(frames, tuple) else pack(frames)
        bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), self.w, -self.h * self.n, 1, 32, 0, 0, 0, 0, 0, 0)
        self.dc = gdi32.CreateCompatibleDC(None)
        bits = ctypes.c_void_p()
        self.bmp = gdi32.CreateDIBSection(self.dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        if not self.bmp:
            raise OSError("CreateDIBSection failed")
        ctypes.memmove(bits, data, len(data))
        self.old = gdi32.SelectObject(self.dc, self.bmp)

    def free(self) -> None:
        if self.dc:
            gdi32.SelectObject(self.dc, self.old)
            gdi32.DeleteObject(self.bmp)
            gdi32.DeleteDC(self.dc)
            self.dc = None


class Layer(Sprite):
    """A window that shows one frame of a Sheet; a call costs a fraction of a millisecond."""

    def __init__(self):
        super().__init__(None)
        self.last = None
        self.solid = False

    def draw(self, sheet: Sheet, i: int, x: float, y: float, alpha: float) -> None:
        x, y, a = round(x), round(y), max(0, min(255, round(alpha * 255)))
        now = (sheet, i, x, y, a)
        if now != self.last:
            self.last = now
            blend = BLENDFUNCTION(0, 0, a, 1)
            user32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(w.POINT(x, y)),
                                       ctypes.byref(w.SIZE(sheet.w, sheet.h)), sheet.dc,
                                       ctypes.byref(w.POINT(0, i * sheet.h)), 0, ctypes.byref(blend), 2)
            self.pos, self.size = (x, y), (sheet.w, sheet.h)
        if not self.visible:
            user32.ShowWindow(self.hwnd, 4)
            user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)
            self.visible = True

    def clickable(self, on: bool) -> None:
        if on != self.solid:
            self.solid = on
            ex = user32.GetWindowLongPtrW(self.hwnd, -20)
            user32.SetWindowLongPtrW(self.hwnd, -20, ex & ~WS_EX_TRANSPARENT if on else ex | WS_EX_TRANSPARENT)

    def hide(self) -> None:
        super().hide()
        self.last = None


def work_area() -> tuple[int, int, int, int]:
    r = w.RECT()
    user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0)
    return r.left, r.top, r.right, r.bottom


class Companion(threading.Thread):
    """Call set / fly_to from any thread; only this thread touches the windows."""

    def __init__(self, scale: float, on_stop, log=lambda *a: None):
        super().__init__(daemon=True, name="companion")
        self.s, self.on_stop, self.log = scale, on_stop, log
        self.title = ""                # the task name shown in the pill
        self.sub = ""                  # small second line: model and tokens so far
        self.label = ""                # what it is doing now (the top bar shows this)
        self.card = False              # the top bar shows a question or answer under the flower, so no pill
        self.raise_flower = False      # put the flower back in front of that card
        self.dismissed = False         # the user pressed the close button for this task
        self._state = "hidden"
        self._shown = "idle"           # the look kept while fading out
        self.until = 0.0
        self.arrow_on = False          # the pointer turns black with the first action of a task
        self.flight = None             # (x0, y0, x1, y1, t0, seconds, event)
        self.quiet_until = 0.0         # no buttons around the helper's own clicks
        self.alpha = 0.0
        self.sheets: dict[str, Sheet] = {}
        self.pills: dict = {}
        self.frames: dict[str, list] = {}
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.closing = False
        self.cache_key = "0"
        self.stats: list[float] | None = None  # frame times in ms, for the self-check
        self.start()

    # -- called by the app
    @property
    def state(self) -> str:
        return self._state

    @state.setter
    def state(self, value: str) -> None:
        self._state = value
        self.wake.set()

    @property
    def visible(self) -> bool:
        return self._state != "hidden" and not self.dismissed

    @property
    def showing(self) -> bool:
        """True while it takes the bar's place, fading out included."""
        return self.visible or self.alpha > 0.35

    def set(self, state: str, label: str = "", hold: float = 0.0) -> None:
        with self.lock:
            self.label = label
            self.until = time.perf_counter() + hold if hold else 0.0
            if state in ("hidden", "listening"):
                self._land()
            if state in ("hidden", "listening", "done", "error"):
                self.arrow_on = False
            if state == "listening":
                self.dismissed = False
            self.state = state

    def begin(self, title: str) -> None:
        self.title, self.dismissed = " ".join(title.split()), False

    def home(self) -> tuple[float, float]:
        """Where the flower's centre stays: the top centre, where the bar is."""
        l, t, r, b = work_area()
        return (l + r) / 2, t + HOME_Y * self.s

    def fly_to(self, x: float, y: float, label: str, done: threading.Event) -> None:
        """Glide the pointer to (x, y), then set `done`."""
        with self.lock:
            self._land()
            self.label = label
            if self.dismissed:
                done.set()
                return
            hx, hy = self.home()
            if abs(x - hx) < 170 * self.s and abs(y - hy) < 90 * self.s:
                self.quiet_until = time.perf_counter() + 2.0
            self.arrow_on = True
            x0, y0 = winput.cursor()
            dist = math.hypot(x - x0, y - y0)
            self.flight = (x0, y0, x, y, time.perf_counter(), min(0.22, 0.1 + dist / (14000 * self.s)), done)
            self.until = 0.0
            self.state = "working"

    def close(self) -> None:
        self.closing = True
        self.wake.set()
        self.join(1)

    def _land(self) -> None:
        """End a flight early; whoever waits for it must never be left waiting."""
        if self.flight:
            self.flight[6].set()
            self.flight = None

    # -- drawing
    def _load(self, kind: str) -> None:
        """Frames are drawn once and kept in workspace/frames; later starts just read them."""
        n = FRAMES.get(kind, FRAMES_REST)
        path = os.path.join(CACHE, f"{kind}-{self.cache_key}.png")
        try:
            with Image.open(path) as im:
                img = im.convert("RGBA")
        except OSError:
            frames = []
            for i in range(n):
                frames.append(R.flower(self.s, kind, i / n))
                time.sleep(0.004)  # let the rest of the app breathe
            img = strip(frames)
            part = f"{path}.{os.getpid()}.part"
            img.save(part, "PNG", compress_level=1)
            os.replace(part, path)
        self.frames[kind] = (img.width, img.height // n, n, premultiplied_bgra(img))

    def _prepare(self) -> None:
        try:
            os.makedirs(CACHE, exist_ok=True)
            with open(R.__file__, "rb") as f:  # a changed drawing or display scale makes new frames
                self.cache_key = hashlib.sha256(f.read() + f"{self.s:.4f}/{FRAMES}/{FRAMES_REST}".encode()).hexdigest()[:12]
            for name in os.listdir(CACHE):
                if name.endswith(".part") or (name.endswith(".png") and self.cache_key not in name):
                    os.remove(os.path.join(CACHE, name))
        except OSError as e:
            self.log("companion cache:", repr(e))
        for kind in KINDS:
            try:
                self._load(kind)
            except Exception as e:  # a missing look falls back to the idle one
                self.log("companion frames:", kind, repr(e))

    def _sheet(self, kind: str) -> Sheet:
        frames = self.frames.pop(kind, None)
        if frames:
            self.sheets[kind] = Sheet(frames)
        return self.sheets.get(kind) or self.sheets["first"]

    def _pill(self, text: str, stop: bool):
        key = (text, stop)
        if key not in self.pills:
            if len(self.pills) >= 12:
                self.pills.pop(next(iter(self.pills)))[0].free()
            imgs, body, button = R.task_pill(self.s, text, stop)
            self.pills[key] = (Sheet(imgs), body, button)
        return self.pills[key]

    def _look(self) -> tuple[str, str, bool]:
        st, title = self._state, self.title or "Working"
        if st == "listening":
            return "listening", self.label or "Listening", True
        if st == "paused":
            return "paused", self.label or "Needs your OK", self.label != "Stopped"
        if st == "done":
            return "done", "Done", False
        if st == "error":
            return "error", self.label or "Something went wrong", False
        return "idle", f"{title}\n{self.sub}" if self.sub else title, True

    # -- the thread
    def run(self) -> None:
        try:
            self.flower, self.pill, self.cross = Layer(), Layer(), Layer()
            self.sheets["first"] = Sheet([R.flower(self.s, "idle", 0.0)])
            restore()  # in case an earlier run was killed while it was acting
            self.pointer = AgentPointer(*R.agent_cursor(self.s))
            self.cross_alpha, self.flower_front = 0.0, False
            self.cross_sheet = Sheet(R.close_button(self.s))
            threading.Thread(target=self._prepare, daemon=True).start()
        except Exception as e:
            self.log("companion could not start:", repr(e))
            return
        self.look = ("idle", "", False)
        self.phase, self.was_down, self.armed = 0.0, False, None
        last = time.perf_counter()
        while not self.closing:
            self._messages()
            self.pointer.show(self.arrow_on and self.visible)
            if self.alpha <= 0 and not self.visible:
                with self.lock:
                    self._land()
                self.wake.wait(0.1)
                self.wake.clear()
                last = time.perf_counter()
                continue
            now = time.perf_counter()
            dt, last = now - last, now
            try:
                self._frame(now, min(dt, 0.05))
            except Exception as e:
                self.log("companion:", repr(e))
                with self.lock:
                    self._land()
                time.sleep(0.05)
            if self.stats is not None:
                self.stats.append(dt * 1000)
            t = time.perf_counter()
            if dwmapi.DwmFlush() != 0 or time.perf_counter() - t < 0.0005:
                time.sleep(0.004)  # no compositor to wait for (locked screen, display off)

        self.pointer.show(False)

    def _messages(self) -> None:
        m = w.MSG()
        while user32.PeekMessageW(ctypes.byref(m), None, 0, 0, 1):
            user32.DispatchMessageW(ctypes.byref(m))

    def _move(self, now: float) -> None:
        if self.flight:
            x0, y0, x1, y1, t0, secs, done = self.flight
            k = min(1.0, (now - t0) / secs)
            e = 1 - (1 - k) ** 4
            lift = math.sin(math.pi * e) * min(26 * self.s, abs(x1 - x0) * 0.06)  # a slight arc
            winput.move(round(x0 + (x1 - x0) * e), round(y0 + (y1 - y0) * e - lift))
            if k >= 1:
                winput.move(x1, y1)
                self.flight = None
                done.set()

    def _frame(self, now: float, dt: float) -> None:
        with self.lock:
            if self.until and now > self.until:
                self.until = 0.0
                self._state, self.arrow_on = "hidden", False
            up = self.visible
            if not up:
                self._land()
            self._move(now)
            if up:
                self.look = self._look()
        x, y = self.home()
        kind, text, stop = self.look
        self.alpha = min(1.0, self.alpha + dt / FADE_IN) if up else max(0.0, self.alpha - dt / FADE_OUT)
        if self.alpha <= 0:
            self.cross_alpha = 0.0
            for layer in (self.flower, self.pill, self.cross):
                layer.clickable(False)
                layer.hide()
            return
        ease = self.alpha * self.alpha * (3 - 2 * self.alpha)
        y += (1 - ease) * 8 * self.s
        self.phase = (self.phase + dt / (PERIOD_BUSY if kind in ("idle", "listening") and up else PERIOD)) % 1.0
        sheet = self._sheet(kind)
        pill, (bx, by, bw, bh), button = self._pill(text, stop)

        # the pill hangs centred under the flower, kept on screen
        l, t, r, b = work_area()
        gap = 8 * self.s
        px = max(l + gap, min(r - gap - bw, x - bw / 2)) - bx
        py = min(b - gap - bh, y + PILL_DY * self.s) - by
        cs = self.cross_sheet
        cx, cy = x - 25 * self.s - cs.w / 2, y - 23 * self.s - cs.h / 2

        card = self.card
        over = self._buttons(now, stop and up and not card, px, py, button, cx, cy)
        if card:
            self.pill.hide()
        else:
            self.pill.draw(pill, 1 if over == "stop" and pill.n > 1 else 0, px, py, ease)
        self.flower.draw(sheet, int(self.phase * sheet.n) % sheet.n, x - sheet.w / 2, y - sheet.h / 2, ease)
        if self.raise_flower or (not card and not self.flower_front):
            self.raise_flower = False
            user32.SetWindowPos(self.flower.hwnd, HWND_TOPMOST, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)
        self.flower_front = not card
        # the close button shows only while the pointer is near the flower
        mx, my = winput.cursor()
        near = stop and not card and kind != "listening" and now > self.quiet_until and not self.flight \
            and math.hypot(mx - x, my - y) < 46 * self.s
        self.cross_alpha = min(1.0, self.cross_alpha + dt / FADE_IN) if near else max(0.0, self.cross_alpha - dt / FADE_OUT)
        if self.cross_alpha > 0:
            self.cross.draw(cs, 1 if over == "close" else 0, cx, cy, ease * self.cross_alpha)
        elif self.cross.visible:
            self.cross.hide()

    def _buttons(self, now, active, px, py, button, cx, cy) -> str | None:
        """Buttons take the mouse only while the pointer is on them, and never around the helper's own clicks."""
        over = None
        down = bool(user32.GetAsyncKeyState(0x01) & 0x8000)
        dragging = down and self.was_down and not self.armed  # pressed elsewhere: never catch that drag
        if active and now > self.quiet_until and not dragging:
            mx, my = winput.cursor()
            half = self.cross_sheet.w / 2
            if self.look[0] != "listening" and math.hypot(mx - cx - half, my - cy - half) <= 11 * self.s:
                over = "close"
            elif button and math.hypot(mx - px - button[0], my - py - button[1]) <= button[2]:
                over = "stop"
        self.pill.clickable(over == "stop")
        self.cross.clickable(over == "close")
        if down and not self.was_down:
            self.armed = over
        elif not down and self.was_down:
            if over and over == self.armed:
                if over == "close":
                    self.dismissed = True
                else:
                    self.on_stop()
            self.armed = None
        self.was_down = down
        return over
