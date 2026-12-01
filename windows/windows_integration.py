"""
Windows integration: autostart, workstation lock, single-instance guard, and
diagnostics.

The product runs after the Windows user logs in and gates access to that
session. It is not a Credential Provider and does not replace LogonUI; see
``docs/SECURITY.md`` for the security boundary.
"""

from __future__ import annotations

import ctypes
import hashlib
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Tuple

logger = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"
APP_NAME = "VoxLock"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
#: Smart App Control policy value. 0 = off, 1 = enforced, 2 = evaluation.
SAC_POLICY_KEY = r"SYSTEM\CurrentControlSet\Control\CI\Policy"
SAC_POLICY_VALUE = "VerifiedAndReputablePolicyState"
PROJECT_ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent.parent
)


def is_admin() -> bool:
    if not IS_WINDOWS:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def smart_app_control_state() -> str:
    """Return the Smart App Control state for this PC.

    Values follow the Windows policy value:
    ``off``, ``on`` (enforced), ``evaluation``, ``unknown``, or
    ``unsupported`` on non-Windows platforms. Unsigned executables can be
    blocked when the state is ``on`` or ``evaluation``.
    """
    if not IS_WINDOWS:
        return "unsupported"
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, SAC_POLICY_KEY, 0, winreg.KEY_READ
        ) as key:
            value, _ = winreg.QueryValueEx(key, SAC_POLICY_VALUE)
    except FileNotFoundError:
        # Value is absent on systems that have never enabled Smart App Control.
        return "off"
    except Exception as exc:
        logger.debug("Could not read Smart App Control state: %s", exc)
        return "unknown"

    return {0: "off", 1: "on", 2: "evaluation"}.get(int(value), "unknown")


def lock_workstation() -> Tuple[bool, str]:
    """Lock the Windows session using the documented Win32 API."""
    if not IS_WINDOWS:
        return False, "Workstation lock is only available on Windows"
    try:
        if ctypes.windll.user32.LockWorkStation():
            logger.warning("Workstation locked")
            return True, "Workstation locked"
        return False, "LockWorkStation returned false"
    except Exception as exc:
        logger.error("Failed to lock workstation: %s", exc)
        return False, f"Failed to lock workstation: {exc}"


def _launch_command(mode: str = "guard", user: str | None = None) -> str:
    """Command line used by the Run key, correct for script and frozen builds."""
    suffix = f" --mode {mode}"
    if user:
        suffix += f' --user "{user}"'

    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"{suffix}'

    pythonw = Path(sys.executable).with_name("pythonw.exe")
    executable = str(pythonw) if pythonw.exists() else sys.executable
    main_py = PROJECT_ROOT / "main.py"
    return f'"{executable}" "{main_py}"{suffix}'


class WindowsIntegration:
    """Registry autostart, lock, and single-instance helpers."""

    def __init__(self, app_name: str = APP_NAME) -> None:
        self.app_name = app_name
        self._mutex_handle = None

    # ------------------------------------------------------------------
    # Autostart
    # ------------------------------------------------------------------
    def install_autostart(self, mode: str = "guard", user: str | None = None) -> Tuple[bool, str]:
        if not IS_WINDOWS:
            return False, "Autostart is only supported on Windows"
        try:
            import winreg

            command = _launch_command(mode, user)
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.SetValueEx(key, self.app_name, 0, winreg.REG_SZ, command)
            logger.info("Autostart installed: %s", command)
            return True, f"Autostart installed for the current user:\n  {command}"
        except Exception as exc:
            logger.error("Failed to install autostart: %s", exc)
            return False, f"Failed to install autostart: {exc}"

    def remove_autostart(self) -> Tuple[bool, str]:
        if not IS_WINDOWS:
            return False, "Autostart is only supported on Windows"
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, self.app_name)
            return True, "Autostart removed for the current user"
        except FileNotFoundError:
            return True, "Autostart was not installed"
        except Exception as exc:
            return False, f"Failed to remove autostart: {exc}"

    def is_autostart_installed(self) -> bool:
        if not IS_WINDOWS:
            return False
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
                winreg.QueryValueEx(key, self.app_name)
            return True
        except Exception:
            return False

    def autostart_command(self) -> str | None:
        if not IS_WINDOWS:
            return None
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
                value, _ = winreg.QueryValueEx(key, self.app_name)
            return str(value)
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Single instance
    # ------------------------------------------------------------------
    def acquire_single_instance(self) -> bool:
        """Prevent two lock windows from fighting over hooks and audio."""
        if not IS_WINDOWS:
            return True
        try:
            name = f"Global\\{self.app_name}-single-instance"
            self._mutex_handle = ctypes.windll.kernel32.CreateMutexW(None, False, name)
            already_exists = ctypes.windll.kernel32.GetLastError() == 183
            return not already_exists
        except Exception:
            return True

    def release_single_instance(self) -> None:
        if self._mutex_handle:
            try:
                ctypes.windll.kernel32.CloseHandle(self._mutex_handle)
            except Exception:
                pass
            self._mutex_handle = None

    # ------------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------------
    @staticmethod
    def file_sha256(path: str | Path) -> str:
        digest = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def get_system_info() -> dict:
        import platform

        return {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "python": sys.version.split()[0],
            "frozen": bool(getattr(sys, "frozen", False)),
            "admin": is_admin(),
            "root": str(PROJECT_ROOT),
        }

    @staticmethod
    def open_windows_security_settings() -> Tuple[bool, str]:
        """Open the Windows sign-in options page (diagnostics helper)."""
        if not IS_WINDOWS:
            return False, "Windows only"
        try:
            subprocess.Popen(
                ["cmd", "/c", "start", "ms-settings:signinoptions"],
                shell=False,
            )
            return True, "Opened Windows sign-in options"
        except Exception as exc:
            return False, str(exc)
