# Architecture

VoxLock is a small Python application with a deliberately narrow
product path. Everything below is wired into the lock screen; the
"experimental" section is not.

## Product path

```
main.py
  -> config/system_config.py
  -> security/encryption.py          DPAPI-wrapped Fernet key
  -> security/profile_store.py       encrypted profiles
  -> security/audit_logger.py        encrypted audit lines
  -> security/pin_auth.py            PBKDF2 PIN + lockout
  -> security/lockout_manager.py     failed-attempt state
  -> voice_auth/audio_capture.py     sounddevice recording
  -> voice_auth/embedding_engine.py  SpeechBrain ECAPA-TDNN
  -> voice_auth/liveness_detector.py DSP liveness
  -> voice_auth/enrollment_pipeline.py
  -> voice_auth/verification_pipeline.py
  -> ui/lockscreen.py                PySide6 lock window
  -> windows/kiosk.py                keyboard hook + taskbar
  -> windows/windows_integration.py  LockWorkStation, autostart, mutex
```

## Enrollment flow

```
microphone
  -> AudioCapture.record()            16 kHz mono, silence stop
  -> analyse_quality()                duration, RMS, clipping, voiced ratio
  -> LivenessDetector.compute_liveness_score()
  -> SpeakerEmbedder.embed()          192-D L2-normalised embedding
  -> consistency check                weakest same-speaker pair
  -> calibrate_threshold()            threshold = weakest - margin, clamped
  -> ProfileStore.save()              Fernet-encrypted JSON, atomic write
```

Five clips are requested by default; at least four usable clips are required.
Raw audio is discarded when the function returns.

## Verification flow

```
microphone
  -> quality gates                    short / silent / clipping / no speech
  -> liveness gate                    configurable threshold (default 0.45)
  -> SpeakerEmbedder.embed()
  -> score_against_profile()          0.45*best + 0.30*mean + 0.25*centroid
  -> compare with per-user threshold
  -> AuditLogger.log_authentication_attempt()
  -> unlock window or record failure
```

After `max_failed_attempts` failures the lock screen records a lockout, calls
`LockWorkStation`, and exits.

## Module map

| Path | Responsibility |
| --- | --- |
| `main.py` | CLI, setup, diagnostics, GUI launch, autostart |
| `config/branding.py` | Product name, publisher, version, copyright, icon path |
| `config/system_config.py` | Typed configuration with forward-compatible loading |
| `config/system_config.json` | Default settings |
| `security/encryption.py` | Fernet key lifecycle, DPAPI wrapping, tamper detection |
| `security/profile_store.py` | Validate usernames, save/load/delete encrypted profiles |
| `security/audit_logger.py` | Thread-safe encrypted audit log and statistics |
| `security/pin_auth.py` | PIN hashing, verification, persistent lockout |
| `security/lockout_manager.py` | Failed-attempt counters and expiry |
| `security/backup.py` | Passphrase-encrypted backup and restore |
| `security/key_rotation.py` | Master-key rotation with staged re-encryption |
| `voice_auth/evaluation.py` | FAR/FRR/EER evaluation for labelled clips |
| `voice_auth/audio_capture.py` | Device enumeration and bounded recording |
| `voice_auth/embedding_engine.py` | Model download/load, quality metrics, cosine scoring |
| `voice_auth/liveness_detector.py` | Multi-feature DSP liveness score |
| `voice_auth/enrollment_pipeline.py` | Guided enrollment and calibration |
| `voice_auth/verification_pipeline.py` | One-shot verification and mic capture |
| `ui/lockscreen.py` | Lock window, workers, PIN mode, lockout UI |
| `ui/setup_wizard.py` | First-run GUI enrollment, PIN, and autostart |
| `ui/icons.py` | Qt application identity and window icon |
| `ui/styles.py` | Qt stylesheet |
| `windows/kiosk.py` | Low-level keyboard hook, taskbar hide/restore |
| `windows/windows_integration.py` | `LockWorkStation`, HKCU autostart, mutex, diagnostics |
| `windows/startup_script.py` | Thin wrapper for legacy startup scripts |
| `tests/` | Unit and end-to-end tests |

## Data flow and storage

Profiles are JSON objects encrypted as a single Fernet token:

```json
{
  "schema_version": 2,
  "username": "alex",
  "engine": "speechbrain-ecapa-voxceleb",
  "embedding_version": 2,
  "embedding_dim": 192,
  "sample_rate": 16000,
  "num_samples": 5,
  "embeddings": [[...], ...],
  "centroid": [...],
  "threshold": 0.795,
  "intra_similarity": 0.915,
  "liveness_mean": 0.82
}
```

Writes go to a temporary file, are flushed with `fsync`, and are moved into
place with `os.replace`. A crash therefore leaves either the old profile or the
new one, never a partial file.

## Model

`voice_auth/embedding_engine.py` loads
`speechbrain/spkrec-ecapa-voxceleb` into
`ai_models/pretrained/spkrec-ecapa-voxceleb`. On Windows, SpeechBrain is told
to copy files instead of creating symlinks (`LocalStrategy.COPY`), because
symlink creation requires Developer Mode or elevation. The model is loaded once
per process and reused; first load takes roughly 20 seconds on CPU, and a
3-5 second clip takes roughly 2-3 seconds to embed.

## Configuration

`SystemConfig` is a tree of dataclasses. `load_from_file` ignores unknown keys,
so a configuration written by a newer build does not crash an older one.
`save_to_file` writes atomically.

## Experimental modules

These exist in the repository but are **not** imported by the product path:

- `ai_models/model_inference.py`, `train_model.py`,
  `face_recognition_model.py`, `iris_recognition_model.py` — legacy models and
  training scripts. The old Keras model was not trained on speaker data.
- `voice_auth/multi_biometric_verification.py`,
  `facial_liveness_detector.py`, `passive_authentication.py`,
  `fallback_authentication.py`, `voice_processor.py`,
  `offline_verification.py` — experimental voice/face/iris research code.
- `security/threat_detection.py`, `notification_system.py`,
  `developer_failsafe.py` — optional alerting and a developer override flow.
- `ui/waveform_animation.py` - unused visual effect. The 3D OpenGL avatar is
  archived at `docs/archive/legacy/avatar_system.py` (PyQt5/QGLWidget era).
- `voice_bot/` and `demo/` — demos.
- `config/offline_mode.py`, `config/sync_manager.py` — cloud/sync stubs.

If you work on these, install `requirements-legacy.txt`. They should not be
presented as production features.
