"""Bind the Windows engine to its actual browser window, including Edge handoffs."""
import ctypes as c
from ctypes import wintypes as w
import hashlib
import os
import time
from contextlib import contextmanager

from studio_preferences import settings_path
from studio_version import VERSION


kernel = c.WinDLL("kernel32", use_last_error=True)
user = c.WinDLL("user32", use_last_error=True)
kernel.CreateMutexW.argtypes = (c.c_void_p, w.BOOL, w.LPCWSTR)
kernel.CreateMutexW.restype = w.HANDLE
kernel.CloseHandle.argtypes = (w.HANDLE,)
user.GetPropW.argtypes = (w.HWND, w.LPCWSTR)
user.GetPropW.restype = w.HANDLE
user.SetPropW.argtypes = (w.HWND, w.LPCWSTR, w.HANDLE)
user.GetWindowTextW.argtypes = (w.HWND, w.LPWSTR, c.c_int)
user.IsIconic.argtypes = user.SetForegroundWindow.argtypes = (w.HWND,)
user.ShowWindowAsync.argtypes = (w.HWND, c.c_int)
callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
user.EnumWindows.argtypes = (callback, w.LPARAM)


def _find_window(predicate):
    found = None

    @callback
    def visit(hwnd, _):
        nonlocal found
        if predicate(hwnd):
            found = hwnd
            return False
        return True

    user.EnumWindows(visit, 0)
    return found


class DesktopWindow:
    def __init__(self, name):
        self.name = name
        self.hwnd = None
        self.last_contact = None

    def attach(self, port):
        # App.tsx holds this title until bootstrap returns. Never infer ownership
        # from the browser launcher's PID: the window may live in an older process.
        self.last_contact = time.monotonic()
        if self.hwnd:
            return
        title = f"Livery Studio [{port}]"
        buf = c.create_unicode_buffer(256)

        def matches(hwnd):
            return user.GetWindowTextW(hwnd, buf, len(buf)) and buf.value.startswith(title)

        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            hwnd = _find_window(matches)
            if hwnd and user.SetPropW(hwnd, self.name, os.getpid()):
                self.hwnd = hwnd
                return
            time.sleep(.05)

    def wait_closed(self):
        # If a browser hides its title, use the page's existing live poll as
        # a fallback. An attached HWND remains valid when minimized or asleep.
        initial_deadline = time.monotonic() + 20
        while not self.hwnd:
            deadline = self.last_contact + 180 if self.last_contact else initial_deadline
            if time.monotonic() >= deadline:
                return
            time.sleep(.2)
        while user.GetPropW(self.hwnd, self.name) == os.getpid():
            time.sleep(.2)


@contextmanager
def desktop_session(port, vehicle, project):
    identity = (str(settings_path().resolve()).casefold(), VERSION, port, vehicle, str(project or ""))
    name = "LiveryStudio." + hashlib.sha256(repr(identity).encode()).hexdigest()[:32]
    deadline = time.monotonic() + 30
    while True:
        c.set_last_error(0)
        handle = kernel.CreateMutexW(None, False, "Local\\" + name)
        if not handle:
            raise c.WinError(c.get_last_error())
        if c.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
            break
        kernel.CloseHandle(handle)
        # The first launcher may still be loading its initial model or closing.
        hwnd = _find_window(lambda h: user.GetPropW(h, name))
        if hwnd:
            if user.IsIconic(hwnd):
                user.ShowWindowAsync(hwnd, 9)  # SW_RESTORE
            user.SetForegroundWindow(hwnd)
            yield None
            return
        if time.monotonic() >= deadline:
            raise TimeoutError("工作台仍在启动，请稍后再试。")
        time.sleep(.1)
    try:
        yield DesktopWindow(name)
    finally:
        kernel.CloseHandle(handle)

