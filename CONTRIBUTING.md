# Contributing

Thanks for taking the time to improve VoxLock. This project is a
local, post-logon voice session lock for Windows. Please keep changes honest:
no accuracy claims without measurements, no simulated audio in the product
path, and no experimental module presented as production-ready.

## Code of conduct

Participation is governed by [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

## Development setup

Requirements: Windows 10/11, Python 3.10-3.12, a microphone, and Git.

```powershell
git clone <your-fork-url>
cd "windows lock project"

python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt

python main.py setup
python main.py doctor
```

The pretrained speaker model is downloaded by `setup` into
`ai_models/pretrained/`. It is git-ignored; do not commit it.

Enroll a development profile:

```powershell
python main.py enroll --user dev_user
python main.py auth --user dev_user
```

## What to work on

High value:

- Correctness and security fixes in the product path.
- Better liveness or quality heuristics that are measured, not claimed.
- Windows integration robustness (autostart, lock, kiosk cleanup).
- Tests for failure modes and recovery.
- Documentation that matches the code.

Welcome but optional:

- Experimental face/iris work, clearly labelled and kept out of the product
  path.
- Packaging and installer improvements.
- Accessibility and localization of the lock screen.

Please avoid:

- Adding cloud dependencies to the authentication path.
- Replacing the pretrained model with an untrained one.
- Adding random or synthesized audio to production code.
- Adding marketing claims to README or UI strings.
- Blocking `Ctrl+Alt+Del` or implying the kiosk is a security boundary.

## Tests

```powershell
python -m pytest tests -q
python -m pytest tests -q -k "not real_enrollment"
```

The suite uses temporary directories and never touches real profiles. The
speaker test synthesizes speech with Windows SAPI; it skips when SAPI or the
model is unavailable. Add tests for every behavior change, especially around
encryption, lockout, and state persistence.

## Pull requests

1. Keep the change focused.
2. Run the test suite.
3. Update `README.md`, `docs/`, or `CHANGELOG.md` when behavior changes.
4. Describe the security impact and any new limitations.
5. Do not include secrets, real voice recordings, or the model checkpoint.

## Security issues

Do not open a public issue with exploit details. Contact the maintainer
privately. See [docs/SECURITY.md](docs/SECURITY.md) for the threat model.

## Style

- Python 3.10+ syntax, type hints on public functions.
- Keep heavy imports inside CLI command functions.
- Prefer explicit errors with a fix over silent fallbacks.
- Use atomic writes for state files.
- Keep Windows-specific code behind `sys.platform` checks.
- Follow the existing module layout; do not add a new framework for a small
  feature.

## License

By contributing, you agree that your contribution is licensed under the MIT
License in [LICENSE](LICENSE).
