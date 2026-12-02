"""Qt application icon and identity helpers.

Windows shows the icon embedded in ``VoxLock.exe`` for shortcuts and Explorer,
but Qt windows need the icon set explicitly for the taskbar, Alt+Tab, and the
title bar. These helpers load the same multi-resolution ``app_icon.ico`` that
PyInstaller embeds, so source runs and packaged builds look identical.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QWidget

from config.branding import APP_NAME, PUBLISHER, VERSION, icon_path


def apply_app_identity(app: QApplication) -> Optional[QIcon]:
    """Set application metadata and window icon. Returns the icon if loaded."""
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(VERSION)
    app.setOrganizationName(PUBLISHER)

    path = icon_path()
    if not path.is_file():
        return None

    icon = QIcon(str(path))
    if icon.isNull():
        return None
    app.setWindowIcon(icon)
    return icon


def apply_window_icon(window: QWidget) -> None:
    """Give a top-level window the product icon even without an application icon."""
    path = icon_path()
    if path.is_file():
        icon = QIcon(str(path))
        if not icon.isNull():
            window.setWindowIcon(icon)
