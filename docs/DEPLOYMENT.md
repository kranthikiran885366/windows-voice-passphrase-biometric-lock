# Deployment

This guide covers a single-user Windows 10/11 installation. No administrator
rights are required for normal use.

## 1. Prerequisites

- Windows 10 22H2 or Windows 11
- Python 3.10-3.12, 64-bit
- A working microphone visible in **Settings → System → Sound → Input**
- ~1.2 GB free disk for PyTorch, SpeechBrain, PySide6, and the model
- The user's own Windows account (standard user is recommended)

## 2. Install

### Packaged installer

Run `VoxLock-<version>-setup.exe`. It installs per-user under
`%LOCALAPPDATA%\Programs\VoxLock`, needs no administrator rights, and
adds a Start Menu shortcut. The first launch opens the setup wizard.

### From source

```powershell
cd "F:\project of ai\windows lock project"

python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If PowerShell blocks activation, run once in the current shell:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

## 3. Initialize

```powershell
python main.py setup
```

This creates `logs/`, `data/`, `security/credentials/`, and
`security/logs/`, initializes the DPAPI-wrapped master key, and downloads the
ECAPA model (~85 MB) into `ai_models/pretrained/`.

Verify with:

```powershell
python main.py doctor
python main.py doctor --load-model
python main.py status
```

`doctor` prints an informational note about missing enrolled profiles until you
complete step 4. `--load-model` actually loads the ECAPA checkpoint; use it to
confirm that a packaged build has every model dependency. Add `--skip-hardware`
on a machine without a microphone (for example a CI runner).

## 4. Enroll

Open the wizard:

```powershell
python main.py onboard
```

Or use the command line:

```powershell
python main.py enroll --user alex
```

Use the same microphone for all five clips and keep the room quiet. The
pipeline rejects bad clips and tells you why. Enrollment fails if the clips are
not consistent enough; re-record rather than lowering
`enrollment.min_intra_similarity`.

Check the result:

```powershell
python main.py status
```

You should see the sample count, calibrated threshold, and engine name.

## 5. Add a PIN

```powershell
python main.py setup-pin --user alex
```

Use 6-12 digits. The PIN is a fallback, not a second voice factor; it is stored
as a PBKDF2 verifier.

## 6. Test the lock screen

```powershell
python main.py auth --user alex
```

- Speak the sentence.
- A genuine attempt should close the window.
- Try a different speaker or a recording; it should be rejected.
- Use the PIN button to test the fallback.
- Deliberately fail five times to verify lockout and `LockWorkStation`.

Do this before enabling autostart.

## 7. Enable autostart

```powershell
python main.py install-autostart --user alex
```

The Run key launches `pythonw.exe main.py --mode guard --user alex` after
sign-in. `guard` shows the lock screen and locks Windows if authentication
fails. Confirm the exact command with:

```powershell
python main.py status
Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
```

## 8. Package (optional)

For a machine without Python:

```powershell
.\build_windows_exe.bat
```

The one-folder build lands in `dist\VoxLock`. Build the installer with
Inno Setup 6:

```powershell
iscc installer\VoxLock.iss
```

The installer is written to `dist\installer`. Sign both binaries before public
distribution; see [RELEASING.md](RELEASING.md).

The executable is a windowed (GUI-subsystem) build, so double-clicking it opens
the lock screen without a console. To run a command, start it from cmd or
PowerShell; it attaches to that terminal:

```powershell
.\VoxLock.exe doctor
.\VoxLock.exe enroll --user alex
.\VoxLock.exe setup-pin --user alex
.\VoxLock.exe install-autostart --user alex
```

When it is launched without a terminal (for example by the Run key), command
output is written to `logs\app.log` next to the executable.

## 9. Upgrade

```powershell
# keep a copy of security/credentials and config/system_config.json
git pull
python -m pip install -r requirements.txt
python -m pytest tests -q
python main.py doctor
```

Profiles include `schema_version` and `engine`. Re-enroll if the engine or
embedding version changes; `status` shows both.

## 10. Uninstall

```powershell
python main.py uninstall-autostart
python main.py reset-user --user alex
```

Then delete the project folder, or remove the packaged app folder. Removing
`security/credentials/.master_key` makes any remaining profiles unreadable.

## 11. Backup and recovery

Create a passphrase-encrypted backup:

```powershell
python main.py backup --output D:\backups\voice-lock.svlbak
```

The archive contains the profiles, unwrapped master key, PIN verifier, audit
log, and configuration, sealed with a passphrase. It can be restored on another
PC with:

```powershell
python main.py restore --input D:\backups\voice-lock.svlbak
```

Treat the backup and passphrase as secrets. To rotate the master key after a
suspected exposure:

```powershell
python main.py rotate-key
```

Rotation keeps a copy of the old key and files under `data/backups/`.

If the user is locked out:

1. Press `Ctrl+Alt+Del` and sign in with the Windows password.
2. Run `python main.py reset-user --user alex`.
3. Re-enroll and set a new PIN.

## 12. Domain / managed machines

- The app uses `HKCU`, so no elevation is needed.
- Group Policy can disable Run keys; use a scheduled task instead if Run keys
  are blocked.
- Application control (WDAC, AppLocker, Smart App Control) may block PyTorch or
  `llvmlite` DLLs. See [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
- Do not deploy this as the only barrier on a shared or high-value machine.
  Pair it with Windows account policy, BitLocker, and Windows Hello.

## 13. Multiple users and multiple PCs

VoxLock is per Windows account and per PC by design. There is no central
account system and no cloud sync.

- Each Windows user has a separate `HKCU` autostart entry, a separate audit
  log, and separate encrypted profiles. Install and enroll once per account.
- `VoxLock.exe users` lists the voice profiles enrolled on the current
  machine and whether each has a PIN fallback.
- `VoxLock.exe enroll --user NAME` adds another profile to the same PC; the
  lock screen, `auth --user NAME`, and `install-autostart --user NAME` select
  one profile.
- The installer is per-user and needs no administrator rights, so any standard
  account on a shared PC can install it under
  `%LOCALAPPDATA%\Programs\VoxLock`.
- To move a profile to a new PC, use `backup` and `restore`, not a raw copy of
  `security/credentials/`. The master key is DPAPI-wrapped to the original
  Windows account.
- For a fleet, install the same signed `VoxLock-<version>-setup.exe` on each
  x64 Windows 10/11 machine and enroll locally. Voice enrollment depends on
  the microphone and room, so profiles should not be cloned across devices.
- The packaged build targets 64-bit Windows. Run `VoxLock.exe doctor` on a new
  machine to confirm the model, encryption key, microphone, and Smart App
  Control state before enrolling.
