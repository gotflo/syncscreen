"""Small Windows helpers. Every function is a no-op on other systems."""
from __future__ import annotations

import contextlib
import ctypes
import sys

IS_WINDOWS = sys.platform == "win32"

_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001
_ES_DISPLAY_REQUIRED = 0x00000002
_THREAD_PRIORITY_HIGHEST = 2
_ABOVE_NORMAL_PRIORITY_CLASS = 0x00008000
_ENABLE_QUICK_EDIT_MODE = 0x0040
_ENABLE_EXTENDED_FLAGS = 0x0080
_STD_INPUT_HANDLE = -10


def _kernel32():
    return ctypes.windll.kernel32  # type: ignore[attr-defined]


def keep_awake(active: bool) -> None:
    """Prevent sleep and display power-off. Applies to the calling thread."""
    if not IS_WINDOWS:
        return
    flags = _ES_CONTINUOUS | ((_ES_SYSTEM_REQUIRED | _ES_DISPLAY_REQUIRED) if active else 0)
    with contextlib.suppress(OSError):
        _kernel32().SetThreadExecutionState(flags)


def raise_thread_priority() -> None:
    if not IS_WINDOWS:
        return
    try:
        k = _kernel32()
        k.SetThreadPriority(k.GetCurrentThread(), _THREAD_PRIORITY_HIGHEST)
    except OSError:
        pass


def raise_process_priority() -> None:
    if not IS_WINDOWS:
        return
    try:
        k = _kernel32()
        k.SetPriorityClass(k.GetCurrentProcess(), _ABOVE_NORMAL_PRIORITY_CLASS)
    except OSError:
        pass


def disable_console_quick_edit() -> None:
    """A click in the console window enables Quick Edit, which can freeze the
    process as soon as it writes to the console. Turn it off."""
    if not IS_WINDOWS:
        return
    try:
        k = _kernel32()
        handle = k.GetStdHandle(_STD_INPUT_HANDLE)
        mode = ctypes.c_uint32()
        if k.GetConsoleMode(handle, ctypes.byref(mode)):
            k.SetConsoleMode(handle, (mode.value & ~_ENABLE_QUICK_EDIT_MODE) | _ENABLE_EXTENDED_FLAGS)
    except OSError:
        pass
