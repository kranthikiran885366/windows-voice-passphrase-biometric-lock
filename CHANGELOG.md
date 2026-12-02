# Changelog

All notable changes to VoxLock are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- First-run GUI setup wizard (`onboard` / `launch`) with microphone picker, five
  live samples, PIN fallback, and optional sign-in autostart.
- `evaluate` command that reports FAR, FRR, and EER for labelled genuine and
  impostor WAV folders, with an optional JSON report.
- Passphrase-encrypted `backup`/`restore` bundles that include the unwrapped
  master key so a profile can be restored on another PC.
- `rotate-key` command that re-encrypts profiles and the audit log with a new
  master key, with a full rollback copy.
- `support-bundle` command that packages diagnostics and the app log without
  profiles, keys, PIN hashes, or raw audit entries.
- Per-user Inno Setup installer and `scripts/sign_release.ps1` signing helper.
- `scripts/verify_release.ps1`, which validates the packaged layout, publisher
  metadata, Qt runtime, license texts, bundled model, and installer without
  launching the unsigned binaries.
- Release workflow that builds, smoke-tests, installs, signs when secrets are
  present, and publishes checksums.
- Privacy notice, support guide, release guide, and a git-history purge script.
- Accessibility labels on the wizard and lock screen controls.
- `about` and `users` commands for publisher details and per-PC profile
  discovery.
- Smart App Control detection in `doctor`, with guidance for blocked unsigned
  builds.
- `config/branding.py` as the single source of truth for product name,
  publisher, version, copyright, repository URL, and icon path.
- Multi-resolution application icon applied to the executable, installer,
  shortcuts, and Qt windows through `ui/icons.py`.
- `tests/test_branding.py` to keep the PyInstaller version resource, Inno Setup
  metadata, `pyproject.toml`, and the icon in sync with `config.branding`.
- Offscreen smoke tests that construct the setup wizard and lock screen with
  PySide6.
- `licenses/LGPL-3.0.txt` and `licenses/GPL-3.0.txt`, bundled with the app and
  installer.

### Changed

- Renamed the product from Sivaji VoiceLock to **VoxLock**, published by
  **VoxLock Labs**. The executable is now `VoxLock.exe`; install paths,
  shortcuts, the autostart entry, and release artifacts use the new name.
- Executables and the installer now carry publisher/version metadata
  (`CompanyName`, `ProductName`, `FileDescription`, `LegalCopyright`), plus
  publisher/support/update URLs and the copyright in the installer.
- The lock screen and setup wizard show the publisher and version, and Qt
  windows use the product icon instead of the default Python icon.
- Installer requires Windows 10 or newer, records a setup log, and keeps the
  per-user install model.
- The GUI toolkit moved from GPL-3.0/commercial PyQt5 to **LGPL-3.0 PySide6**
  (Qt 6), removing the PyQt commercial-license blocker for proprietary
  distribution. Qt/PySide6 remain dynamically linked and their license texts
  ship in `licenses/`.
- Packaged builds started without arguments now open the setup wizard or lock
  screen instead of printing help.

## [1.0.0] - 2026-11-26

First honest, end-to-end release of the post-logon voice session lock.

### Added

- Real microphone capture through `sounddevice`/PortAudio, with device
  selection, silence-based stop, and resampling fallback.
- Pretrained **SpeechBrain ECAPA-TDNN** speaker model
  (`speechbrain/spkrec-ecapa-voxceleb`, 192-D embeddings), downloaded once and
  run offline.
- Enrollment pipeline with quality gates, liveness gates, consistency checks,
  and per-user threshold calibration.
- Verification pipeline with quality/liveness checks, cosine scoring against
  all enrolled samples and the centroid, and a per-user threshold.
- Encrypted profile store with atomic writes; raw audio is never persisted.
- Windows-safe encryption: DPAPI-wrapped master key, no POSIX mode checks on
  Windows, no implicit decryption TTL.
- PBKDF2-HMAC-SHA256 PIN fallback with persistent lockout.
- Persistent failed-attempt lockout with atomic state and expiry.
- Encrypted, thread-safe audit log with statistics.
- PyQt5 lock screen with real capture, warmup worker, PIN mode, lockout, and
  honest status messages.
- User-mode kiosk: low-level keyboard hook and taskbar hiding, removed on exit.
- Windows integration: `LockWorkStation`, per-user autostart, single-instance
  mutex, diagnostics.
- New CLI with `setup`, `enroll`, `auth`, `guard`, `lock`, `doctor`, `status`,
  `devices`, `models`, `download-models`, `setup-pin`, `verify-pin`,
  `verify-file`, `reset-user`, `config`, `install-autostart`,
  `uninstall-autostart`, `audit`, and `version`. Legacy `--mode` flags remain
  accepted.
- `doctor --load-model` loads the ECAPA checkpoint so packaged builds can be
  validated end to end.
- The windowed packaged build attaches to the terminal that launched it, so
  `VoxLock.exe doctor` and `enroll` work from cmd/PowerShell; otherwise
  output goes to `logs/app.log`.
- Pytest suite covering encryption, PINs, lockout, profiles, configuration,
  embedding math, liveness, and a real ECAPA end-to-end test with synthesized
  speech.
- PyInstaller spec and build script that bundle the model and configuration.
- Honest documentation: README, security model, architecture, deployment,
  development, and troubleshooting.

### Changed

- Replaced the untrained Keras/TensorFlow model with the pretrained ECAPA-TDNN
  model.
- Removed a previously committed master key from version control and
  regenerated it; the key file is DPAPI-wrapped and git-ignored.
- Replaced simulated/random audio with real capture and real speech fixtures in
  tests.
- Replaced the no-op kiosk with a real keyboard hook and taskbar control.
- Rewrote the lock screen without fake avatars, waveform animations, or TTS.
- Rewrote configuration as typed dataclasses with forward-compatible loading.
- Moved superseded overclaiming documentation to `docs/archive/legacy/`.

### Removed from the product path

- TensorFlow/Keras inference and training modules.
- Face and iris authentication wiring.
- Cloud sync, email/SMS notifications, developer fail-safe, passive
  authentication, and the 3D avatar.
- Next.js leftovers (archived under `docs/archive/legacy-nextjs/`).

### Known limitations

- Post-logon only; not a Credential Provider and not pre-logon protection.
- `Ctrl+Alt+Del` is never blocked; it is the recovery path.
- Liveness is heuristic DSP, not certified anti-spoofing.
- The kiosk is a deterrent, not a security boundary.
- Face and iris modules remain experimental and are not imported at runtime.
