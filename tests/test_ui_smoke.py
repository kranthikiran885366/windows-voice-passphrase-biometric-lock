"""Offscreen smoke tests for the PySide6 windows.

Each window is created in a short-lived subprocess. Importing Qt in the pytest
process changes the Windows DLL search path and can break a later torch import,
so the GUI is never loaded in-process.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PREAMBLE = f"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, {str(ROOT)!r})
os.chdir(tempfile.mkdtemp(prefix="voxlock-ui-"))
for relative in ("security/credentials", "security/logs", "logs", "data"):
    Path(relative).mkdir(parents=True, exist_ok=True)

from PySide6.QtWidgets import QApplication

from config.system_config import SystemConfig

app = QApplication.instance() or QApplication([])
"""

WIZARD = (
    PREAMBLE
    + """
from ui.setup_wizard import SetupWizard

wizard = SetupWizard(config=SystemConfig.defaults())
wizard.show()
app.processEvents()
print("OK_WIZARD", wizard.windowTitle())
wizard.close()
"""
)

LOCKSCREEN = (
    PREAMBLE
    + """
from ui.lockscreen import MainLockscreen

window = MainLockscreen(
    username="smoke_user",
    config=SystemConfig.defaults(),
    kiosk=False,
    device=None,
)
window.show()
app.processEvents()
print("OK_LOCKSCREEN", window.windowTitle())
window.close()
"""
)


def _run(script: str) -> subprocess.CompletedProcess:
    import os

    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=180,
        env=env,
    )


def test_setup_wizard_constructs_offscreen():
    result = _run(WIZARD)
    assert result.returncode == 0, result.stderr[-2000:]
    assert "OK_WIZARD" in result.stdout


def test_lockscreen_constructs_offscreen():
    result = _run(LOCKSCREEN)
    assert result.returncode == 0, result.stderr[-2000:]
    assert "OK_LOCKSCREEN" in result.stdout
