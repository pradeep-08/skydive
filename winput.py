"""Windows screen capture and input for Freefall Helper (primary monitor only).

Coordinates handed to the model are pixels of the scaled screenshot; `Screen`
maps them back to physical screen pixels. The process is made per-monitor DPI
aware on import so capture and input agree.
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as w
import io
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetForegroundWindow.restype = w.HWND
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.OpenProcess.restype = w.HANDLE

try:  # per-monitor v2, so capture and SetCursorPos use physical pixels
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        user32.SetProcessDPIAware()

import mss  # noqa: E402  (after DPI awareness)
from PIL import Image, ImageChops  # noqa: E402

MAX_WIDTH = 1280
JPEG_QUALITY = 72
AGENT_TAG = 0x46524545  # "FREE" in dwExtraInfo: marks the agent's own input

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("mouseData", w.DWORD), ("dwFlags", w.DWORD),
                ("time", w.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD), ("time", w.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", w.DWORD), ("wParamL", w.WORD), ("wParamH", w.WORD)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", w.DWORD), ("u", _U)]


user32.SendInput.argtypes = (w.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = w.UINT

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x1, 0x2, 0x4
MOUSE = {
    "left": (0x0002, 0x0004),
    "right": (0x0008, 0x0010),
    "middle": (0x0020, 0x0040),
}
MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x0800, 0x01000

VK = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "windows": 0x5B,
    "cmd": 0x5B, "super": 0x5B, "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B,
    "tab": 0x09, "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "space": 0x20, "up": 0x26,
    "down": 0x28, "left": 0x25, "right": 0x27, "home": 0x24, "end": 0x23, "pageup": 0x21,
    "pgup": 0x21, "pagedown": 0x22, "pgdn": 0x22, "insert": 0x2D, "capslock": 0x14,
    "printscreen": 0x2C, "menu": 0x5D, "apps": 0x5D,
}
VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})
EXTENDED = {0x26, 0x28, 0x25, 0x27, 0x24, 0x23, 0x21, 0x22, 0x2D, 0x2E, 0x5B, 0x5D}
MODIFIERS = {0x11, 0x10, 0x12, 0x5B}


def _send(*inputs: INPUT) -> None:
    arr = (INPUT * len(inputs))(*inputs)
    if user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)) != len(inputs):
        raise OSError(f"SendInput was blocked (error {ctypes.get_last_error()}); "
                      "an app running as administrator may be in front")


def _key(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    if vk in EXTENDED:
        flags |= KEYEVENTF_EXTENDEDKEY
    return INPUT(type=INPUT_KEYBOARD, u=_U(ki=KEYBDINPUT(vk, scan, flags, 0, AGENT_TAG)))


def _mouse(flags: int, data: int = 0) -> INPUT:
    return INPUT(type=INPUT_MOUSE, u=_U(mi=MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, AGENT_TAG)))


def _changed(a: Image.Image, b: Image.Image) -> float:
    """The share of the picture that differs (a blinking caret is far below 0.4 %)."""
    if a.size != b.size:
        return 1.0
    hist = ImageChops.difference(a, b).histogram()
    return sum(hist[12:]) / (a.width * a.height)


class Screen:
    """The primary monitor and the scale of the last screenshot."""

    def __init__(self) -> None:
        self._sct = mss.mss()
        mon = self._sct.monitors[1]
        self.left, self.top, self.width, self.height = mon["left"], mon["top"], mon["width"], mon["height"]
        self.img_w, self.img_h = self._fit()
        self.last: Image.Image | None = None

    def _fit(self) -> tuple[int, int]:
        if self.width <= MAX_WIDTH:
            return self.width, self.height
        return MAX_WIDTH, round(self.height * MAX_WIDTH / self.width)

    def _grab(self) -> Image.Image:
        mon = self._sct.monitors[1]
        self.left, self.top, self.width, self.height = mon["left"], mon["top"], mon["width"], mon["height"]
        raw = self._sct.grab(mon)
        return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    def screenshot_b64(self) -> str | None:
        """A JPEG of the screen, or None when nothing visible changed since the last one."""
        img = self._grab()
        self.img_w, self.img_h = self._fit()
        if img.size != (self.img_w, self.img_h):
            img = img.resize((self.img_w, self.img_h), Image.LANCZOS)
        if self.last is not None and self.last.size == img.size:
            diff = ImageChops.difference(self.last, img).convert("L")
            if diff.getextrema()[1] < 24:
                return None
        self.last = img
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=JPEG_QUALITY)
        return base64.b64encode(buf.getvalue()).decode()

    def _thumb(self) -> Image.Image:
        return self._grab().reduce(16).convert("L")

    def settle(self, least: float, most: float, since: Image.Image | None = None) -> None:
        """Wait until the screen stops changing: at least `least` and at most `most` seconds.
        With `since` (a _thumb from before the action), first wait for something to happen at all."""
        start = time.perf_counter()
        time.sleep(least)
        prev = self._thumb()
        moved = since is None or _changed(since, prev) > 0.02
        still = 0
        while time.perf_counter() - start < most:
            time.sleep(0.08)
            now = self._thumb()
            moved = moved or _changed(since, now) > 0.02
            still = still + 1 if _changed(prev, now) < 0.004 else 0
            prev = now
            if moved and still >= (2 if since is not None else 1):
                return

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        if not (0 <= x <= self.img_w and 0 <= y <= self.img_h):
            raise ValueError(f"({x}, {y}) is outside the {self.img_w}x{self.img_h} screenshot")
        sx = self.left + round(x * self.width / self.img_w)
        sy = self.top + round(y * self.height / self.img_h)
        return min(sx, self.left + self.width - 1), min(sy, self.top + self.height - 1)


def cursor() -> tuple[int, int]:
    p = w.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def foreground_exe() -> str:
    """The program of the window in front, e.g. chrome.exe."""
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(w.HWND(user32.GetForegroundWindow()), ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)
    if not h:
        return ""
    try:
        buf, n = ctypes.create_unicode_buffer(600), w.DWORD(600)
        ok = kernel32.QueryFullProcessImageNameW(w.HANDLE(h), 0, buf, ctypes.byref(n))
        return buf.value.rsplit("\\", 1)[-1].lower() if ok else ""
    finally:
        kernel32.CloseHandle(w.HANDLE(h))


def move(x: int, y: int) -> None:
    user32.SetCursorPos(int(x), int(y))


def glide(x: int, y: int, duration: float = 0.12) -> None:
    """Move the pointer to physical (x, y) in a short visible glide."""
    x0, y0 = cursor()
    if abs(x - x0) <= 2 and abs(y - y0) <= 2:  # the companion already brought it here
        user32.SetCursorPos(x, y)
        return
    winmm = ctypes.windll.winmm
    winmm.timeBeginPeriod(1)  # so the short sleeps below are really short
    try:
        t0 = time.perf_counter()
        while (t := (time.perf_counter() - t0) / duration) < 1:
            t = t * t * (3 - 2 * t)
            user32.SetCursorPos(round(x0 + (x - x0) * t), round(y0 + (y - y0) * t))
            time.sleep(0.006)
    finally:
        winmm.timeEndPeriod(1)
    user32.SetCursorPos(x, y)


def click(x: int, y: int, button: str = "left", count: int = 1) -> None:
    down, up = MOUSE[button]
    glide(x, y)
    for i in range(count):
        _send(_mouse(down), _mouse(up))
        if i + 1 < count:
            time.sleep(0.06)


def drag(x1: int, y1: int, x2: int, y2: int) -> None:
    down, up = MOUSE["left"]
    glide(x1, y1)
    _send(_mouse(down))
    try:
        time.sleep(0.08)
        glide(x2, y2, 0.35)
        time.sleep(0.08)
    finally:
        _send(_mouse(up))


def scroll(x: int, y: int, direction: str, amount: int) -> None:
    glide(x, y, 0.12)
    sign = 1 if direction in ("up", "right") else -1
    flag = MOUSEEVENTF_HWHEEL if direction in ("left", "right") else MOUSEEVENTF_WHEEL
    for _ in range(max(1, min(amount, 30))):
        _send(_mouse(flag, sign * 120))
        time.sleep(0.02)


def _vk_for(name: str) -> int:
    name = name.strip().lower()
    if name in VK:
        return VK[name]
    if len(name) == 1:
        if name.isalnum():
            return ord(name.upper())
        res = user32.VkKeyScanW(ord(name))
        if res != -1:
            return res & 0xFF
    raise ValueError(f"unknown key {name!r}")


def press(combo: str) -> None:
    """Press a combination like 'ctrl+s', 'alt+tab', 'enter' or 'win'."""
    parts = [p for p in combo.replace(" ", "").split("+") if p] if combo.strip() != "+" else ["+"]
    if not parts:
        raise ValueError("no keys given")
    vks = [_vk_for(p) for p in parts]
    downs = [_key(v) for v in vks]
    ups = [_key(v, flags=KEYEVENTF_KEYUP) for v in reversed(vks)]
    try:
        _send(*downs)
        time.sleep(0.03)
    finally:
        _send(*ups)


KEY_GAP = 0.02  # seconds between characters; the new Notepad repeats or drops letters that come faster


def foreground() -> int:
    return user32.GetForegroundWindow() or 0


def type_text(text: str) -> None:
    """Type `text`; every newline is an Enter key. Long lines are pasted: faster, and apps cannot garble them."""
    target = foreground()
    winmm = ctypes.windll.winmm
    winmm.timeBeginPeriod(1)  # otherwise each short pause below lasts 15.6 ms
    try:
        body = text.rstrip("\n")
        if len(body) >= PASTE_FROM and _paste(body):
            text = text[len(body):]
        for n, ch in enumerate(text):
            if foreground() != target:  # never let the rest land in another window
                raise ValueError(f"another window came to the front after {n} of {len(text)} characters; typing stopped")
            if ch == "\n":
                press("enter")
            elif ch == "\t":
                press("tab")
            elif ch != "\r":
                units = ch.encode("utf-16-le")
                for i in range(0, len(units), 2):
                    code = int.from_bytes(units[i:i + 2], "little")
                    _send(_key(0, code, KEYEVENTF_UNICODE), _key(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
                    time.sleep(KEY_GAP)
    finally:
        winmm.timeEndPeriod(1)


# ---------------------------------------------------------------- clipboard (for long text)

PASTE_FROM = 40
CF_UNICODETEXT = 13
TEXT_ONLY = {1, 7, 13, 16}  # text formats Windows makes from each other
kernel32.GlobalAlloc.restype = w.HGLOBAL
kernel32.GlobalAlloc.argtypes = (w.UINT, ctypes.c_size_t)
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = (w.HGLOBAL,)
kernel32.GlobalUnlock.argtypes = (w.HGLOBAL,)
user32.OpenClipboard.argtypes = (w.HWND,)
user32.GetClipboardData.restype = w.HANDLE
user32.GetClipboardData.argtypes = (w.UINT,)
user32.SetClipboardData.restype = w.HANDLE
user32.SetClipboardData.argtypes = (w.UINT, w.HANDLE)


def _open_clipboard() -> bool:
    for _ in range(10):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def _global(data: bytes) -> int:
    h = kernel32.GlobalAlloc(0x2, len(data))
    ctypes.memmove(kernel32.GlobalLock(h), data, len(data))
    kernel32.GlobalUnlock(h)
    return h


def _put(text: str | None, temporary: bool) -> bool:
    if not _open_clipboard():
        return False
    try:
        user32.EmptyClipboard()
        if text is None:
            return True
        ok = bool(user32.SetClipboardData(CF_UNICODETEXT, _global(text.encode("utf-16-le") + b"\0\0")))
        if temporary:  # keep it out of the Win+V history
            fmt = user32.RegisterClipboardFormatW("CanIncludeInClipboardHistory")
            user32.SetClipboardData(fmt, _global(bytes(4)))
        return ok
    finally:
        user32.CloseClipboard()


def _read_clipboard() -> tuple[bool, str | None]:
    """(safe to replace, its text). Pictures, files and formatted text cannot be put back, so they are not safe."""
    if not _open_clipboard():
        return False, None
    try:
        fmt, kinds = 0, set()
        while fmt := user32.EnumClipboardFormats(fmt):
            name = ctypes.create_unicode_buffer(80)
            user32.GetClipboardFormatNameW(fmt, name, 80)
            if not name.value.startswith("Chromium internal source"):  # only says which page the text came from
                kinds.add(fmt)
        if not kinds:
            return True, None
        if not kinds <= TEXT_ONLY or CF_UNICODETEXT not in kinds:
            return False, None
        h = user32.GetClipboardData(CF_UNICODETEXT)
        p = kernel32.GlobalLock(h) if h else None
        if not p:
            return False, None
        try:
            return True, ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def _paste(text: str) -> bool:
    """Paste through the clipboard and put the user's own text back. False: nothing was done, type it instead."""
    safe, before = _read_clipboard()
    if not safe or not _put(text.replace("\r\n", "\n").replace("\n", "\r\n"), True):
        return False
    try:
        press("ctrl+v")
        time.sleep(0.35)  # the app reads the clipboard a moment later
    finally:
        _put(before, False)
    return True
