"""
Legacy startup wrapper.

This script is kept for users who already scheduled it. It launches the normal
``auth`` mode and locks the workstation if authentication fails. New installs
should use ``python main.py install-autostart``, which launches ``guard`` mode
directly.
"""

import subprocess
import sys
from pathlib import Path


def main() -> bool:
    project_root = Path(__file__).resolve().parent.parent
    main_script = project_root / "main.py"

    print("VoxLock - legacy startup wrapper")
    try:
        result = subprocess.run(
            [sys.executable, str(main_script), "--mode", "auth"],
            check=False,
        )
        if result.returncode == 0:
            print("Authentication successful.")
            return True

        print("Authentication failed; locking the workstation.")
        subprocess.run(["rundll32.exe", "user32.dll,LockWorkStation"], check=False)
        return False
    except Exception as exc:
        print(f"Startup error: {exc}")
        return False


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
