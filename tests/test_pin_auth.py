"""PIN fallback: hashing, verification, and persistent lockout."""

from __future__ import annotations

from security.pin_auth import PINAuthenticationSystem


def test_pin_round_trip(workdir):
    auth = PINAuthenticationSystem()
    assert auth.set_user_pin("alice", "123456")
    assert auth.has_pin("alice")

    result = auth.verify_pin("alice", "123456")
    assert result["authenticated"] is True
    assert result["locked_out"] is False


def test_wrong_pin_reports_remaining_attempts(workdir):
    auth = PINAuthenticationSystem()
    auth.set_user_pin("alice", "123456")

    result = auth.verify_pin("alice", "000000")
    assert result["authenticated"] is False
    assert result["attempts_remaining"] == auth.MAX_ATTEMPTS - 1


def test_pin_format_is_validated(workdir):
    auth = PINAuthenticationSystem()
    assert not auth.set_user_pin("alice", "12345")
    assert not auth.set_user_pin("alice", "abcdef")
    assert not auth.set_user_pin("alice", "1" * 13)
    assert not auth.has_pin("alice")


def test_lockout_persists_across_instances(workdir):
    first = PINAuthenticationSystem()
    first.set_user_pin("alice", "123456")

    for _ in range(first.MAX_ATTEMPTS):
        result = first.verify_pin("alice", "000000")
    assert result["locked_out"] is True

    second = PINAuthenticationSystem()
    blocked = second.verify_pin("alice", "123456")
    assert blocked["authenticated"] is False
    assert blocked["locked_out"] is True
    assert blocked["retry_after_minutes"] >= 1


def test_success_clears_failures(workdir):
    auth = PINAuthenticationSystem()
    auth.set_user_pin("alice", "123456")
    auth.verify_pin("alice", "000000")
    auth.verify_pin("alice", "000000")

    assert auth.verify_pin("alice", "123456")["authenticated"] is True

    status = auth.get_pin_status("alice")
    assert status["pin_set"] is True
    assert status["locked_out"] is False


def test_remove_pin(workdir):
    auth = PINAuthenticationSystem()
    auth.set_user_pin("alice", "123456")
    assert auth.remove_user_pin("alice") is True
    assert auth.has_pin("alice") is False
    assert auth.verify_pin("alice", "123456")["authenticated"] is False


def test_pin_hash_is_salted_and_not_plaintext(workdir):
    auth = PINAuthenticationSystem()
    auth.set_user_pin("alice", "123456")
    raw = (workdir / "security" / "credentials" / ".pin_hashes").read_text(encoding="utf-8")
    assert "123456" not in raw
    assert '"salt"' in raw and '"hash"' in raw
