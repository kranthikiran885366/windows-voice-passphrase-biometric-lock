"""
Persistent failed-attempt tracking and lockout policy.

State is stored in ``security/lockout.json`` and survives restarts, so a user
cannot reset the attempt counter by killing the process. Writes are atomic and
guarded by a process-local lock. Timestamps are timezone-aware UTC.

This is intentionally simple: it complements, but does not replace, Windows
account lockout policy. Ctrl+Alt+Del and the Windows password remain available
as the recovery path.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Optional


class LockoutManager:
    """Track failed authentication attempts per user."""

    def __init__(
        self,
        lockout_file: str | Path = "security/lockout.json",
        max_attempts: int = 5,
        lockout_duration_minutes: int = 15,
    ) -> None:
        self.lockout_file = Path(lockout_file)
        self.lockout_file.parent.mkdir(parents=True, exist_ok=True)
        self.max_attempts = max(1, int(max_attempts))
        self.lockout_duration = timedelta(minutes=max(1, int(lockout_duration_minutes)))
        self.lockout_duration_minutes = max(1, int(lockout_duration_minutes))
        self._lock = threading.Lock()
        self.lockout_data = self._load_lockout_data()

    # ------------------------------------------------------------------
    # Storage
    # ------------------------------------------------------------------
    def _load_lockout_data(self) -> Dict:
        if not self.lockout_file.exists():
            return {}
        try:
            with open(self.lockout_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            # A corrupt state file must not crash the lock screen. Treat it as
            # empty; the next write replaces it atomically.
            return {}

    def _save_lockout_data(self) -> None:
        tmp = self.lockout_file.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.lockout_data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.lockout_file)
        try:
            os.chmod(self.lockout_file, 0o600)
        except OSError:
            pass

    def _entry(self, username: str) -> Dict:
        entry = self.lockout_data.get(username)
        if not isinstance(entry, dict):
            entry = {"failed_attempts": 0, "last_attempt": None, "locked_until": None}
            self.lockout_data[username] = entry
        entry.setdefault("failed_attempts", 0)
        entry.setdefault("last_attempt", None)
        entry.setdefault("locked_until", None)
        return entry

    @staticmethod
    def _parse_timestamp(value: Optional[str]) -> Optional[datetime]:
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(value)
        except (ValueError, TypeError):
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def record_failed_attempt(self, username: str) -> int:
        """Record a failure and return the number of attempts remaining."""
        with self._lock:
            entry = self._entry(username)
            entry["failed_attempts"] = int(entry.get("failed_attempts") or 0) + 1
            entry["last_attempt"] = datetime.now(timezone.utc).isoformat()

            if entry["failed_attempts"] >= self.max_attempts:
                entry["locked_until"] = (
                    datetime.now(timezone.utc) + self.lockout_duration
                ).isoformat()

            self._save_lockout_data()
            return max(0, self.max_attempts - entry["failed_attempts"])

    def record_successful_attempt(self, username: str) -> None:
        """Reset failures and any active lockout for this user."""
        with self._lock:
            if username in self.lockout_data:
                self.lockout_data[username] = {
                    "failed_attempts": 0,
                    "last_attempt": datetime.now(timezone.utc).isoformat(),
                    "locked_until": None,
                }
                self._save_lockout_data()

    def is_locked(self, username: str) -> bool:
        with self._lock:
            entry = self.lockout_data.get(username)
            if not isinstance(entry, dict):
                return False
            locked_until = self._parse_timestamp(entry.get("locked_until"))
            if locked_until is None:
                return False
            if datetime.now(timezone.utc) >= locked_until:
                # Lockout expired: clear it and reset the counter so the user
                # gets a fresh set of attempts.
                entry["locked_until"] = None
                entry["failed_attempts"] = 0
                self._save_lockout_data()
                return False
            return True

    def get_lockout_time_remaining(self, username: str) -> int:
        """Remaining lockout time in whole seconds (0 when not locked)."""
        with self._lock:
            entry = self.lockout_data.get(username)
            if not isinstance(entry, dict):
                return 0
            locked_until = self._parse_timestamp(entry.get("locked_until"))
            if locked_until is None:
                return 0
            remaining = locked_until - datetime.now(timezone.utc)
            return max(0, int(remaining.total_seconds()))

    def get_failed_attempts(self, username: str) -> int:
        with self._lock:
            entry = self.lockout_data.get(username)
            if not isinstance(entry, dict):
                return 0
            return int(entry.get("failed_attempts") or 0)

    def clear_user(self, username: str) -> None:
        """Forget all state for one user (used by ``reset-user``)."""
        with self._lock:
            if self.lockout_data.pop(username, None) is not None:
                self._save_lockout_data()

    def reset_all(self) -> None:
        with self._lock:
            self.lockout_data = {}
            self._save_lockout_data()
