# Releasing VoxLock

## 1. Prepare

- Bump the version in `main.py` (`--version`, `cmd_version`), `pyproject.toml`,
  `installer/VoxLock.iss`, and `CHANGELOG.md`.
- Run the full suite on Windows:

  ```powershell
  python -m pytest tests -q
  ```

- Confirm `doctor --load-model` passes in a source checkout.

## 2. Build the application

```powershell
python main.py download-models
python -m PyInstaller --noconfirm --clean --log-level WARN voxlock.spec
```

The result is `dist\VoxLock\`. Validate the packaged build, not just the
source tree:

```powershell
.\dist\VoxLock\VoxLock.exe doctor --load-model
Get-Content .\dist\VoxLock\logs\app.log -Tail 40
```

The packaged executable is windowed. It attaches to the launching terminal so
command output is visible; otherwise output goes to `logs\app.log`.

## 3. Build the installer

Install [Inno Setup 6](https://jrsoftware.org/isinfo.php), then:

```powershell
iscc installer\VoxLock.iss
```

The installer is written to `dist\installer\VoxLock-<version>-setup.exe`.
It is per-user (`%LOCALAPPDATA%\Programs\VoxLock`), requires no
administrator rights, and does not delete enrolled profiles on uninstall.

Verify the layout, publisher metadata, Qt runtime, license texts, bundled
model, and installer without launching the binaries (useful when Smart App
Control blocks unsigned executables):

```powershell
powershell -File scripts\verify_release.ps1
```

## 4. Sign the binaries

An unsigned binary triggers SmartScreen and may be blocked by Smart App Control.
Use an OV/EV code-signing certificate or Azure Trusted Signing.

```powershell
$env:CODESIGN_PASSWORD = "..."
powershell -File scripts\sign_release.ps1 `
  -Path dist\VoxLock\VoxLock.exe, dist\installer\VoxLock-1.0.0-setup.exe `
  -PfxPath C:\secure\codesign.pfx `
  -PfxPassword $env:CODESIGN_PASSWORD
```

The script signs with SHA-256 and a timestamp, then verifies with `signtool
verify /pa`. If no certificate is supplied it exits with code 2 and signs
nothing, rather than silently producing an unsigned release.

## 5. Checksums and release

```powershell
Get-FileHash dist\installer\*.exe -Algorithm SHA256
```

Publish the installer, the SHA-256 checksum, and release notes. Do not publish a
build that has not passed the packaged `doctor --load-model` check.

### Publisher metadata

The publisher is **VoxLock Labs**. `config/branding.py` is the source of truth
for the product name, publisher, version, copyright, repository URL, and icon
path. The values are duplicated in build files that cannot import Python, and
`tests/test_branding.py` fails when they drift. Keep these in sync:

- `windows/version_info.txt`: `CompanyName`, `ProductName`, `FileDescription`,
  `LegalCopyright`, `OriginalFilename` (used by `EXE(version=...)` in
  `voxlock.spec`).
- `installer/VoxLock.iss`: `AppPublisher`, `AppPublisherURL`, `AppSupportURL`,
  `AppUpdatesURL`, `AppCopyright`, and the `VersionInfo*` directives.
- `windows/app_icon.ico`: multi-resolution icon embedded in the executable,
  installer, shortcuts, and Qt windows.
- The Authenticode certificate subject, which is set by the signing identity,
  not by this repository. Use the same legal entity name on the certificate.

Bump the version in `config/branding.py`, `pyproject.toml`,
`windows/version_info.txt`, `installer/VoxLock.iss`, and `CHANGELOG.md`
together, then run `python -m pytest tests/test_branding.py -q`.

## 6. Automated release

`.github/workflows/release.yml` runs on tags matching `v*` and on manual
dispatch. It runs the tests, downloads the model, builds with PyInstaller,
smoke-tests the packaged executable, builds the installer, verifies the release
layout with `scripts/verify_release.ps1`, signs when these repository secrets
are set, writes `SHA256SUMS.txt`, uploads artifacts, and creates a draft GitHub
release.

| Secret | Meaning |
| --- | --- |
| `WINDOWS_CERT_PFX_BASE64` | Base64 of the code-signing `.pfx` |
| `WINDOWS_CERT_PASSWORD` | PFX password |

Without the secrets the workflow still builds and uploads an unsigned artifact.
That artifact is for testing, not for public distribution.

## 7. Known release blockers

- No signed binary means Smart App Control and SmartScreen may block the app.
- PySide6 and Qt are used under **LGPL-3.0**. Ship `licenses/LGPL-3.0.txt` and
  `licenses/GPL-3.0.txt`, keep the Qt libraries dynamically linked, and do not
  add GPL-only Qt modules without re-checking the license. See `LICENSE`.
- Accuracy has only been measured with synthesized speech and one microphone.
  Run `evaluate` on real speakers before making accuracy claims.
- The app is a post-logon session lock, not a Windows Credential Provider.
