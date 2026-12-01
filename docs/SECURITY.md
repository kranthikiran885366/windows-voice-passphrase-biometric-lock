# Security model

This document describes what VoxLock protects, how it does it, and
where the boundary is. It is deliberately conservative: the product is a
convenience lock, not a replacement for Windows authentication.

## 1. Scope

VoxLock runs **after** a Windows user has signed in. It shows a
full-screen lock window, captures a short phrase, verifies the speaker against
an encrypted profile, and closes on success. On repeated failure it can call
`LockWorkStation`, returning control to the Windows sign-in screen.

It is **not**:

- a Windows Credential Provider or a LogonUI replacement;
- pre-logon protection for a powered-off or freshly booted machine;
- a secure enclave, TPM-backed biometric system, or Windows Hello equivalent;
- a certified presentation-attack detection (anti-spoofing) product;
- a cloud service, and it does not sync data anywhere.

`Ctrl+Alt+Del` is owned by Windows and is never intercepted. It is the
documented recovery path and is intentionally available at all times.

## 2. Assets

| Asset | Where it lives | Protection |
| --- | --- | --- |
| Speaker embeddings and calibration | `security/credentials/<user>.enc` | Fernet, key wrapped with DPAPI |
| Master encryption key | `security/credentials/.master_key` | DPAPI (current Windows user), POSIX `0600` elsewhere |
| PIN verifier | `security/credentials/.pin_hashes` | PBKDF2-HMAC-SHA256, 480k iterations, random salt |
| Failed-attempt state | `security/lockout.json` | Plain JSON, user ACL |
| PIN lockout state | `security/pin_state.json` | Plain JSON, user ACL |
| Audit trail | `security/logs/audit.log` | Encrypted JSON lines |
| Raw audio | Never persisted | Process memory only |
| Speaker model | `ai_models/pretrained/...` | Read-only checkpoint, no secrets |

## 3. Cryptographic details

- **Symmetric encryption:** Fernet from `cryptography` (AES-128-CBC with
  HMAC-SHA256 authentication). Each value is authenticated; modifying
  ciphertext raises `InvalidToken` and is reported as tampering.
- **Key wrapping:** on Windows the Fernet key is protected with
  `CryptProtectData` (DPAPI) for the current user. Copying the key file to
  another Windows account or machine does not reveal the key. On non-Windows
  platforms the key file is written with mode `0600`.
- **PIN storage:** PBKDF2-HMAC-SHA256, 480,000 iterations, 32-byte random salt,
  constant-time comparison with `hmac.compare_digest`. PINs are 6-12 digits.
- **Replay window:** encrypted values carry an internal timestamp. The product
  does **not** enforce a TTL on profiles, because an enrolled profile must stay
  readable indefinitely. Audit entries are append-only and are not replayed.
- **No secrets in logs:** audit entries contain usernames, scores, decisions,
  and timestamps. They never contain raw audio or embedding vectors.

## 4. Authentication flow

1. The lock screen loads the encrypted profile for the selected user.
2. The user speaks a displayed sentence. Audio is captured at 16 kHz mono.
3. Quality gates reject silence, clipping, very short clips, and clips with no
   voiced content.
4. A DSP liveness score is computed. It combines pitch variation, spectral
   dynamics, echo peaks, noise variability, clipping, and spectral entropy.
5. A 192-D embedding is produced by the pretrained ECAPA-TDNN model.
6. Similarity is computed against every enrolled sample and the centroid:
   `score = 0.45 * best + 0.30 * mean + 0.25 * centroid`.
7. The score is compared with the per-user calibrated threshold (weakest
   same-speaker pair minus a margin, clamped to a sane range).
8. The decision is written to the encrypted audit log.

## 5. Lockout and recovery

- Failed voice attempts are counted per user in `security/lockout.json`.
- At `security.max_failed_attempts` (default 5), the user is locked out for
  `security.lockout_duration_minutes` (default 15).
- When `security.lock_on_max_attempts` is true, the lock screen calls
  `LockWorkStation` and exits. The Windows password is then the recovery path.
- PIN failures have a separate persistent lockout with the same shape.
- `python main.py reset-user --user NAME` removes the profile, PIN, and lockout
  state. It requires access to the Windows account, so it is an
  administrator/user-level recovery action, not a remote bypass.

## 6. Threat model

### In scope

| Threat | Mitigation |
| --- | --- |
| Someone else at an unlocked desk tries to use the session | Voice verification plus PIN fallback |
| A recorded clip of the enrolled user is replayed | Liveness heuristics and quality gates |
| A casual user kills the app to get in | Autostart, single-instance mutex, kiosk hook, workstation lock on failure |
| Profile files are copied to another account/machine | DPAPI-wrapped key; ciphertext is unreadable elsewhere |
| Profile or audit files are edited | Fernet authentication rejects modified ciphertext |
| PIN file is read | Salted PBKDF2 verifier; PIN is not recoverable |
| Repeated guessing | Persistent per-user lockout and workstation lock |

### Out of scope

| Threat | Why it is out of scope |
| --- | --- |
| An attacker with code execution as the same Windows user | They can terminate the process, read process memory, or call `LockWorkStation` themselves. Use OS-level isolation. |
| A determined attacker with a high-quality recording and a speaker | Liveness is heuristic, not certified anti-spoofing. |
| A stolen powered-off laptop | This app does not run before logon. Use BitLocker and a firmware password. |
| A malicious administrator | Administrators can replace binaries, hooks, and models. |
| Shoulder-surfing the PIN | Use a privacy filter and a longer PIN; PIN entry is masked but not physically protected. |
| Denial of service | An attacker who can delete state files can force re-enrollment or lock the user out. Back up the project folder. |
| Supply-chain compromise of PyTorch/SpeechBrain/model weights | Pin versions, verify hashes, and use a trusted package source. |

## 7. Kiosk limitations

The kiosk uses a `WH_KEYBOARD_LL` hook and hides the taskbar. It blocks:

- the Windows keys and every `Win+<key>` combination;
- `Alt+Tab`, `Alt+Esc`, `Alt+F4`, `Alt+Space`;
- `Ctrl+Esc`, `Ctrl+Shift+Esc`.

It does **not** block `Ctrl+Alt+Del`, and it cannot stop a second monitor,
remote management tools, accessibility tools started before the lock, or code
that injects input. Treat the kiosk as a deterrent that keeps honest users in
the flow, not as a security boundary.

The hook and taskbar state are removed on normal exit. A hard crash can leave
the taskbar hidden until Explorer restarts; `Ctrl+Alt+Del` still works.

## 8. Privacy

- Audio is processed in memory and discarded. It is not written to disk,
  uploaded, or used for training.
- Profiles contain derived embeddings, not voice recordings. Embeddings are
  pseudonymous but still sensitive; protect the project folder.
- Audit entries contain the username, scores, decision, and timestamp.
- The model is downloaded once from Hugging Face. After that, verification is
  fully offline.

## 9. Hardening recommendations

1. Use a standard (non-administrator) Windows account for daily work.
2. Enable BitLocker and a firmware/BIOS password.
3. Keep Windows Hello or a strong Windows password as the real account
   boundary; treat voice as a convenience layer.
4. Set a Windows account lockout policy in addition to this app's lockout.
5. Restrict NTFS permissions on the project folder to the enrolled user.
6. Keep `security/credentials/.master_key` backed up separately from the
   profiles, or accept re-enrollment after key loss.
7. Review `security/logs/audit.log` periodically with
   `python main.py audit --all`.
8. Do not run the app as administrator; it does not need elevation.

## 10. Reporting

If you find a vulnerability, open a private security advisory or contact the
maintainer rather than filing a public issue with exploit details. Include the
version, Windows build, reproduction steps, and whether the issue affects the
product path or an experimental module.
