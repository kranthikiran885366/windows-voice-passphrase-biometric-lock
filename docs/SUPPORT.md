# Support

## Before you report a problem

1. Run the diagnostics and read the failing line:

   ```powershell
   python main.py doctor --load-model
   python main.py about
   python main.py users
   ```

   In a packaged build, run `VoxLock.exe doctor --load-model` from a
   terminal. If the windowed executable has no console, open
   `logs\app.log` next to the executable.

2. Check [TROUBLESHOOTING.md](TROUBLESHOOTING.md) for microphone, model,
   enrollment, lockout, autostart, and packaged-build issues.

3. Create a support bundle:

   ```powershell
   python main.py support-bundle
   ```

   The zip is written to `data/support/`. It contains diagnostics and the
   application log, but **not** voice profiles, the master key, PIN hashes, or
   raw audit entries. Review `diagnostics.txt` and `logs/app.log` before sharing;
   they can include local usernames and paths.

## What to include

- Windows version and whether this is a source or packaged build.
- Microphone model and whether it is USB, Bluetooth, or built-in.
- The exact command or screen action that failed.
- The relevant part of `diagnostics.txt` and `logs/app.log`.
- Whether the problem happens with `doctor`, enrollment, unlock, or autostart.

Do **not** send your voice profile, `.master_key`, PIN, or an unredacted backup.

## Recovery

- Voice rejected: use the PIN fallback, then re-enroll in a quieter room.
- Locked out: wait for the configured lockout period, or sign in with the
  Windows password and run `python main.py reset-user --user NAME`.
- Lock screen will not close: press `Ctrl+Alt+Del`, open Task Manager, and end
  `VoxLock.exe` or `pythonw.exe`. The kiosk is a deterrent, not a
  security boundary.
- Autostart loop: sign in, then run `python main.py uninstall-autostart`.

## Security reports

Do not open a public issue for a vulnerability. Send a private report to the
maintainer with reproduction steps and the affected version. See
[SECURITY.md](SECURITY.md).
