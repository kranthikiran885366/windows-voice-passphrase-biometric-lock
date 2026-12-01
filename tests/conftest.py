"""Shared pytest fixtures.

Every test runs inside a temporary working directory so that the encrypted
master key, profiles, PIN hashes, lockout state, and audit log never touch the
developer's real data.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

SAPI_SCRIPT = r"""
param([string]$OutDir)
Add-Type -AssemblyName System.Speech
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$sentences = @(
  "The quick brown fox jumps over the lazy dog near the river bank.",
  "Please confirm my identity with the voice security system today.",
  "This is a completely different sentence used to test the speaker model.",
  "Authentication should work reliably in a quiet room with a good microphone.",
  "My voice is my password and I am the only person who should have access."
)
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
foreach ($voice in @("Microsoft David Desktop", "Microsoft Zira Desktop")) {
  $name = ($voice -split ' ')[1].ToLower()
  $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
  $synth.SelectVoice($voice)
  $synth.Rate = -1
  for ($i = 0; $i -lt $sentences.Count; $i++) {
    $path = Join-Path $OutDir ("{0}_{1}.wav" -f $name, ($i + 1))
    $synth.SetOutputToWaveFile($path, $format)
    $synth.Speak($sentences[$i])
    $synth.SetOutputToNull()
  }
  $synth.Dispose()
}
"""


@pytest.fixture()
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for relative in ("security/credentials", "security/logs", "logs", "data"):
        (tmp_path / relative).mkdir(parents=True, exist_ok=True)
    return tmp_path


@pytest.fixture(scope="session")
def model_dir() -> Path:
    return PROJECT_ROOT / "ai_models" / "pretrained" / "spkrec-ecapa-voxceleb"


@pytest.fixture(scope="session")
def speech_samples(tmp_path_factory) -> dict[str, list[Path]]:
    """Reproducible speech fixtures from two distinct Windows SAPI voices."""
    if sys.platform != "win32":
        pytest.skip("Windows SAPI is required to synthesise speech fixtures")

    output = tmp_path_factory.mktemp("speech")
    script_path = output / "synth.ps1"
    script_path.write_text(SAPI_SCRIPT, encoding="utf-8")
    result = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script_path),
            str(output),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        pytest.skip(f"Could not synthesise speech fixtures: {result.stderr[:300]}")

    fixtures: dict[str, list[Path]] = {}
    for name in ("david", "zira"):
        paths = sorted(output.glob(f"{name}_*.wav"))
        if len(paths) < 5:
            pytest.skip("Speech synthesis produced too few files")
        fixtures[name] = paths
    return fixtures
