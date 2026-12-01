"""Failed-attempt tracking and lockout expiry."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from security.lockout_manager import LockoutManager


def test_attempts_and_lockout(workdir):
    manager = LockoutManager(max_attempts=3, lockout_duration_minutes=15)

    assert manager.record_failed_attempt("alice") == 2
    assert manager.is_locked("alice") is False
    assert manager.record_failed_attempt("alice") == 1
    assert manager.record_failed_attempt("alice") == 0
    assert manager.is_locked("alice") is True
    assert manager.get_lockout_time_remaining("alice") > 0


def test_state_persists_across_instances(workdir):
    first = LockoutManager(max_attempts=2, lockout_duration_minutes=15)
    first.record_failed_attempt("alice")
    first.record_failed_attempt("alice")

    second = LockoutManager(max_attempts=2, lockout_duration_minutes=15)
    assert second.is_locked("alice") is True
    assert second.get_failed_attempts("alice") == 2


def test_success_resets_counter(workdir):
    manager = LockoutManager(max_attempts=3, lockout_duration_minutes=15)
    manager.record_failed_attempt("alice")
    manager.record_successful_attempt("alice")
    assert manager.get_failed_attempts("alice") == 0
    assert manager.is_locked("alice") is False


def test_expired_lockout_is_cleared(workdir):
    path = workdir / "security" / "lockout.json"
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    path.write_text(
        json.dumps(
            {
                "alice": {
                    "failed_attempts": 5,
                    "last_attempt": past,
                    "locked_until": past,
                }
            }
        ),
        encoding="utf-8",
    )

    manager = LockoutManager(max_attempts=5, lockout_duration_minutes=15)
    assert manager.is_locked("alice") is False
    assert manager.get_failed_attempts("alice") == 0


def test_corrupt_state_file_does_not_crash(workdir):
    path = workdir / "security" / "lockout.json"
    path.write_text("{not json", encoding="utf-8")
    manager = LockoutManager()
    assert manager.is_locked("alice") is False
    manager.record_failed_attempt("alice")
    assert manager.get_failed_attempts("alice") == 1


def test_clear_user(workdir):
    manager = LockoutManager(max_attempts=3)
    manager.record_failed_attempt("alice")
    manager.clear_user("alice")
    assert manager.get_failed_attempts("alice") == 0
    assert "alice" not in manager.lockout_data
