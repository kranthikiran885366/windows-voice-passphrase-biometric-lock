"""Master-key rotation.

Rotating the key is a destructive operation if it fails halfway, so this module
takes a full copy of every affected file first, stages all new ciphertext in
temporary files, and only then swaps the key and files into place. The new key
is validated against every profile and every audit line before the old files
are discarded.
"""

from __future__ import annotations

import base64
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Tuple

from cryptography.fernet import Fernet

from security.encryption import EncryptionManager

KEY_RELATIVE = "security/credentials/.master_key"
AUDIT_RELATIVE = "security/logs/audit.log"


class RotationError(RuntimeError):
    """Raised when key rotation cannot be completed safely."""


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


def _encrypted_files(root: Path) -> List[Path]:
    files: List[Path] = []
    credentials = root / "security" / "credentials"
    if credentials.is_dir():
        files.extend(sorted(credentials.glob("*.enc")))
    audit = root / AUDIT_RELATIVE
    if audit.is_file():
        files.append(audit)
    return files


def _rotate_profile(path: Path, old: EncryptionManager, new: EncryptionManager) -> bytes:
    payload = old.decrypt_data(path.read_bytes())
    return new.encrypt_data(payload)


def _decrypt_audit(path: Path, manager: EncryptionManager) -> bytes:
    output: List[bytes] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        output.append(manager.decrypt_data(base64.b64decode(line)).encode("utf-8"))
    return b"\n".join(output) + (b"\n" if output else b"")


def _backup_dir(root: Path) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    target = root / "data" / "backups" / f"key-rotation-{stamp}"
    target.mkdir(parents=True, exist_ok=True)
    return target


def rotate_master_key(root: str | Path = ".") -> Dict[str, object]:
    """Rotate the master key and re-encrypt profiles and the audit log."""
    root = Path(root)
    key_path = root / KEY_RELATIVE
    if not key_path.exists():
        raise RotationError("No master key found; nothing to rotate")

    old_manager = EncryptionManager(master_key_file=key_path)
    files = _encrypted_files(root)

    # Decrypt everything first. If any file is unreadable, stop before writing.
    plaintext: Dict[Path, bytes] = {}
    for path in files:
        try:
            if path == root / AUDIT_RELATIVE:
                plaintext[path] = _decrypt_audit(path, old_manager)
            else:
                plaintext[path] = old_manager.decrypt_data(path.read_bytes()).encode("utf-8")
        except Exception as exc:  # noqa: BLE001
            raise RotationError(f"Cannot decrypt {path}: {exc}") from exc

    backup = _backup_dir(root)
    for path in files:
        relative = path.relative_to(root)
        destination = backup / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
    key_backup = backup / KEY_RELATIVE
    key_backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(key_path, key_backup)

    new_raw_key = Fernet.generate_key()
    new_key_path = key_path.with_suffix(".new")
    new_key_path.write_bytes(_wrap_key(new_raw_key))
    try:
        os.chmod(new_key_path, 0o600)
    except OSError:
        pass

    new_manager = EncryptionManager(master_key_file=new_key_path)
    staged: List[Tuple[Path, Path]] = []
    try:
        for path in files:
            if path == root / AUDIT_RELATIVE:
                data = _rotate_audit_text(plaintext[path], new_manager)
            else:
                data = new_manager.encrypt_data(plaintext[path].decode("utf-8"))
            temporary = path.with_suffix(path.suffix + ".rotate")
            temporary.write_bytes(data)
            staged.append((temporary, path))

        # Validate the new key against the staged ciphertext before swapping.
        for temporary, _path in staged:
            if _path == root / AUDIT_RELATIVE:
                for line in temporary.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        new_manager.decrypt_data(base64.b64decode(line))
            else:
                new_manager.decrypt_data(temporary.read_bytes())

        os.replace(new_key_path, key_path)
        for temporary, path in staged:
            os.replace(temporary, path)
    except Exception as exc:  # noqa: BLE001
        # Restore the previous key and files from the backup.
        for temporary, _path in staged:
            if temporary.exists():
                temporary.unlink()
        if new_key_path.exists():
            new_key_path.unlink()
        shutil.copy2(backup / KEY_RELATIVE, key_path)
        for path in files:
            shutil.copy2(backup / path.relative_to(root), path)
        raise RotationError(f"Key rotation failed and was rolled back: {exc}") from exc

    # Final end-to-end validation on the live files.
    try:
        check = EncryptionManager(master_key_file=key_path)
        for path in files:
            if path == root / AUDIT_RELATIVE:
                for line in path.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        check.decrypt_data(base64.b64decode(line))
            else:
                check.decrypt_data(path.read_bytes())
    except Exception as exc:  # noqa: BLE001
        raise RotationError(
            f"Rotated files failed validation; backups are in {backup}: {exc}"
        ) from exc

    return {
        "rotated_files": [path.relative_to(root).as_posix() for path in files],
        "backup_dir": str(backup),
    }


def _rotate_audit_text(plaintext_lines: bytes, manager: EncryptionManager) -> bytes:
    output: List[bytes] = []
    for line in plaintext_lines.splitlines():
        if not line.strip():
            continue
        output.append(base64.b64encode(manager.encrypt_data(line)))
    return b"\n".join(output) + (b"\n" if output else b"")
