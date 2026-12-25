"""Per-pixel-alpha topmost windows (UpdateLayeredWindow) for smooth, glowing sprites."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import os
import tkinter as tk

from PIL import Image, ImageChops

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

user32.GetDC.restype = w.HDC
user32.GetDC.argtypes = (w.HWND,)
user32.ReleaseDC.argtypes = (w.HWND, w.HDC)
gdi32.CreateCompatibleDC.restype = w.HDC
gdi32.CreateCompatibleDC.argtypes = (w.HDC,)
gdi32.CreateDIBSection.restype = w.HBITMAP
gdi32.CreateDIBSection.argtypes = (w.HDC, ctypes.c_void_p, w.UINT, ctypes.POINTER(ctypes.c_void_p), w.HANDLE, w.DWORD)
gdi32.SelectObject.restype = w.HGDIOBJ
gdi32.SelectObject.argtypes = (w.HDC, w.HGDIOBJ)
gdi32.DeleteObject.argtypes = (w.HGDIOBJ,)
gdi32.DeleteDC.argtypes = (w.HDC,)
user32.GetAncestor.restype = w.HWND
user32.GetAncestor.argtypes = (w.HWND, w.UINT)
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = (w.HWND, ctypes.c_int)
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = (w.HWND, ctypes.c_int, ctypes.c_ssize_t)
user32.PeekMessageW.argtypes = (ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
user32.DispatchMessageW.argtypes = (ctypes.POINTER(w.MSG),)
user32.SetWindowPos.argtypes = (w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT)


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", w.DWORD), ("biWidth", w.LONG), ("biHeight", w.LONG), ("biPlanes", w.WORD),
                ("biBitCount", w.WORD), ("biCompression", w.DWORD), ("biSizeImage", w.DWORD),
                ("biXPelsPerMeter", w.LONG), ("biYPelsPerMeter", w.LONG), ("biClrUsed", w.DWORD),
                ("biClrImportant", w.DWORD)]


user32.UpdateLayeredWindow.argtypes = (w.HWND, w.HDC, ctypes.POINTER(w.POINT), ctypes.POINTER(w.SIZE), w.HDC,
                                       ctypes.POINTER(w.POINT), w.DWORD, ctypes.POINTER(BLENDFUNCTION), w.DWORD)

WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80000, 0x20, 0x80, 0x08000000
HWND_TOPMOST = w.HWND(-1)


def premultiplied_bgra(img: Image.Image) -> bytes:
    r, g, b, a = img.convert("RGBA").split()
    return Image.merge("RGBA", (ImageChops.multiply(b, a), ImageChops.multiply(g, a),
                                ImageChops.multiply(r, a), a)).tobytes()


def exclude_from_capture(hwnd: int) -> None:
    if not os.environ.get("FREEFALL_HELPER_DEBUG_CAPTURE"):
        user32.SetWindowDisplayAffinity(hwnd, 0x11)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", w.UINT), ("style", w.UINT), ("lpfnWndProc", ctypes.c_void_p), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", w.HINSTANCE), ("hIcon", w.HICON),
                ("hCursor", w.HANDLE), ("hbrBackground", w.HBRUSH), ("lpszMenuName", w.LPCWSTR),
                ("lpszClassName", w.LPCWSTR), ("hIconSm", w.HICON)]


kernel32 = ctypes.WinDLL("kernel32")
kernel32.GetModuleHandleW.restype = w.HMODULE
user32.RegisterClassExW.argtypes = (ctypes.POINTER(WNDCLASSEXW),)
user32.CreateWindowExW.restype = w.HWND
user32.CreateWindowExW.argtypes = (w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
user32.LoadCursorW.restype = w.HANDLE
user32.LoadCursorW.argtypes = (w.HINSTANCE, ctypes.c_void_p)
_CLASS = "FreefallHelperSprite"
_registered = False


def _register() -> None:
    """A plain popup class whose window procedure is DefWindowProcW (no Python callback).
    Tk's own windows refuse UpdateLayeredWindow (error 87), so sprites use this class."""
    global _registered
    if _registered:
        return
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.lpfnWndProc = ctypes.cast(user32.DefWindowProcW, ctypes.c_void_p).value
    wc.hInstance = kernel32.GetModuleHandleW(None)
    wc.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(32649))  # IDC_HAND
    wc.lpszClassName = _CLASS
    user32.RegisterClassExW(ctypes.byref(wc))
    _registered = True


class Sprite:
    """A topmost window that shows an RGBA image with real alpha. Click-through by default.
    Created on the Tk thread, whose event loop dispatches its messages."""

    def __init__(self, root: tk.Misc, clickthrough: bool = True):
        _register()
        ex = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | 0x8 | (WS_EX_TRANSPARENT if clickthrough else 0)
        self.hwnd = user32.CreateWindowExW(ex, _CLASS, "Freefall Helper", 0x80000000, -4000, -4000, 1, 1,
                                           None, None, kernel32.GetModuleHandleW(None), None)
        if not self.hwnd:
            raise OSError(f"CreateWindowExW failed ({ctypes.get_last_error()})")
        exclude_from_capture(self.hwnd)
        self._img = None
        self._dc = self._bmp = self._old = None
        self.size = (0, 0)
        self.pos = (-4000, -4000)
        self.visible = False
        self.hide()

    def _select(self, img: Image.Image) -> None:
        if img is self._img:
            return
        self._free()
        wdt, hgt = img.size
        bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), wdt, -hgt, 1, 32, 0, 0, 0, 0, 0, 0)
        screen = user32.GetDC(None)
        self._dc = gdi32.CreateCompatibleDC(screen)
        user32.ReleaseDC(None, screen)
        bits = ctypes.c_void_p()
        self._bmp = gdi32.CreateDIBSection(self._dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        data = premultiplied_bgra(img)
        ctypes.memmove(bits, data, len(data))
        self._old = gdi32.SelectObject(self._dc, self._bmp)
        self._img, self.size = img, (wdt, hgt)

    def _free(self) -> None:
        if self._dc:
            gdi32.SelectObject(self._dc, self._old)
            gdi32.DeleteObject(self._bmp)
            gdi32.DeleteDC(self._dc)
        self._dc = self._bmp = self._old = self._img = None

    def show(self, img: Image.Image, x: int, y: int) -> None:
        self._select(img)
        pt, src = w.POINT(int(x), int(y)), w.POINT(0, 0)
        sz = w.SIZE(*self.size)
        blend = BLENDFUNCTION(0, 0, 255, 1)
        user32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(pt), ctypes.byref(sz), self._dc,
                                   ctypes.byref(src), 0, ctypes.byref(blend), 2)
        self.pos = (int(x), int(y))
        if not self.visible:
            user32.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE
            user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)
            self.visible = True

    def hide(self) -> None:
        user32.ShowWindow(self.hwnd, 0)
        self.visible = False

    def contains(self, x: int, y: int) -> bool:
        return self.visible and self.pos[0] <= x < self.pos[0] + self.size[0] and \
            self.pos[1] <= y < self.pos[1] + self.size[1]
