"""
PIN fallback authentication.

PINs are stored as PBKDF2-HMAC-SHA256 hashes with a per-user random salt.
Failed attempts and lockouts persist across restarts in
``security/pin_state.json``. Comparison uses ``hmac.compare_digest``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger(__name__)


class PINAuthenticationSystem:
    PIN_LENGTH_MIN = 6
    PIN_LENGTH_MAX = 12
    MAX_ATTEMPTS = 5
    LOCKOUT_DURATION_MINUTES = 15
    PBKDF2_ITERATIONS = 480_000

    def __init__(
        self,
        audit_logger=None,
        pin_file: str = "security/credentials/.pin_hashes",
        state_file: str = "security/pin_state.json",
    ) -> None:
        self.audit_logger = audit_logger
        self.pin_file = Path(pin_file)
        self.state_file = Path(state_file)
        self.pin_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Storage
    # ------------------------------------------------------------------
    def _load_pins(self) -> Dict:
        try:
            if self.pin_file.exists():
                with open(self.pin_file, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception as exc:
            logger.error("Failed to load PIN hashes: %s", exc)
        return {}

    def _save_pins(self, pins: Dict) -> None:
        tmp = self.pin_file.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(pins, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.pin_file)
        try:
            os.chmod(self.pin_file, 0o600)
        except OSError:
            pass

    def _load_state(self) -> Dict:
        try:
            if self.state_file.exists():
                with open(self.state_file, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception:
            pass
        return {}

    def _save_state(self, state: Dict) -> None:
        tmp = self.state_file.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.state_file)
        try:
            os.chmod(self.state_file, 0o600)
        except OSError:
            pass

    # ------------------------------------------------------------------
    # PIN management
    # ------------------------------------------------------------------
    def _validate_pin_format(self, pin: str) -> bool:
        return (
            isinstance(pin, str)
            and self.PIN_LENGTH_MIN <= len(pin) <= self.PIN_LENGTH_MAX
            and pin.isdigit()
        )

    def set_user_pin(self, username: str, pin: str) -> bool:
        if not self._validate_pin_format(pin):
            logger.error("PIN must be %s-%s digits", self.PIN_LENGTH_MIN, self.PIN_LENGTH_MAX)
            return False

        salt = os.urandom(32)
        digest = hashlib.pbkdf2_hmac(
            "sha256", pin.encode("utf-8"), salt, self.PBKDF2_ITERATIONS
        )
        with self._lock:
            pins = self._load_pins()
            pins[username] = {
                "salt": salt.hex(),
                "hash": digest.hex(),
                "created": datetime.now(timezone.utc).isoformat(),
                "version": 2,
            }
            self._save_pins(pins)

        if self.audit_logger:
            self.audit_logger.log_security_event("PIN_SET", f"user={username}")
        return True

    def remove_user_pin(self, username: str) -> bool:
        with self._lock:
            pins = self._load_pins()
            if username not in pins:
                return False
            del pins[username]
            self._save_pins(pins)
        if self.audit_logger:
            self.audit_logger.log_security_event("PIN_REMOVED", f"user={username}")
        return True

    def has_pin(self, username: str) -> bool:
        return username in self._load_pins()

    # ------------------------------------------------------------------
    # Lockout
    # ------------------------------------------------------------------
    def _check_lockout(self, username: str) -> tuple[bool, int]:
        state = self._load_state().get(username, {})
        locked_until = state.get("locked_until")
        if not locked_until:
            return False, 0
        try:
            until = datetime.fromisoformat(locked_until)
        except ValueError:
            return False, 0
        now = datetime.now(timezone.utc)
        if now >= until:
            return False, 0
        return True, max(1, int((until - now).total_seconds() // 60) + 1)

    def _record_failure(self, username: str) -> int:
        """Record a failure and return attempts remaining."""
        state = self._load_state()
        user = state.setdefault(username, {"failures": [], "locked_until": None})
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=self.LOCKOUT_DURATION_MINUTES)
        failures = []
        for value in user.get("failures", []):
            try:
                if datetime.fromisoformat(value) > cutoff:
                    failures.append(value)
            except ValueError:
                pass
        failures.append(datetime.now(timezone.utc).isoformat())
        user["failures"] = failures

        remaining = max(0, self.MAX_ATTEMPTS - len(failures))
        if remaining == 0:
            user["locked_until"] = (
                datetime.now(timezone.utc)
                + timedelta(minutes=self.LOCKOUT_DURATION_MINUTES)
            ).isoformat()
        self._save_state(state)
        return remaining

    def _clear_failures(self, username: str) -> None:
        state = self._load_state()
        if username in state:
            state[username] = {"failures": [], "locked_until": None}
            self._save_state(state)

    # ------------------------------------------------------------------
    # Verification
    # ------------------------------------------------------------------
    def verify_pin(self, username: str, pin: str) -> Dict:
        locked, remaining_minutes = self._check_lockout(username)
        if locked:
            return {
                "authenticated": False,
                "reason": f"PIN locked. Try again in {remaining_minutes} minutes.",
                "locked_out": True,
                "retry_after_minutes": remaining_minutes,
            }

        pins = self._load_pins()
        record = pins.get(username)
        if not record:
            self._record_failure(username)
            return {
                "authenticated": False,
                "reason": "PIN is not configured for this user",
                "locked_out": False,
            }

        try:
            salt = bytes.fromhex(record["salt"])
            stored = bytes.fromhex(record["hash"])
            provided = hashlib.pbkdf2_hmac(
                "sha256", (pin or "").encode("utf-8"), salt, self.PBKDF2_ITERATIONS
            )
            valid = hmac.compare_digest(provided, stored)
        except Exception:
            valid = False

        if valid:
            self._clear_failures(username)
            if self.audit_logger:
                self.audit_logger.log_security_event("PIN_VERIFIED", f"user={username}")
            return {"authenticated": True, "reason": "PIN verified", "locked_out": False}

        remaining = self._record_failure(username)
        if self.audit_logger:
            self.audit_logger.log_security_event(
                "PIN_FAILED", f"user={username} attempts_remaining={remaining}"
            )
        if remaining <= 0:
            return {
                "authenticated": False,
                "reason": f"Invalid PIN. Locked for {self.LOCKOUT_DURATION_MINUTES} minutes.",
                "locked_out": True,
                "retry_after_minutes": self.LOCKOUT_DURATION_MINUTES,
            }
        return {
            "authenticated": False,
            "reason": f"Invalid PIN. {remaining} attempts remaining.",
            "locked_out": False,
            "attempts_remaining": remaining,
        }

    def get_pin_status(self, username: str) -> Dict:
        pins = self._load_pins()
        locked, remaining = self._check_lockout(username)
        return {
            "pin_set": username in pins,
            "locked_out": locked,
            "retry_after_minutes": remaining,
            "created": pins.get(username, {}).get("created"),
        }
