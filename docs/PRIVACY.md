# Privacy notice

VoxLock is a local desktop application. It has no account system, no
telemetry, no analytics SDK, and no network service of its own. The only network
access happens when you explicitly download the pretrained speaker model with
`download-models` or `setup`.

## What is stored on this PC

| Data | Purpose | Protection |
| --- | --- | --- |
| Voice profile (`security/credentials/<user>.enc`) | Derived ECAPA speaker embeddings and a calibrated threshold | Encrypted with a machine key; the key is wrapped with Windows DPAPI |
| Master key (`security/credentials/.master_key`) | Decrypts profiles and audit entries | DPAPI, current Windows user |
| PIN verifier (`security/credentials/.pin_hashes`) | Optional PIN fallback | PBKDF2-HMAC-SHA256, per-user salt, 480,000 iterations |
| Lockout state (`security/pin_state.json`, `security/lockout.json`) | Enforce retry delays | Plain JSON; contains counters and timestamps only |
| Audit log (`security/logs/audit.log`) | Security decisions and scores | Encrypted JSON lines |
| Application log (`logs/app.log`) | Troubleshooting | Plain text; no audio |
| Configuration (`config/system_config.json`) | App settings | Plain text; no secrets |

## What is never stored

- Raw microphone audio. Recordings are processed in memory and discarded.
- Voiceprints in a form that can be replayed as audio. Only derived embeddings
  are stored.
- Passwords, Windows credentials, or PINs in plaintext.
- Browsing history, keystrokes, screenshots, or telemetry.

## Retention and deletion

Data stays until you remove it. To delete one user:

```powershell
python main.py reset-user --user NAME
```

To delete everything, remove the application folder and the state folders it
created (`security/`, `logs/`, `data/`). Deleting `.master_key` makes existing
profiles permanently unreadable.

## Backups

`python main.py backup` creates a passphrase-encrypted archive containing the
profiles, the unwrapped encryption key, PIN verifiers, audit log, and
configuration. The passphrase is never stored and cannot be recovered. Keep the
archive somewhere you trust, and treat it as sensitive: it contains the key that
protects the profiles.

## Support bundles

`python main.py support-bundle` creates a zip with diagnostics and the
application log. It excludes profiles, the master key, PIN hashes, and raw audit
entries. The log can still contain local usernames and file paths; review it
before sharing.

## Children and sensitive use

The app is not directed at children. Do not use it as the only protection for
medical, financial, or other high-sensitivity data. Voice is a convenience
factor, not a legal identity proof.

## Changes

If this notice changes, the change is recorded in `CHANGELOG.md` and applies to
the next release.
