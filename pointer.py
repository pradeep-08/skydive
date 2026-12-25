"""Turns the real Windows pointer into the helper's black arrow while it acts, and back again.

There is only ever one pointer on screen. It is never hidden: if the helper were killed half-way, the arrow
would simply stay black until the helper starts again or you sign out.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as w

from PIL import Image

from layered import BITMAPINFOHEADER, gdi32, user32

# arrow, text, busy, busy in background, hand
SHAPES = (32512, 32513, 32514, 32650, 32649)
SPI_SETCURSORS = 0x57


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", w.BOOL), ("xHotspot", w.DWORD), ("yHotspot", w.DWORD),
                ("hbmMask", w.HBITMAP), ("hbmColor", w.HBITMAP)]


user32.CreateIconIndirect.restype = w.HANDLE
user32.CreateIconIndirect.argtypes = (ctypes.POINTER(ICONINFO),)
user32.SetSystemCursor.argtypes = (w.HANDLE, w.DWORD)
gdi32.CreateBitmap.restype = w.HBITMAP
gdi32.CreateBitmap.argtypes = (ctypes.c_int, ctypes.c_int, w.UINT, w.UINT, ctypes.c_void_p)


def _cursor(img: Image.Image, tip: tuple[float, float]) -> int:
    wd, ht = img.size
    bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), wd, -ht, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = ctypes.c_void_p()
    colour = gdi32.CreateDIBSection(None, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    r, g, b, a = img.convert("RGBA").split()
    data = Image.merge("RGBA", (b, g, r, a)).tobytes()  # cursors take plain, not premultiplied, alpha
    ctypes.memmove(bits, data, len(data))
    mask = gdi32.CreateBitmap(wd, ht, 1, 1, bytes(((wd + 15) // 16) * 2 * ht))
    info = ICONINFO(False, round(tip[0]), round(tip[1]), mask, colour)
    handle = user32.CreateIconIndirect(ctypes.byref(info))
    gdi32.DeleteObject(mask)
    gdi32.DeleteObject(colour)
    return handle


class AgentPointer:
    def __init__(self, img: Image.Image, tip: tuple[float, float]):
        self.img, self.tip, self.on = img, tip, False

    def show(self, on: bool) -> None:
        if on == self.on:
            return
        self.on = on
        if not on:
            restore()
            return
        for shape in SHAPES:
            handle = _cursor(self.img, self.tip)
            if handle:
                user32.SetSystemCursor(handle, shape)  # Windows takes over (and frees) the handle


def restore() -> None:
    """Load the user's own pointers again from their Windows settings."""
    user32.SystemParametersInfoW(SPI_SETCURSORS, 0, None, 0)
