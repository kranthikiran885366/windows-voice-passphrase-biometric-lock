"""CLI smoke tests that do not open the GUI or touch profiles."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "main.py"), *args],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_help_lists_commands():
    result = run("--help")
    assert result.returncode == 0
    for command in (
        "setup",
        "enroll",
        "auth",
        "guard",
        "doctor",
        "status",
        "verify-file",
        "onboard",
        "launch",
        "evaluate",
        "backup",
        "restore",
        "rotate-key",
        "support-bundle",
    ):
        assert command in result.stdout


def test_version():
    result = run("version")
    assert result.returncode == 0
    assert "VoxLock" in result.stdout


def test_models_reports_installed_model():
    result = run("models")
    assert "speechbrain-ecapa-voxceleb" in result.stdout
    assert "Status" in result.stdout


def test_config_show_is_valid_json():
    import json

    result = run("config", "--show")
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert "security" in payload and "audio" in payload


def test_legacy_mode_mapping():
    sys.path.insert(0, str(PROJECT_ROOT))
    from main import _apply_legacy_mode

    assert _apply_legacy_mode(["--mode", "test"]) == ["doctor"]
    assert _apply_legacy_mode(["--mode", "enroll", "--username", "alex"]) == [
        "enroll",
        "--user",
        "alex",
    ]
    assert _apply_legacy_mode(["--mode", "auth", "--enable-face"]) == ["auth"]
