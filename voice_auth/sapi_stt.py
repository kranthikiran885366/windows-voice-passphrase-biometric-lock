"""
Windows SAPI (Speech API) Speech-to-Text engine.

Uses Microsoft's native Speech API via PowerShell / System.Speech.
Because System.Speech is a Microsoft-signed .NET assembly, it is trusted
by Smart App Control and does not suffer from the Code Integrity blocks
that affect third-party native DLLs such as PocketSphinx's _pocketsphinx.

All audio is processed locally by Windows. No audio is sent to external
AI services. This engine is used as the offline STT fallback when
PocketSphinx is unavailable or blocked.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from typing import Optional

from voice_auth.stt_result import STTResult

# PowerShell script that uses System.Speech (Microsoft-signed) for
# offline dictation. Writes recognized text to stdout, exits 0 on success.
SAPI_PS1 = r"""
Add-Type -AssemblyName System.Speech
try {
    $engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine
    $engine.SetInputToDefaultAudioDevice()
    $grammar = New-Object System.Speech.Recognition.DictationGrammar
    $engine.LoadGrammar($grammar)
    $result = $engine.Recognize([TimeSpan]::FromSeconds($timeout))
    if ($result -ne $null) {
        Write-Output $result.Text
        exit 0
    } else {
        exit 2
    }
} catch {
    Write-Error $_.Exception.Message
    exit 1
}
"""


class SAPISTTEngine:
    """Offline speech-to-text using Windows SAPI (Microsoft-signed).

    Falls back gracefully when a microphone is not available or when
    Windows Speech Recognition is not configured.
    """

    def __init__(self, timeout_seconds: float = 10.0) -> None:
        self.timeout_seconds = timeout_seconds
        self._ps1_path: Optional[str] = None
        self._write_ps1_script()

    def _write_ps1_script(self) -> None:
        """Write the PowerShell SAPI script to a temp file."""
        fd, path = tempfile.mkstemp(suffix=".ps1", prefix="voxlock_sapi_")
        with open(fd, "w", encoding="utf-8") as f:
            f.write(SAPI_PS1.replace("$timeout", str(int(self.timeout_seconds))))
        self._ps1_path = path

    @property
    def is_available(self) -> bool:
        """SAPI is available on Windows with System.Speech installed."""
        return sys.platform == "win32"

    def transcribe_from_microphone(
        self,
        device_index: Optional[int] = None,
        timeout: Optional[float] = None,
        phrase_time_limit: Optional[float] = None,
    ) -> STTResult:
        """Capture and transcribe speech using Windows SAPI.

        device_index and phrase_time_limit are accepted for API
        compatibility with STTEngine but SAPI uses the default audio
        device and its own timeout.
        """
        if not self.is_available:
            return STTResult(
                "", 0.0, "sapi", False, "SAPI is only available on Windows"
            )

        timeout = timeout or self.timeout_seconds

        try:
            result = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    self._ps1_path,
                ],
                capture_output=True,
                text=True,
                timeout=timeout + 5,
            )
        except subprocess.TimeoutExpired:
            return STTResult(
                "", 0.0, "sapi", False, "Speech recognition timed out"
            )
        except FileNotFoundError:
            return STTResult(
                "", 0.0, "sapi", False, "PowerShell not found"
            )
        except Exception as exc:  # noqa: BLE001
            return STTResult(
                "", 0.0, "sapi", False, f"SAPI invocation failed: {exc}"
            )

        if result.returncode == 0 and result.stdout.strip():
            return STTResult(
                result.stdout.strip(),
                0.75,
                "sapi",
                True,
            )

        if result.returncode == 2:
            return STTResult(
                "", 0.0, "sapi", False, "No speech detected"
            )

        stderr = result.stderr.strip() if result.stderr else "Unknown error"
        return STTResult(
            "", 0.0, "sapi", False, f"SAPI error: {stderr}"
        )

    def cleanup(self) -> None:
        """Remove the temporary PowerShell script."""
        if self._ps1_path:
            try:
                import os
                os.remove(self._ps1_path)
            except OSError:
                pass
            self._ps1_path = None

    def __del__(self) -> None:
        self.cleanup()
