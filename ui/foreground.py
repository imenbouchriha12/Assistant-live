"""Detect whether a Google Meet window is in the foreground (Windows only)."""

from __future__ import annotations

import ctypes
import sys

_BROWSERS = {
    "chrome.exe",
    "msedge.exe",
    "brave.exe",
    "firefox.exe",
    "opera.exe",
    "vivaldi.exe",
    "chromium.exe",
}

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def is_meet_window(title: str, exe: str) -> bool:
    """True when the foreground window looks like Google Meet in a browser."""
    normalized = (exe or "").replace("\\", "/").rsplit("/", 1)[-1].casefold()
    if normalized not in _BROWSERS:
        return False
    return "meet" in (title or "").casefold()


def foreground_window() -> tuple[str, str]:
    """Return (title, executable path) of the foreground window."""
    if sys.platform != "win32":
        return "", ""
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return "", ""

    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    title = buffer.value

    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    path = ""
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if handle:
        try:
            size = ctypes.c_ulong(1024)
            exe_buffer = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(
                handle, 0, exe_buffer, ctypes.byref(size)
            ):
                path = exe_buffer.value
        finally:
            kernel32.CloseHandle(handle)
    return title, path
