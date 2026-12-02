# VoxLock

**Publisher:** VoxLock Labs · **Version:** 1.0.0 · **Platform:** Windows 10/11

A local, post-logon voice session lock for Windows. It records a short phrase
from the microphone, compares the speaker against an encrypted profile enrolled
on that PC, and unlocks the desktop only when the voice matches. An optional
PIN is available as a fallback.

Everything runs offline. Audio is processed in memory and is never written to
disk; only derived speaker embeddings are stored, encrypted with a
DPAPI-protected key on Windows.

> **Scope:** this is an application-level session lock. It runs **after** you
> sign in to Windows and gates access to the desktop session. It is **not** a
> Windows Credential Provider, it does not replace the Windows sign-in screen,
> and it cannot protect a powered-off or pre-logon machine. `Ctrl+Alt+Del`
> always remains available as the recovery path.

---

## Project status

| Measure | Value |
| --- | --- |
| Local v1 product (single Windows PC) | **~90% complete** |
| Public commercial release | **~70% complete** |
| Test suite | 64 passed, 1 skipped (POSIX-only) |
| Version | 1.0.0 |

The core path (voice capture → ECAPA verification → encrypted profile →
lock screen) works end to end. What is still missing before a public
commercial release: a code-signing certificate, a real-human FAR/FRR
benchmark, "VoxLock" trademark/domain clearance, and a git-history secret
purge. The full breakdown and evidence are in
[docs/STATUS.md](docs/STATUS.md).

## What is real in this build

| Component | Implementation |
| --- | --- |
| Microphone capture | `sounddevice` / PortAudio, 16 kHz mono with resampling fallback |
| Speaker model | Pretrained **SpeechBrain ECAPA-TDNN** (`speechbrain/spkrec-ecapa-voxceleb`), 192-D embeddings |
| Scoring | Cosine similarity against every enrolled sample plus the centroid |
| Threshold | Calibrated per user from enrollment consistency |
| Liveness | DSP checks (pitch variation, spectral dynamics, echo, clipping, entropy) |
| PIN fallback | PBKDF2-HMAC-SHA256, 480,000 iterations, per-user salt, constant-time compare |
| Lockout | Persistent failed-attempt state, atomic JSON, configurable duration |
| Storage | Fernet (AES-128-CBC + HMAC) via `cryptography`; master key wrapped with Windows DPAPI |
| Audit log | Append-only encrypted JSON lines (scores and decisions, never audio) |
| Kiosk | Low-level keyboard hook blocking Win/Alt+Tab/Alt+F4/Ctrl+Esc/Ctrl+Shift+Esc, taskbar hide |
| Windows lock | `user32!LockWorkStation` after repeated failures |
| Autostart | Per-user `HKCU\...\Run` entry, no admin required |
| App identity | Multi-resolution icon (16-256 px) embedded in the exe, installer, shortcuts, and Qt windows; publisher/version metadata in the exe and installer |

The old untrained Keras/TensorFlow model, face/iris models, cloud sync,
notifications, and "quantum" claims are not part of the product path. Those
modules remain in the repository for reference and are documented as
experimental; see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Requirements

- Windows 10 or Windows 11
- Python 3.10, 3.11, or 3.12 (tested on 3.11.9)
- A microphone the current user can access
- ~1.2 GB disk for PyTorch, SpeechBrain, PySide6, and the ~85 MB model
- No administrator rights for normal use

## Install

### Option A: installer (recommended for users)

Download `VoxLock-<version>-setup.exe` from a release, run it, and
launch **VoxLock** from the Start Menu. The installer is per-user, needs
no administrator rights, and installs to
`%LOCALAPPDATA%\Programs\VoxLock`.

The first launch opens a setup wizard: choose a profile name and microphone,
record five samples, optionally set a PIN, and enable sign-in autostart.

### Option B: from source

```powershell
git clone https://github.com/kranthikiran885366/windows-voice-passphrase-biometric-lock.git "voxlock"
cd "voxlock"

python -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install -r requirements.txt

python main.py setup
python main.py onboard
```

`setup` creates the runtime folders, initializes the encryption key, and
downloads the pretrained speaker model once. `onboard` opens the GUI wizard. If
you prefer the command line, use `enroll` below.

### Enroll a voice

```powershell
python main.py enroll --user alex
```

You will be asked to read five short sentences. Use the same microphone and a
quiet room for every sample. The pipeline rejects clips that are too short,
silent, clipping, fail liveness, or are inconsistent with each other. A
per-user threshold is calibrated from the weakest same-speaker pair.

### Add a PIN fallback

```powershell
python main.py setup-pin --user alex
```

PINs are 6-12 digits and are never stored in plaintext.

### Try the lock screen

```powershell
python main.py auth --user alex
```

Speak the sentence shown on screen. On success the window closes and the
process exits with code `0`. On failure you can retry or use the PIN. After the
configured number of failures the session is locked with
`LockWorkStation`, and the Windows password becomes the recovery path.

### Start automatically at sign-in

```powershell
python main.py install-autostart --user alex
```

This writes a per-user Run key that launches `pythonw.exe main.py --mode guard
--user alex`. `guard` shows the lock screen and locks Windows if authentication
fails. Remove it with:

```powershell
python main.py uninstall-autostart
```

## Use several profiles or PCs

VoxLock is per Windows account and per PC. Each account gets its own
encrypted profile, audit log, and autostart entry.

```powershell
python main.py users                      # list profiles on this PC
python main.py enroll --user second-user  # add another profile
python main.py auth --user second-user    # unlock as that profile
```

To move a profile to another PC, use the encrypted backup rather than copying
`security/credentials/`:

```powershell
python main.py backup --output D:\backups\voxlock.svlbak
# on the new PC
python main.py restore --input D:\backups\voxlock.svlbak
```

The installer is per-user, needs no administrator rights, and targets 64-bit
Windows 10/11. Run `VoxLock.exe doctor` on a new machine before enrolling.

### Smart App Control and SmartScreen

Builds are unsigned unless a signing certificate is configured. Smart App
Control (`on` or `evaluation`) blocks unsigned executables with "An Application
Control policy has blocked this file"; SmartScreen shows a warning. Use a
signed release for distribution. Do not disable Smart App Control to work
around a missing signature. `doctor` reports the detected state.

## Commands

| Command | Purpose |
| --- | --- |
| `python main.py setup` | Prepare folders, key, and model |
| `python main.py onboard` | Open the first-run GUI setup wizard |
| `python main.py launch` | Wizard when no profile exists, otherwise the lock screen |
| `python main.py users` | List voice profiles enrolled on this PC |
| `python main.py about` | Print publisher, version, platform, and product scope |
| `python main.py enroll --user NAME` | Enroll a voice profile |
| `python main.py auth --user NAME` | Show the lock screen |
| `python main.py guard --user NAME` | Autostart mode; locks Windows on failure |
| `python main.py lock` | Lock the Windows workstation |
| `python main.py setup-pin --user NAME` | Set the PIN fallback |
| `python main.py verify-pin --user NAME` | Verify a PIN from the CLI |
| `python main.py verify-file --user NAME --file clip.wav` | Verify a WAV file |
| `python main.py evaluate --user NAME --genuine DIR --impostor DIR` | Measure FAR/FRR/EER on labelled clips |
| `python main.py status` | Model, users, PIN, and autostart status |
| `python main.py doctor` | Environment and dependency diagnostics (`--load-model` also loads ECAPA, `--skip-hardware` skips the microphone check on headless machines) |
| `python main.py devices` | List microphone input devices |
| `python main.py download-models [--force]` | Fetch the speaker model |
| `python main.py models` | Show model status and size |
| `python main.py config --show` | Print effective configuration |
| `python main.py config --set security.max_failed_attempts=3 --save` | Change a setting |
| `python main.py install-autostart --user NAME` | Enable sign-in autostart |
| `python main.py uninstall-autostart` | Disable autostart |
| `python main.py audit --user NAME --limit 20` | Print recent audit entries |
| `python main.py backup` | Create a passphrase-encrypted backup |
| `python main.py backup-info --input FILE` | Show backup metadata |
| `python main.py restore --input FILE` | Restore profiles from a backup |
| `python main.py rotate-key` | Rotate the master key and re-encrypt data |
| `python main.py support-bundle` | Create a diagnostics zip with no secrets |
| `python main.py reset-user --user NAME` | Remove profile, PIN, and lockout state |
| `python main.py version` | Print version |

The previous `--mode ...` interface is still accepted for scripts
(`auth`, `enroll`, `guard`, `setup`, `test`, `config`, `setup-pin`,
`verify-pin`, `lock`, `status`, `download-models`).

## Measured behaviour

These numbers come from a repeatable local test using two Windows SAPI voices
(`Microsoft David` and `Microsoft Zira`) and the real ECAPA model. They are a
sanity check, not a benchmark or an accuracy guarantee.

| Check | Result |
| --- | --- |
| David enrollment (5 clips) | consistency 0.915, calibrated threshold 0.795 |
| David held-out clip | similarity 0.940 → accepted |
| Zira held-out clip | similarity 0.592 → rejected |
| Liveness on speech | 0.80-0.89 |
| Liveness on silence | 0.30 |
| Liveness on white noise | 0.63 (above threshold; this is a heuristic, not anti-spoofing) |

Run the same checks yourself with `python -m pytest tests -q`.

These synthetic numbers are not a product accuracy claim. To measure your own
profile with real recordings, collect two folders of WAV files (the enrolled
speaker and other speakers) and run:

```powershell
python main.py evaluate --user alex --genuine data\eval\alex --impostor data\eval\others
```

The report shows FAR and FRR at the profile threshold, plus the equal-error
rate (EER). Use `--json report.json` for the full per-clip breakdown. Publish
those numbers before making any accuracy claim.

## Configuration

Settings live in `config/system_config.json` and are loaded into dataclasses in
`config/system_config.py`. Unknown keys are ignored so newer config files do
not break older builds.

Important values:

- `security.max_failed_attempts` (default 5)
- `security.lockout_duration_minutes` (default 15)
- `security.lock_on_max_attempts` (default true)
- `security.liveness_threshold` (default 0.45)
- `security.min_audio_seconds` (default 1.5)
- `audio.input_device` (default null = system default)
- `enrollment.min_samples` (default 4)
- `enrollment.threshold_margin` (default 0.12)
- `ui.kiosk` / `ui.hide_taskbar` (default true)

## Where data lives

All paths are relative to the project folder (or the executable folder for a
packaged build):

```
security/credentials/.master_key      DPAPI-wrapped encryption key
security/credentials/.pin_hashes      PBKDF2 PIN hashes
security/credentials/<user>.enc       encrypted voice profile
security/pin_state.json               PIN lockout state
security/lockout.json                 failed-attempt state
security/logs/audit.log               encrypted audit entries
logs/app.log                          application log (no audio)
ai_models/pretrained/                 downloaded speaker model (git-ignored)
```

Deleting `.master_key` makes existing profiles unreadable. Use
`python main.py reset-user --user NAME` and re-enroll instead of deleting keys.

Back up and restore:

```powershell
python main.py backup --output D:\backups\voice-lock.svlbak
python main.py restore --input D:\backups\voice-lock.svlbak
```

The backup is sealed with a passphrase you choose. It contains the unwrapped
master key, so treat the file and passphrase as secrets. `rotate-key` re-encrypts
profiles and the audit log and keeps a copy of the old files under
`data/backups/`.

## Security boundary

Read [docs/SECURITY.md](docs/SECURITY.md) before relying on this for anything
important. In short:

- The lock screen is a normal user-mode process. A user who can run code as
  that Windows user can terminate it.
- The kiosk hook blocks common shortcuts, not every shortcut and not
  `Ctrl+Alt+Del`. It is a deterrent, not a security boundary.
- Voice is a convenience factor here. It is not a substitute for a Windows
  password, full-disk encryption, or a hardware security key.
- The liveness check raises the cost of a replay but is not a certified
  anti-spoofing system.
- The audit log is tamper-evident only in the sense that Fernet authentication
  rejects modified entries; an attacker with write access can delete the file.

For stronger isolation, use a standard user account, BitLocker, Windows Hello,
and Windows account lockout policy alongside this app.

## Development

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest tests -q
```

The test suite covers encryption round-trips and tamper rejection, PIN hashing
and persistent lockout, profile storage, configuration compatibility, embedding
math, liveness separation, and a real ECAPA enrollment/verification test with
synthesized speech. Tests run in temporary directories and never touch your
real profiles.

Build a Windows distribution:

```powershell
.\build_windows_exe.bat
```

The PyInstaller spec bundles the model and config, and writes a one-folder
build to `dist/VoxLock`.

The executable is windowed. Run commands from a terminal so the app can attach
to it (`.\VoxLock.exe doctor`); otherwise output goes to `logs/app.log`
next to the executable.

See [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) for project layout,
[docs/STATUS.md](docs/STATUS.md) for current completeness and known gaps,
[docs/RELEASING.md](docs/RELEASING.md) for the release process,
[docs/PRIVACY.md](docs/PRIVACY.md) for data handling,
[docs/SUPPORT.md](docs/SUPPORT.md) for support, and
[docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) for common issues.

## License

MIT for VoxLock's own code. See [LICENSE](LICENSE) for third-party notices.
The GUI uses **PySide6/Qt under LGPL-3.0** (dynamically linked, with license
texts in `licenses/`), so proprietary distribution is permitted without a
commercial Qt license.

VoxLock is published by **VoxLock Labs**.
