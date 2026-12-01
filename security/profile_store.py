"""
Encrypted, atomic storage for enrolled voice profiles.

A profile contains derived speaker embeddings plus calibration metadata. Raw
audio is never stored. The file is encrypted with the machine's master key
(DPAPI-wrapped on Windows) and written atomically.
"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

from security.encryption import EncryptionManager

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


class ProfileError(RuntimeError):
    """Raised for invalid or unreadable profiles."""


def validate_username(username: str) -> str:
    if not isinstance(username, str) or not USERNAME_RE.match(username):
        raise ProfileError(
            "Username must be 1-64 characters: letters, numbers, underscore, dot, hyphen"
        )
    return username


class ProfileStore:
    def __init__(
        self,
        credentials_dir: str | Path = "security/credentials",
        encryption: EncryptionManager | None = None,
    ) -> None:
        self.dir = Path(credentials_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.encryption = encryption or EncryptionManager()
        self._lock = threading.Lock()

    def path_for(self, username: str) -> Path:
        return self.dir / f"{validate_username(username)}.enc"

    def exists(self, username: str) -> bool:
        return self.path_for(username).exists()

    def save(self, username: str, profile: Dict) -> Path:
        username = validate_username(username)
        payload = dict(profile)
        payload["username"] = username
        payload.setdefault("schema_version", 2)
        payload["updated_at"] = datetime.now(timezone.utc).isoformat()

        encrypted = self.encryption.encrypt_data(
            json.dumps(payload, separators=(",", ":"), default=float)
        )

        path = self.path_for(username)
        tmp = path.with_suffix(".enc.tmp")
        with self._lock:
            with open(tmp, "wb") as f:
                f.write(encrypted)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return path

    def load(self, username: str) -> Dict:
        path = self.path_for(username)
        if not path.exists():
            raise ProfileError(f"No voice profile enrolled for '{username}'")

        try:
            with open(path, "rb") as f:
                encrypted = f.read()
            raw = self.encryption.decrypt_data(encrypted)
            profile = json.loads(raw)
        except Exception as exc:
            raise ProfileError(f"Could not read the voice profile: {exc}") from exc

        if not profile.get("embeddings") and not profile.get("centroid"):
            raise ProfileError("Voice profile is missing embeddings")
        return profile

    def delete(self, username: str) -> bool:
        path = self.path_for(username)
        if path.exists():
            path.unlink()
            return True
        return False

    def list_users(self) -> List[str]:
        users = []
        for path in sorted(self.dir.glob("*.enc")):
            if path.name.startswith("."):
                continue
            users.append(path.stem)
        return users
