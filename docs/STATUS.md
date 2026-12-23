# VoxLock product status

**Product:** VoxLock
**Publisher:** VoxLock Labs
**Version:** 1.0.0
**Status date:** 2026-12-01
**Platform:** Windows 10 / 11, Python 3.10–3.12 (tested on 3.11.9)

## What VoxLock is

VoxLock is a local, post-logon voice session lock for Windows. After a user
signs in to Windows, VoxLock can gate access to the desktop session with a
short spoken phrase and an optional PIN fallback. Audio is processed in memory;
only encrypted speaker embeddings are stored. Everything runs offline.

It is **not** a Windows Credential Provider, does not replace the Windows
sign-in screen, and cannot protect a powered-off or pre-logon machine.
`Ctrl+Alt+Del` always remains available as the recovery path.

## Completion estimate

| Area | Complete | Evidence |
| --- | --- | --- |
| Voice capture and preprocessing | 90% | Real `sounddevice`/PortAudio capture verified on hardware; VAD/silence stop, resampling, quality gates. |
| Speaker verification | 90% | Real SpeechBrain ECAPA-TDNN (`spkrec-ecapa-voxceleb`), cosine scoring, per-user calibrated threshold. TTS validation: genuine 0.940, impostor 0.592, threshold 0.795. |
| Enrollment and onboarding | 90% | CLI and GUI wizard enroll five live samples, reject poor audio, optionally set a PIN and autostart; end-to-end test covers fresh state → enroll → verify genuine → reject impostor. |
| PIN fallback and lockout | 90% | PBKDF2-HMAC-SHA256, per-user salt, constant-time compare, persistent lockout. |
| Storage and encryption | 90% | Fernet profiles, DPAPI-wrapped master key, atomic writes, tamper rejection, encrypted audit log. |
| Backup, restore, key rotation | 90% | Passphrase-encrypted portable backup, staged rotation with rollback, tested. |
| Windows integration | 85% | Per-user autostart, `LockWorkStation`, single-instance guard, kiosk keyboard hook, taskbar hiding, Smart App Control detection. |
| Multi-user and multi-PC | 80% | Per-account profiles, `users` command, per-user autostart, encrypted backup/restore for migration; no central management or fleet console. |
| UI, branding, accessibility | 90% | PySide6/Qt 6 lock screen and wizard, multi-resolution icon in exe/installer/windows, publisher and version shown in the UI, accessible names/descriptions, focus-visible styles; offscreen smoke tests. |
| Packaging | 90% | PyInstaller one-folder build with publisher/version metadata, per-user Inno Setup installer, packaged `doctor` validation in CI. |
| Automated tests | 85% | 65 passed, 1 skipped (POSIX-only), including offscreen PySide6 window construction smoke tests and an end-to-end first-time setup test. No hardware-in-the-loop or human-speaker tests in CI. |
| Documentation, privacy, support | 90% | README, architecture, security, privacy, deployment, support, troubleshooting, release guide. |
| **Overall as a local v1 product** | **~90%** | Usable end to end on one Windows PC. |
| **Overall as a public commercial release** | **~70%** | See blockers below. |

## Verified evidence

- Real microphone capture: 19 input devices enumerated, 1.6 s recording with
  non-zero RMS/peak.
- Real enrollment and verification with synthesized speech: enrolled speaker
  accepted at 0.940; different speaker rejected at 0.592.
- Evaluation command: genuine mean 0.934, impostor mean 0.598, FAR 0%, FRR 0%,
  EER 0% on the TTS fixture (not a human benchmark).
- Packaged builds are smoke-tested with
  `VoxLock.exe doctor --load-model --skip-hardware` during release; the check
  loads the bundled ECAPA model before artifacts are published.
- The built `VoxLock.exe` carries `CompanyName=VoxLock Labs`,
  `ProductName=VoxLock`, `FileVersion=1.0.0.0`, and
  `OriginalFilename=VoxLock.exe`; the Inno Setup installer compiles with the
  matching publisher and `VersionInfo*` fields.
- The application icon is a multi-resolution ICO (16-256 px) and is embedded in
  the executable and installer, applied to Qt windows, and covered by tests.
- Full test suite: 65 passed, 1 skipped (POSIX-only), including offscreen PySide6
  window construction smoke tests and an end-to-end first-time setup test.
- 2026-12-02 local release build: PyInstaller one-folder build with PySide6
  6.12.1 / Qt 6 succeeded. `dist\VoxLock` contains Qt6Core/Gui/Widgets, the
  `qwindows` platform plugin, the 84.9 MB ECAPA model, and both license texts.
  `scripts/verify_release.ps1` passes; `VoxLock-1.0.0-setup.exe` compiles at
  269.9 MB with `VoxLock Labs` metadata.
- This development PC's Smart App Control policy blocks the unsigned
  `VoxLock.exe` and the unsigned installer (CodeIntegrity events 3077/3033),
  so dynamic smoke tests run in CI or on a machine without that policy.
- The GitHub Actions jobs for the 2026-12-02 branch could not start because the
  repository account has a billing issue. The workflow YAML validates locally,
  but the hosted run is pending billing resolution.

## Known gaps before a public commercial release

1. **Code signing.** Builds are unsigned. SmartScreen warns and Smart App
   Control may block them. On the development PC, Smart App Control (`on`)
   blocked the locally built `VoxLock.exe` with "An Application Control policy
   has blocked this file", so packaged validation runs in CI or on a machine
   without that policy. Requires an OV/EV certificate or Azure Trusted
   Signing. `doctor` reports the detected Smart App Control state.
2. **Human accuracy benchmark.** Accuracy has only been measured with
   synthesized speech and one microphone. Run `evaluate` with real speakers
   before publishing FAR/FRR claims.
3. **Trademark and domain clearance.** An automated GitHub check on
   2026-12-01 found an active Apache-2.0 voice-isolation project named VoxLock
   (`arbazsiddiqui/voxlock`), a "VoxLock Shield" browser extension, and several
   smaller VoxLock repositories. They overlap with voice/security software, so
   "VoxLock" is **not cleared**. Keep it only after a professional trademark
   search, or rename before public launch.
4. **Git history.** The old repository history contains a previously committed
   key file. Run `scripts/purge_secret_history.ps1` and force-push before
   publishing the repository.
5. **Screen-lock boundary.** The kiosk blocks common shortcuts but is a
   deterrent, not a security boundary. A determined local user can bypass it.

## Support

See [SUPPORT.md](SUPPORT.md) and [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
Diagnostics can be collected with `VoxLock.exe support-bundle`.
