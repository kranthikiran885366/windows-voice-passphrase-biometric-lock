"""Single source of truth for product branding, version, and bundled assets.

Other modules import these constants instead of hard-coding the product name,
publisher, or version. ``windows/version_info.txt``, ``installer/VoxLock.iss``,
and ``pyproject.toml`` cannot import Python at build time, so
``tests/test_branding.py`` keeps them in sync with this module.
"""

from __future__ import annotations

import sys
from pathlib import Path

APP_NAME = "VoxLock"
PUBLISHER = "VoxLock Labs"
VERSION = "1.0.0"
COPYRIGHT = "Copyright (c) 2026 VoxLock Labs. All rights reserved."
REPOSITORY_URL = "https://github.com/kranthikiran885366/windows-voice-passphrase-biometric-lock"
SCOPE = (
    "Post-logon voice session lock for Windows. Not a Windows Credential "
    "Provider and not a replacement for the Windows sign-in screen."
)

#: Relative location of the multi-resolution application icon inside the
#: source tree and inside the PyInstaller one-folder build.
ICON_RELPATH = Path("windows") / "app_icon.ico"


def project_root() -> Path:
    """Directory that holds assets and writable state.

    Frozen builds keep assets next to ``VoxLock.exe``; source runs resolve to
    the repository root (the parent of ``config/``).
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def icon_path() -> Path:
    """Absolute path to the bundled application icon."""
    return project_root() / ICON_RELPATH
