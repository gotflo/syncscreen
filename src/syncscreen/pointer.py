"""Mouse pointer drawn into the captured screen images.

Neither Desktop Duplication (dxcam) nor GDI (mss) puts the pointer in the
image: Windows shows it apart, on top of the screen. It is read here with
GetCursorInfo and drawn with DrawIconEx into the part of the image under it,
so every shape looks as on the screen: colored pointers, black and white ones
and those that invert what is under them, like the text cursor.

Every position is in physical pixels of the desktop, the space of the monitor
rectangles given by mss and dxcam, whatever the scaling of each screen.
"""
from __future__ import annotations

import contextlib
import ctypes
import functools
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np

from syncscreen import winutil

log = logging.getLogger(__name__)

BASE_DPI = 96

# Where the pointer image goes in the image of one monitor:
# (pointer handle, left, top, width, height), maybe partly outside the image.
Spot = tuple[int, int, int, int, int]


@dataclass(frozen=True)
class Pointer:
    """The pointer as Windows shows it now."""

    handle: int
    x: int  # hot spot on the desktop, physical pixels
    y: int
    hot_x: int  # hot spot inside the pointer image
    hot_y: int
    width: int  # size of the pointer image
    height: int
    scale: float = 1.0  # size on the screen under the pointer / size of the image


def screen_scale(monitor_dpi: int, system_dpi: int) -> float:
    """Size of the pointer on a screen / size of its image. Windows makes
    pointers at the scale of the system and resizes them for the scale of the
    screen where they are shown."""
    return monitor_dpi / system_dpi if monitor_dpi > 0 and system_dpi > 0 else 1.0


def place(pointer: Pointer, monitor: dict[str, Any]) -> Spot | None:
    """Where the pointer goes in the image of ``monitor`` (a dict with x, y,
    width and height on the desktop). None when the hot spot is on another
    monitor: Windows shows the pointer only on the monitor that holds it."""
    rx, ry = pointer.x - int(monitor["x"]), pointer.y - int(monitor["y"])
    if not (0 <= rx < int(monitor["width"]) and 0 <= ry < int(monitor["height"])):
        return None
    s = pointer.scale
    return (pointer.handle, rx - round(pointer.hot_x * s), ry - round(pointer.hot_y * s),
            max(1, round(pointer.width * s)), max(1, round(pointer.height * s)))


def visible_part(spot: Spot, width: int, height: int) -> tuple[slice, slice, slice, slice] | None:
    """The part of the pointer inside an image of this size: (rows, columns)
    in the image, then the same (rows, columns) in the pointer box."""
    _, left, top, w, h = spot
    x0, y0 = max(left, 0), max(top, 0)
    x1, y1 = min(left + w, width), min(top + h, height)
    if x1 <= x0 or y1 <= y0:
        return None
    return slice(y0, y1), slice(x0, x1), slice(y0 - top, y1 - top), slice(x0 - left, x1 - left)


class PointerSource(Protocol):
    def locate(self, monitor: dict[str, Any]) -> Spot | None: ...

    def draw(self, image: np.ndarray, spot: Spot) -> bool: ...


class Overlay:
    """Adds the pointer to the images of one monitor.

    A new screen image given to ``apply`` belongs to the overlay from then on:
    the pointer is drawn straight into it, and the screen pixels it covers are
    kept. An image handed out is never changed afterwards, since the recorder
    may still be sending it to ffmpeg. So when only the pointer moves on a
    still screen, the next image is a copy, with the covered pixels put back.
    At 4K, a copy costs as much as reading the screen: it is made only then."""

    def __init__(self, monitor: dict[str, Any], source: PointerSource | None):
        self.monitor = monitor
        self.source = source
        self._base: np.ndarray | None = None  # last screen image, maybe with the pointer in it
        self._under: tuple[slice, slice, np.ndarray] | None = None  # screen pixels under that pointer
        self._shown: np.ndarray | None = None  # last image handed out
        self._spot: Spot | None = None  # pointer in that image

    def _locate(self, enabled: bool) -> Spot | None:
        if not enabled or self.source is None:
            return None
        try:
            return self.source.locate(self.monitor)
        except OSError as exc:
            log.debug("pointer not read: %s", exc)
            return None

    def _draw(self, image: np.ndarray, spot: Spot) -> tuple[slice, slice, np.ndarray] | None:
        """Draw into ``image``; the screen pixels covered, or None if nothing was drawn."""
        part = visible_part(spot, image.shape[1], image.shape[0])
        if part is None or self.source is None:
            return None
        rows, cols = part[0], part[1]
        under = image[rows, cols].copy()
        if not self.source.draw(image, spot):
            return None
        return rows, cols, under

    def apply(self, image: np.ndarray, enabled: bool = True) -> np.ndarray:
        """The image to record: ``image`` with the pointer when it is enabled,
        visible and on this monitor. Give the same array again when the screen
        did not change, and a new array, never changed afterwards, when it did."""
        spot = self._locate(enabled)
        if image is not self._base:  # the screen changed
            self._base, self._under, self._shown, self._spot = image, None, image, None
            if spot is None:
                return image
            if image.flags.writeable:
                self._under = self._draw(image, spot)
                if self._under is not None:
                    self._spot = spot
                return image
        elif spot == self._spot:
            return self._shown  # type: ignore[return-value] - same screen, same pointer
        # Still screen and the pointer moved, appeared or left: a new image.
        if spot is None and self._under is None:
            self._shown, self._spot = self._base, None
            return self._base
        shown = self._base.copy()
        if self._under is not None:
            rows, cols, pixels = self._under
            shown[rows, cols] = pixels
        if spot is not None and self._draw(shown, spot) is None:
            spot = None
        self._shown, self._spot = shown, spot
        return shown


# --- Windows ----------------------------------------------------------------------------

_CURSOR_SHOWING = 0x1
_DI_NORMAL = 0x3
_MONITOR_DEFAULTTONEAREST = 2
_MDT_EFFECTIVE_DPI = 0
_DIB_RGB_COLORS = 0
_PER_MONITOR_AWARE_V2 = -4


@functools.cache
def _api() -> Any:
    """Win32 functions with their signatures, on private library objects so
    other modules using ctypes.windll keep theirs."""
    from ctypes import wintypes as wt

    class CURSORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD), ("hCursor", wt.HANDLE), ("pt", wt.POINT)]

    class ICONINFO(ctypes.Structure):
        _fields_ = [("fIcon", wt.BOOL), ("xHotspot", wt.DWORD), ("yHotspot", wt.DWORD),
                    ("hbmMask", wt.HBITMAP), ("hbmColor", wt.HBITMAP)]

    class BITMAP(ctypes.Structure):
        _fields_ = [("bmType", wt.LONG), ("bmWidth", wt.LONG), ("bmHeight", wt.LONG),
                    ("bmWidthBytes", wt.LONG), ("bmPlanes", wt.WORD), ("bmBitsPixel", wt.WORD),
                    ("bmBits", wt.LPVOID)]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                    ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                    ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                    ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]

    user32 = ctypes.WinDLL("user32")  # type: ignore[attr-defined]
    gdi32 = ctypes.WinDLL("gdi32")  # type: ignore[attr-defined]
    user32.GetCursorInfo.argtypes = [ctypes.POINTER(CURSORINFO)]
    user32.GetCursorInfo.restype = wt.BOOL
    user32.GetIconInfo.argtypes = [wt.HANDLE, ctypes.POINTER(ICONINFO)]
    user32.GetIconInfo.restype = wt.BOOL
    user32.DrawIconEx.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, wt.HANDLE, ctypes.c_int, ctypes.c_int,
                                  wt.UINT, wt.HBRUSH, wt.UINT]
    user32.DrawIconEx.restype = wt.BOOL
    user32.MonitorFromPoint.argtypes = [wt.POINT, wt.DWORD]
    user32.MonitorFromPoint.restype = wt.HMONITOR
    user32.LoadCursorW.argtypes = [wt.HINSTANCE, ctypes.c_void_p]
    user32.LoadCursorW.restype = wt.HANDLE
    gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
    gdi32.CreateCompatibleDC.restype = wt.HDC
    gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.POINTER(BITMAPINFOHEADER), wt.UINT,
                                       ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
    gdi32.CreateDIBSection.restype = wt.HBITMAP
    gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
    gdi32.SelectObject.restype = wt.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wt.HDC]
    gdi32.GetObjectW.argtypes = [wt.HGDIOBJ, ctypes.c_int, ctypes.c_void_p]
    gdi32.GdiFlush.argtypes = []
    # Windows 10 1607 and later; positions are then physical pixels on every screen.
    set_context = getattr(user32, "SetThreadDpiAwarenessContext", None)
    if set_context is not None:
        set_context.argtypes = [ctypes.c_void_p]
        set_context.restype = ctypes.c_void_p
    system_dpi = getattr(user32, "GetDpiForSystem", None)
    if system_dpi is not None:
        system_dpi.restype = wt.UINT
    monitor_dpi = None
    with contextlib.suppress(OSError):
        monitor_dpi = ctypes.WinDLL("shcore").GetDpiForMonitor  # type: ignore[attr-defined]
        monitor_dpi.argtypes = [wt.HMONITOR, ctypes.c_int, ctypes.POINTER(wt.UINT), ctypes.POINTER(wt.UINT)]
        monitor_dpi.restype = ctypes.c_long

    class Api:
        pass

    api = Api()
    api.__dict__.update(CURSORINFO=CURSORINFO, ICONINFO=ICONINFO, BITMAP=BITMAP,
                        BITMAPINFOHEADER=BITMAPINFOHEADER, user32=user32, gdi32=gdi32, wt=wt,
                        set_context=set_context, system_dpi=system_dpi, monitor_dpi=monitor_dpi)
    return api


@contextlib.contextmanager
def _physical_pixels(api: Any) -> Iterator[None]:
    """Per-monitor DPI awareness for the calling thread, for the time of the block."""
    previous = api.set_context(_PER_MONITOR_AWARE_V2) if api.set_context is not None else None
    try:
        yield
    finally:
        if previous:
            api.set_context(previous)


class WindowsPointer:
    """Reads the pointer with GetCursorInfo and draws it with DrawIconEx.

    One per grabber, used by one thread at a time (the grabber lock)."""

    def __init__(self) -> None:
        self._api = _api()
        self._shape_handle: int | None = None
        self._shape: tuple[int, int, int, int] | None = None  # hot_x, hot_y, width, height
        self._dc: int | None = None
        self._bitmap: int | None = None
        self._previous: int | None = None
        self._box: np.ndarray | None = None

    def read(self) -> Pointer | None:
        """The pointer, or None when it is hidden."""
        api = self._api
        info = api.CURSORINFO()
        info.cbSize = ctypes.sizeof(info)
        with _physical_pixels(api):
            if not api.user32.GetCursorInfo(ctypes.byref(info)):
                return None
            # Hidden, or suppressed while a finger or a pen is used.
            if info.flags != _CURSOR_SHOWING or not info.hCursor:
                return None
            monitor_dpi = self._monitor_dpi(info.pt)
            system_dpi = int(api.system_dpi()) if api.system_dpi is not None else BASE_DPI
        shape = self._shape_of(int(info.hCursor))
        if shape is None:
            return None
        return Pointer(int(info.hCursor), int(info.pt.x), int(info.pt.y), *shape,
                       scale=screen_scale(monitor_dpi, system_dpi))

    def _monitor_dpi(self, point: Any) -> int:
        api = self._api
        if api.monitor_dpi is None:
            return 0
        monitor = api.user32.MonitorFromPoint(point, _MONITOR_DEFAULTTONEAREST)
        dpi_x, dpi_y = api.wt.UINT(), api.wt.UINT()
        if not monitor or api.monitor_dpi(monitor, _MDT_EFFECTIVE_DPI, ctypes.byref(dpi_x), ctypes.byref(dpi_y)):
            return 0
        return int(dpi_x.value)

    def _shape_of(self, handle: int) -> tuple[int, int, int, int] | None:
        """Hot spot and size of a pointer, read again only when the pointer changes."""
        if handle == self._shape_handle:
            return self._shape
        api = self._api
        icon = api.ICONINFO()
        if not api.user32.GetIconInfo(handle, ctypes.byref(icon)):
            return None
        try:
            bitmap = api.BITMAP()
            if not api.gdi32.GetObjectW(icon.hbmColor or icon.hbmMask, ctypes.sizeof(bitmap), ctypes.byref(bitmap)):
                return None
            width, height = int(bitmap.bmWidth), int(bitmap.bmHeight)
            if not icon.hbmColor:
                height //= 2  # black and white pointer: AND mask above XOR mask
        finally:
            for handle_bitmap in (icon.hbmMask, icon.hbmColor):
                if handle_bitmap:
                    api.gdi32.DeleteObject(handle_bitmap)
        self._shape_handle, self._shape = handle, (int(icon.xHotspot), int(icon.yHotspot), width, height)
        return self._shape

    def locate(self, monitor: dict[str, Any]) -> Spot | None:
        pointer = self.read()
        return place(pointer, monitor) if pointer is not None else None

    def _canvas(self, width: int, height: int) -> np.ndarray:
        """A 32-bit drawing surface of at least this size, as a BGRA array."""
        box = self._box
        if box is None or box.shape[0] < height or box.shape[1] < width:
            api = self._api
            self._free_bitmap()
            if self._dc is None:
                self._dc = api.gdi32.CreateCompatibleDC(None)
                if not self._dc:
                    raise OSError("CreateCompatibleDC failed")
            h = max(height, box.shape[0] if box is not None else 0, 64)
            w = max(width, box.shape[1] if box is not None else 0, 64)
            header = api.BITMAPINFOHEADER(biSize=ctypes.sizeof(api.BITMAPINFOHEADER), biWidth=w, biHeight=-h,
                                          biPlanes=1, biBitCount=32)
            bits = ctypes.c_void_p()
            bitmap = api.gdi32.CreateDIBSection(self._dc, ctypes.byref(header), _DIB_RGB_COLORS,
                                                ctypes.byref(bits), None, 0)
            if not bitmap or not bits.value:
                raise OSError("CreateDIBSection failed")
            self._bitmap = bitmap
            self._previous = api.gdi32.SelectObject(self._dc, bitmap)
            memory = (ctypes.c_uint8 * (w * h * 4)).from_address(bits.value)
            self._box = box = np.frombuffer(memory, dtype=np.uint8).reshape(h, w, 4)
        return box[:height, :width]

    def draw(self, image: np.ndarray, spot: Spot) -> bool:
        """Draw the pointer into ``image`` (BGRA, changed in place)."""
        part = visible_part(spot, image.shape[1], image.shape[0])
        if part is None:
            return False
        rows, cols, box_rows, box_cols = part
        handle, _, _, width, height = spot
        api = self._api
        canvas = self._canvas(width, height)
        # What is under the pointer first: black and white pointers mix with it.
        canvas[box_rows, box_cols] = image[rows, cols]
        if not api.user32.DrawIconEx(self._dc, 0, 0, handle, width, height, 0, None, _DI_NORMAL):
            return False
        api.gdi32.GdiFlush()
        image[rows, cols, :3] = canvas[box_rows, box_cols, :3]
        return True

    def _free_bitmap(self) -> None:
        if self._bitmap:
            api = self._api
            if self._dc and self._previous:
                api.gdi32.SelectObject(self._dc, self._previous)
            api.gdi32.DeleteObject(self._bitmap)
        self._bitmap = self._previous = None
        self._box = None

    def close(self) -> None:
        self._free_bitmap()
        if self._dc:
            self._api.gdi32.DeleteDC(self._dc)
        self._dc = None

    def __del__(self) -> None:
        with contextlib.suppress(Exception):
            self.close()


def system_pointer() -> PointerSource | None:
    """The pointer of this PC, or None where it cannot be drawn (other systems)."""
    if not winutil.IS_WINDOWS:
        return None
    try:
        return WindowsPointer()
    except (OSError, AttributeError) as exc:
        log.warning("The mouse pointer cannot be drawn in recordings: %s", exc)
        return None
