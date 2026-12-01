"""Portable, passphrase-protected backup and restore.

Profiles are encrypted with a machine key that is wrapped by Windows DPAPI, so
copying ``security/credentials`` alone is not enough to move a profile to
another PC. A backup bundle therefore contains the *unwrapped* Fernet key plus
the encrypted profiles, all sealed with a key derived from a user passphrase
(PBKDF2-HMAC-SHA256, 600,000 iterations).

The passphrase is never stored. Losing it means the backup cannot be restored.
A restored key is wrapped with DPAPI again on Windows.
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import platform
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

MAGIC = b"SVLBACKUP1"
SALT_LENGTH = 16
PBKDF2_ITERATIONS = 600_000
BACKUP_VERSION = 1

# Files that make up a restorable installation. Missing entries are skipped.
BACKUP_PATHS = [
    "security/credentials/.master_key",
    "security/credentials/.pin_hashes",
    "security/logs/audit.log",
    "security/pin_state.json",
    "security/lockout.json",
    "config/system_config.json",
]


class BackupError(RuntimeError):
    """Raised when a backup cannot be created or restored."""


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    if not passphrase or len(passphrase) < 8:
        raise BackupError("Backup passphrase must be at least 8 characters")
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=PBKDF2_ITERATIONS,
    )
    return base64.urlsafe_b64encode(kdf.derive(passphrase.encode("utf-8")))


def _unwrap_key(raw: bytes) -> bytes:
    """Return the raw Fernet key from a DPAPI-wrapped or plain key file."""
    if sys.platform == "win32" and raw[:6] == b"DPAPI:":
        import win32crypt

        return win32crypt.CryptUnprotectData(raw[6:], None, None, None, 0)[1]
    return raw


def _wrap_key(raw: bytes) -> bytes:
    if sys.platform == "win32":
        try:
            import win32crypt

            return b"DPAPI:" + win32crypt.CryptProtectData(
                raw, None, None, None, None, 0
            )
        except ImportError:
            return raw
    return raw


def _collect_files(root: Path) -> Dict[str, bytes]:
    files: Dict[str, bytes] = {}

    for relative in BACKUP_PATHS:
        path = root / relative
        if path.is_file():
            files[relative] = path.read_bytes()

    credentials = root / "security" / "credentials"
    if credentials.is_dir():
        for path in sorted(credentials.glob("*.enc")):
            files[path.relative_to(root).as_posix()] = path.read_bytes()

    return files


def create_backup(
    output_path: str | Path,
    passphrase: str,
    root: str | Path = ".",
) -> Path:
    """Write an encrypted backup bundle and return its path."""
    root = Path(root)
    key_file = root / "security" / "credentials" / ".master_key"
    if not key_file.exists():
        raise BackupError("No master key found; enroll a profile before backing up")

    files = _collect_files(root)
    if not any(name.endswith(".enc") for name in files):
        raise BackupError("No encrypted profiles found; nothing to back up")

    raw_key = _unwrap_key(key_file.read_bytes())
    # Validate the key before sealing it into the archive.
    try:
        Fernet(raw_key)
    except Exception as exc:  # noqa: BLE001
        raise BackupError(f"Master key is not a valid Fernet key: {exc}") from exc

    payload = {
        "version": BACKUP_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "platform": platform.platform(),
        "hostname": platform.node(),
        "master_key": base64.b64encode(raw_key).decode("ascii"),
        "files": {
            name: base64.b64encode(data).decode("ascii")
            for name, data in files.items()
        },
    }

    salt = os.urandom(SALT_LENGTH)
    token = Fernet(_derive_key(passphrase, salt)).encrypt(
        gzip.compress(json.dumps(payload).encode("utf-8"), 9)
    )

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = output_path.with_suffix(output_path.suffix + ".tmp")
    with open(tmp, "wb") as f:
        f.write(MAGIC + salt + token)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, output_path)
    try:
        os.chmod(output_path, 0o600)
    except OSError:
        pass
    return output_path


def read_backup(path: str | Path, passphrase: str) -> Dict:
    """Decrypt and validate a backup bundle."""
    path = Path(path)
    if not path.is_file():
        raise BackupError(f"Backup file not found: {path}")
    raw = path.read_bytes()
    if not raw.startswith(MAGIC):
        raise BackupError("Not a VoxLock backup file")
    body = raw[len(MAGIC):]
    if len(body) <= SALT_LENGTH:
        raise BackupError("Backup file is truncated")
    salt, token = body[:SALT_LENGTH], body[SALT_LENGTH:]

    try:
        decrypted = Fernet(_derive_key(passphrase, salt)).decrypt(token)
    except InvalidToken as exc:
        raise BackupError("Wrong passphrase or corrupted backup") from exc

    try:
        payload = json.loads(gzip.decompress(decrypted))
    except Exception as exc:  # noqa: BLE001
        raise BackupError(f"Backup payload is invalid: {exc}") from exc

    if payload.get("version") != BACKUP_VERSION:
        raise BackupError(f"Unsupported backup version: {payload.get('version')}")
    if not payload.get("master_key") or not payload.get("files"):
        raise BackupError("Backup is missing the key or file data")
    return payload


def backup_info(path: str | Path, passphrase: str) -> Dict[str, object]:
    """Return non-secret metadata about a backup."""
    payload = read_backup(path, passphrase)
    return {
        "created_at": payload.get("created_at"),
        "platform": payload.get("platform"),
        "hostname": payload.get("hostname"),
        "files": sorted(payload.get("files", {})),
    }


def _rollback_dir(root: Path) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    target = root / "data" / "backups" / f"pre-restore-{stamp}"
    target.mkdir(parents=True, exist_ok=True)
    return target


def restore_backup(
    path: str | Path,
    passphrase: str,
    root: str | Path = ".",
    force: bool = False,
) -> List[str]:
    """Restore a backup bundle. Existing files are copied aside first."""
    root = Path(root)
    payload = read_backup(path, passphrase)

    try:
        raw_key = base64.b64decode(payload["master_key"])
        Fernet(raw_key)
    except Exception as exc:  # noqa: BLE001
        raise BackupError(f"Backup contains an invalid master key: {exc}") from exc

    files = {
        name: base64.b64decode(data)
        for name, data in payload["files"].items()
    }

    existing_profiles = list((root / "security" / "credentials").glob("*.enc"))
    if existing_profiles and not force:
        raise BackupError(
            "Profiles already exist. Re-run with --force to replace them "
            "(the current files are copied to data/backups first)."
        )

    rollback = _rollback_dir(root)
    restored: List[str] = []

    # Stage every file before touching the live installation.
    staged: List[tuple[Path, Path]] = []
    for relative, data in files.items():
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_suffix(destination.suffix + ".restore")
        if destination.exists():
            backup_copy = rollback / relative
            backup_copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(destination, backup_copy)
        if relative.endswith(".master_key"):
            data = _wrap_key(raw_key)
        with open(temporary, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        staged.append((temporary, destination))

    for temporary, destination in staged:
        os.replace(temporary, destination)
        restored.append(destination.relative_to(root).as_posix())

    # Verify the restored key can read every restored profile before declaring
    # success. If not, put the previous files back.
    try:
        from security.encryption import EncryptionManager
        from security.profile_store import ProfileStore

        store = ProfileStore(
            credentials_dir=root / "security" / "credentials",
            encryption=EncryptionManager(
                master_key_file=root / "security" / "credentials" / ".master_key"
            ),
        )
        for user in store.list_users():
            store.load(user)
    except Exception as exc:  # noqa: BLE001
        for name in restored:
            destination = root / name
            backup_copy = rollback / name
            if backup_copy.exists():
                shutil.copy2(backup_copy, destination)
            elif destination.exists():
                destination.unlink()
        raise BackupError(f"Restored profiles could not be read: {exc}") from exc

    return restored
