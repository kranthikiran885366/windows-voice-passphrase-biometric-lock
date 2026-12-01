# Troubleshooting

## `import librosa` fails or `llvmlite.dll` is blocked

Some Windows machines enable **Smart App Control** or another application
control policy. An older `llvmlite` DLL can be blocked even though the package
installs. Fix it by upgrading both packages together:

```powershell
python -m pip install --upgrade --force-reinstall "llvmlite>=0.50" "numba>=0.68"
python -c "import librosa; print(librosa.__version__)"
```

Do not disable Smart App Control to work around this. `python main.py doctor`
reports the import failure with the underlying error.

## SpeechBrain warns about symlinks on Windows

```
UserWarning: Using SYMLINK strategy on Windows ...
```

The app passes `LocalStrategy.COPY`, so the warning is harmless. It appears
when SpeechBrain fetches files before applying the strategy. If you load the
model yourself, pass `local_strategy=LocalStrategy.COPY`.

## Model download fails

```powershell
python main.py download-models --force
```

- Check that `ai_models/pretrained/spkrec-ecapa-voxceleb/hyperparams.yaml`
  exists after the download.
- Corporate proxies can block `huggingface.co`; download on another machine and
  copy the folder.
- The model is ~85 MB; a partial download is detected and re-fetched.

## `No microphone is available`

```powershell
python main.py devices
```

- Pick a device explicitly: `python main.py enroll --user alex --device 1`.
- Bluetooth headsets often expose an 8 kHz hands-free device. Prefer the
  laptop/desktop microphone or a USB microphone for enrollment.
- Check **Settings → Privacy & security → Microphone** and allow desktop apps.
- Close apps that hold the microphone exclusively (Teams, OBS, Discord).

## Enrollment keeps failing

The pipeline rejects:

- clips shorter than `security.min_audio_seconds` (default 1.5 s);
- silence or no voiced content;
- clipping (move back from the microphone);
- liveness below 0.35;
- inconsistent samples (weakest pair below `enrollment.min_intra_similarity`).

Record all five clips in one sitting, in the same room, at the same distance.
Do not whisper or change microphones between clips.

## Voice is rejected even though it is me

- Run `python main.py status` and check the threshold and sample count.
- Use `python main.py verify-file --user alex --file clip.wav` to see scores.
- Re-enroll if you changed microphone, room, or headset.
- If your voice is hoarse or you have a cold, the embedding shifts; re-enroll
  when well, or use the PIN.

Do not lower `security.default_similarity_threshold` to fix a bad enrollment.
It only applies to profiles without a calibrated threshold and weakens the
system.

## PIN does not work

- Confirm a PIN exists: `python main.py status` or
  `python main.py verify-pin --user alex`.
- PINs are 6-12 digits.
- Five wrong PINs trigger a persistent 15-minute lockout. Wait, or reset with
  `python main.py reset-user --user alex` from an unlocked session.

## Lock screen shows "Setup required"

No profile is enrolled for the selected user. Either enroll:

```powershell
python main.py enroll --user alex
```

or check `python main.py status` for the actual username. The guard mode
auto-selects the only enrolled profile when exactly one exists.

## `Ctrl+Alt+Del` / recovery

This is intentional. The kiosk hook never blocks the secure attention sequence.
Use it to reach the Windows sign-in screen and sign in with the Windows
password. If the lock screen is stuck, `Ctrl+Alt+Del` → Task Manager → end the
`python`/`pythonw`/`VoxLock` process, then fix the configuration.

## Taskbar is hidden after a crash

The kiosk hides `Shell_TrayWnd` and restores it on normal exit. After a hard
crash, restart Explorer:

```powershell
Stop-Process -Name explorer -Force
Start-Process explorer
```

Or sign out and back in. Disable taskbar hiding with
`python main.py config --set ui.hide_taskbar=false --save` if this is a problem.

## The packaged app prints nothing

The packaged executable is a windowed build. Run it from cmd or PowerShell so
it can attach to the terminal:

```powershell
.\VoxLock.exe doctor
.\VoxLock.exe status
```

If it was started by the Run key, there is no terminal; read
`logs\app.log` next to the executable instead.

## Autostart does not run

- Check the Run key:
  `Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"`
- Group Policy may disable Run keys; use Task Scheduler instead.
- If you moved the project folder, reinstall autostart so the path is updated.
- Check `logs/app.log` next to the project (or executable).

## Windows blocked the app (Smart App Control / SmartScreen)

If launch fails with **"An Application Control policy has blocked this file"**
or a SmartScreen warning, the executable is unsigned.

- Smart App Control (`on` or `evaluation`) blocks unsigned executables. Run
  `python main.py doctor` (or `VoxLock.exe doctor`) to see the detected state.
- Use a code-signed release for distribution. `scripts/sign_release.ps1` and
  the release workflow sign with an OV/EV certificate when one is configured.
- Running from source (`python main.py launch`) is not blocked by Smart App
  Control because it uses the signed Python interpreter.
- Do **not** turn Smart App Control off to work around a missing signature. It
  is a system-wide, one-way change; signed builds are the correct fix.
- For a build you made yourself, Windows Security → **App & browser control**
  may offer an allow option. Verify the file hash first.

## Profiles stopped working after copying to another PC

The master key is wrapped with DPAPI for the original Windows user. Copying
`security/credentials/` to another account or machine makes profiles
unreadable. This is intentional.

To move a profile to another PC, use the encrypted backup instead:

```powershell
# on the old PC
python main.py backup --output D:\backups\voxlock.svlbak
# on the new PC, after installing VoxLock
python main.py restore --input D:\backups\voxlock.svlbak
```

The backup contains the unwrapped master key and is sealed with the passphrase
you choose, so treat the file and passphrase as secrets.

## "Decryption failed" in the audit log

The audit log is authenticated. A modified line is rejected and skipped. If the
whole file is unreadable, the master key may have been replaced. Restore the
key from backup or start a fresh audit log.

## High similarity from a different speaker

Speaker verification is statistical. Similar voices, siblings, or a good
recording can score above the threshold. Mitigations:

- Enroll more samples (increase `enrollment.samples`).
- Keep the calibrated threshold; do not lower it.
- Add the PIN as a required second factor for high-value sessions (not built in;
  the PIN is currently a fallback).
- Use Windows Hello or a hardware key for high-value accounts.

## Logs and diagnostics

```powershell
python main.py doctor
python main.py status
python main.py audit --all --limit 50
Get-Content logs\app.log -Tail 100
```

`doctor` does not print secrets. `audit` prints decrypted metadata (username,
scores, decision, timestamp) but never audio or embeddings.
