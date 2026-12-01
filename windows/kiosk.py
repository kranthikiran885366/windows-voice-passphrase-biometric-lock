"""
Safe kiosk enforcement for the Windows lock window.

This is a user-mode kiosk, not a replacement for LogonUI. It blocks common
window-switching shortcuts with a low-level keyboard hook and hides the
taskbar while the lock window is active. Windows' secure attention sequence
(Ctrl+Alt+Del) is owned by the OS and is intentionally not intercepted; it
remains the documented recovery path.

All hooks are removed when ``stop()`` is called.
"""

from __future__ import annotations

import atexit
import ctypes
import logging
import sys
from ctypes import wintypes

logger = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    WH_KEYBOARD_LL = 13
    HC_ACTION = 0
    WM_KEYDOWN = 0x0100
    WM_SYSKEYDOWN = 0x0104
    VK_TAB = 0x09
    VK_ESCAPE = 0x1B
    VK_F4 = 0x73
    VK_LWIN = 0x5B
    VK_RWIN = 0x5C
    VK_CONTROL = 0x11
    VK_MENU = 0x12
    VK_SHIFT = 0x10
    VK_DELETE = 0x2E
    SW_HIDE = 0
    SW_SHOW = 5

    class KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [
            ("vkCode", wintypes.DWORD),
            ("scanCode", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_void_p),
        ]

    LowLevelKeyboardProc = ctypes.WINFUNCTYPE(
        ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM
    )

    user32.SetWindowsHookExW.argtypes = [
        ctypes.c_int,
        LowLevelKeyboardProc,
        wintypes.HINSTANCE,
        wintypes.DWORD,
    ]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    user32.CallNextHookEx.argtypes = [
        wintypes.HHOOK,
        ctypes.c_int,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE


class KioskController:
    """Install/remove the kiosk hooks. Safe to instantiate on any OS."""

    def __init__(self, hide_taskbar: bool = True) -> None:
        self.hide_taskbar = hide_taskbar
        self._hook = None
        self._callback = None
        self._taskbar_windows: list[int] = []
        self._started = False

    @property
    def is_supported(self) -> bool:
        return IS_WINDOWS

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def start(self) -> bool:
        if not IS_WINDOWS:
            logger.warning("Kiosk mode is only available on Windows")
            return False
        if self._started:
            return True

        try:
            self._callback = LowLevelKeyboardProc(self._keyboard_proc)
            module = kernel32.GetModuleHandleW(None)
            self._hook = user32.SetWindowsHookExW(
                WH_KEYBOARD_LL, self._callback, module, 0
            )
            if not self._hook:
                raise ctypes.WinError(ctypes.get_last_error())
            if self.hide_taskbar:
                self._hide_taskbar()
            self._started = True
            atexit.register(self.stop)
            logger.info("Kiosk hooks installed")
            return True
        except Exception as exc:
            logger.error("Could not enable kiosk mode: %s", exc)
            self.stop()
            return False

    def stop(self) -> None:
        if IS_WINDOWS:
            try:
                if self._hook:
                    user32.UnhookWindowsHookEx(self._hook)
            except Exception as exc:
                logger.error("Failed to remove keyboard hook: %s", exc)
            self._hook = None
            self._callback = None
            self._show_taskbar()
        self._started = False

    # ------------------------------------------------------------------
    # Hook implementation
    # ------------------------------------------------------------------
    def _keyboard_proc(self, n_code, w_param, l_param):
        try:
            if n_code == HC_ACTION and w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                event = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if self._should_block(int(event.vkCode)):
                    return 1
        except Exception:
            pass
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    @staticmethod
    def _down(vk: int) -> bool:
        return bool(user32.GetAsyncKeyState(vk) & 0x8000)

    def _should_block(self, vk: int) -> bool:
        alt = self._down(VK_MENU)
        ctrl = self._down(VK_CONTROL)
        shift = self._down(VK_SHIFT)

        # Windows/Start key and every Win+<key> combination.
        if vk in (VK_LWIN, VK_RWIN):
            return True

        # Alt+Tab, Alt+Esc, Alt+F4.
        if alt and vk in (VK_TAB, VK_ESCAPE, VK_F4):
            return True

        # Ctrl+Esc opens the Start menu.
        if ctrl and vk == VK_ESCAPE:
            return True

        # Ctrl+Shift+Esc opens Task Manager.
        if ctrl and shift and vk == VK_ESCAPE:
            return True

        # Alt+Space opens the window menu.
        if alt and vk == 0x20:
            return True

        return False

    # ------------------------------------------------------------------
    # Taskbar
    # ------------------------------------------------------------------
    def _find_taskbars(self) -> list[int]:
        handles = []
        for class_name in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            hwnd = user32.FindWindowW(class_name, None)
            if hwnd:
                handles.append(int(hwnd))
        return handles

    def _hide_taskbar(self) -> None:
        self._taskbar_windows = self._find_taskbars()
        for hwnd in self._taskbar_windows:
            user32.ShowWindow(hwnd, SW_HIDE)

    def _show_taskbar(self) -> None:
        if not self._taskbar_windows:
            self._taskbar_windows = self._find_taskbars()
        for hwnd in self._taskbar_windows:
            user32.ShowWindow(hwnd, SW_SHOW)
        self._taskbar_windows = []
