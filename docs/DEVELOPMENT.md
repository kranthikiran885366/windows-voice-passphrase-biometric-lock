# Development

## Environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
```

`requirements.txt` contains only the product runtime. `requirements-legacy.txt`
contains the optional dependencies for the experimental modules.

## Project layout

```
main.py                     CLI and GUI launcher
config/                     dataclass configuration + JSON defaults
config/branding.py          product name, publisher, version, icon path
security/                   encryption, profiles, PIN, audit, lockout
voice_auth/                 capture, embedding, liveness, pipelines
ui/                         PySide6 lock screen and stylesheet
ui/icons.py                 Qt identity and window icon helpers
windows/                    kiosk hook, LockWorkStation, autostart, mutex
tests/                      pytest suite
docs/                       current documentation
docs/archive/legacy/        superseded documentation (historical only)
voxlock.spec                 PyInstaller spec
```

## Running

```powershell
python main.py doctor
python main.py devices
python main.py users
python main.py about
python main.py enroll --user dev
python main.py auth --user dev
python main.py verify-file --user dev --file sample.wav
python main.py status
```

Use `--debug` for verbose logging. Application logs go to `logs/app.log`.

## Tests

```powershell
python -m pytest tests -q
python -m pytest tests -q -k "not real_enrollment"
python -m pytest tests --cov=. --cov-report=term-missing
```

What the suite covers:

| File | Coverage |
| --- | --- |
| `test_encryption.py` | Round-trip, tamper rejection, associated data, key persistence, no default TTL |
| `test_pin_auth.py` | PIN format, verification, salted storage, persistent lockout |
| `test_lockout_manager.py` | Counters, expiry, persistence, corrupt state |
| `test_profile_store.py` | Encryption at rest, atomic save, tamper rejection, username validation |
| `test_config.py` | Defaults, round-trip, unknown-key tolerance |
| `test_embedding.py` | Cosine math, calibration, quality gates, liveness, real ECAPA end-to-end |
| `test_branding.py` | Publisher/version metadata in the exe resource, installer, and pyproject; icon; Qt identity |

Tests run in temporary directories, so the developer's real master key,
profiles, and lockout state are never touched. The end-to-end test synthesizes
speech with Windows SAPI and skips when SAPI or the model is unavailable.

### Test fixtures

`tests/conftest.py` uses `System.Speech` to generate two distinct voices. The
result is cached for the session. If you are on a machine without those voices,
the speaker test is skipped rather than replaced with random noise.

## Model

- Source: `speechbrain/spkrec-ecapa-voxceleb`
- Local path: `ai_models/pretrained/spkrec-ecapa-voxceleb`
- Fetch: `python main.py download-models`
- Windows loading uses `LocalStrategy.COPY` to avoid symlink privileges.

Do not commit the model. It is ignored by `.gitignore` and downloaded per
machine. If you change the model or embedding pipeline, bump
`EMBEDDING_VERSION` in `voice_auth/embedding_engine.py` and require
re-enrollment.

## Adding a command

1. Write a `cmd_<name>(args) -> int` function in `main.py`.
2. Return `EXIT_OK`, `EXIT_ERROR`, `EXIT_DENIED`, or `EXIT_LOCKED_OUT`.
3. Register it in `build_parser()` with `add(...)`.
4. Keep heavy imports inside the function so `python main.py --help` stays fast.
5. Add or update tests.

## Coding guidelines

- Keep the product path free of experimental imports.
- Prefer explicit errors with a fix over silent fallbacks.
- Never write raw audio to disk.
- Keep user-visible messages honest: no accuracy claims that are not measured.
- Use atomic writes (`tmp` + `os.replace` + `fsync`) for state.
- Treat the kiosk as a deterrent, not a security boundary.
- Keep Windows-specific code behind `sys.platform` checks.

## Packaging

```powershell
python -m PyInstaller --noconfirm --clean voxlock.spec
iscc installer\VoxLock.iss
```

The spec:

- bundles `config/system_config.json`, the icon, and the pretrained model;
- excludes TensorFlow, OpenCV, scikit-learn, torchaudio, sentencepiece, and other
  optional SpeechBrain/Torch integrations;
- uses `hooks/hook-torch.py` instead of the stock torch hook. The stock hook
  imports every torch subpackage in an isolated process, which takes 20+ minutes
  on Windows;
- ships SpeechBrain as loose `.py` files (`module_collection_mode`), because its
  `__init__.py` scans its own package directories and fails inside a PYZ archive;
- embeds publisher and version metadata from `windows/version_info.txt`
  (`EXE(version=...)`), and the multi-resolution `windows/app_icon.ico`;
- produces a one-folder build with `contents_directory="."`, so writable state
  is created next to the executable.

Product name, publisher, version, copyright, repository URL, and the icon path
live in `config/branding.py`. `tests/test_branding.py` fails if
`windows/version_info.txt`, `installer/VoxLock.iss`, or `pyproject.toml` drift
from those values.

The executable is windowed (`console=False`). It attaches to the terminal it was
launched from, so `.\VoxLock.exe doctor` prints normally; when started
without a terminal, output goes to `logs/app.log` next to the executable.

See [RELEASING.md](RELEASING.md) for signing and the automated workflow.

## Versioning

- `pyproject.toml` and `main.py version` carry the product version.
- `EMBEDDING_VERSION` covers profile compatibility.
- `schema_version` covers the profile JSON shape.
- Document user-visible changes in `CHANGELOG.md`.
