"""Branding, publisher metadata, and icon consistency.

These tests keep the values that are duplicated across build files (the
PyInstaller version resource, the Inno Setup script, and ``pyproject.toml``) in
sync with ``config.branding``. A mismatch here ships the wrong publisher name
or version inside a signed release binary.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from config.branding import (
    APP_NAME,
    COPYRIGHT,
    ICON_RELPATH,
    PUBLISHER,
    REPOSITORY_URL,
    VERSION,
    icon_path,
    project_root,
)

ROOT = Path(__file__).resolve().parent.parent


def test_pyinstaller_version_resource_matches_branding():
    text = (ROOT / "windows" / "version_info.txt").read_text(encoding="utf-8")
    assert f'StringStruct("CompanyName", "{PUBLISHER}")' in text
    assert f'StringStruct("ProductName", "{APP_NAME}")' in text
    assert f'StringStruct("OriginalFilename", "{APP_NAME}.exe")' in text
    assert f'StringStruct("FileVersion", "{VERSION}.0")' in text
    assert f'StringStruct("ProductVersion", "{VERSION}.0")' in text
    assert re.search(
        r'StringStruct\(\s*"LegalCopyright",\s*"'
        + re.escape(COPYRIGHT)
        + r'"',
        text,
    )


def test_installer_metadata_matches_branding():
    text = (ROOT / "installer" / "VoxLock.iss").read_text(encoding="utf-8")
    defines = dict(re.findall(r'^#define\s+(\w+)\s+"([^"]*)"', text, re.MULTILINE))
    assert defines["AppName"] == APP_NAME
    assert defines["AppVersion"] == VERSION
    assert defines["AppPublisher"] == PUBLISHER
    assert defines["AppExeName"] == f"{APP_NAME}.exe"
    assert defines["RepoURL"] == REPOSITORY_URL

    assert "AppPublisher={#AppPublisher}" in text
    assert "VersionInfoCompany={#AppPublisher}" in text
    assert "VersionInfoProductName={#AppName}" in text
    assert "PrivilegesRequired=lowest" in text
    assert "ArchitecturesInstallIn64BitMode=x64compatible" in text
    assert "MinVersion=10.0" in text


def test_pyproject_matches_branding():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(rf'^name = "{APP_NAME.lower()}"$', text, re.MULTILINE)
    assert re.search(rf'^version = "{re.escape(VERSION)}"$', text, re.MULTILINE)
    assert f'name = "{PUBLISHER}"' in text


def test_icon_is_bundled_and_multi_resolution():
    path = icon_path()
    assert path.is_file(), "application icon is missing"
    assert path == project_root() / ICON_RELPATH

    data = path.read_bytes()
    assert data[:4] == b"\x00\x00\x01\x00", "not a Windows ICO file"

    count = int.from_bytes(data[4:6], "little")
    assert count >= 4, "icon should contain several sizes"

    sizes = set()
    for index in range(count):
        entry = 6 + index * 16
        width = data[entry] or 256
        height = data[entry + 1] or 256
        sizes.add((width, height))

    assert (256, 256) in sizes
    assert (16, 16) in sizes


def test_qt_identity_and_window_icon():
    import importlib.util
    import subprocess
    import sys

    assert importlib.util.find_spec("PySide6") is not None, "PySide6 is required"

    # Run in a subprocess: importing PySide6 adds its Qt6\bin directory to the
    # Windows DLL search path, which can make a later torch import fail with
    # WinError 1114 (c10.dll initialization). Isolating the Qt check keeps the
    # rest of the suite (and the real ECAPA tests) in a clean process.
    script = r"""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QWidget
from config.branding import APP_NAME, PUBLISHER, VERSION
from ui.icons import apply_app_identity, apply_window_icon

app = QApplication.instance() or QApplication([])
icon = apply_app_identity(app)
assert icon is not None and not icon.isNull()
assert app.applicationName() == APP_NAME
assert app.applicationVersion() == VERSION
assert app.organizationName() == PUBLISHER

window = QWidget()
apply_window_icon(window)
assert not window.windowIcon().isNull()
window.close()
print("QT_IDENTITY_OK")
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 0, result.stderr[-1500:]
    assert "QT_IDENTITY_OK" in result.stdout

