"""Encryption round-trip and tamper detection."""

from __future__ import annotations

import sys

import pytest

from security.encryption import EncryptionManager


def test_round_trip_string_and_bytes(workdir):
    manager = EncryptionManager()
    for value in ("hello", "unicode: \u00e9\u00e8\u00ea", b"raw-bytes"):
        token = manager.encrypt_data(value)
        assert manager.decrypt_data(token) == (
            value if isinstance(value, str) else value.decode("utf-8")
        )


def test_ciphertext_is_not_plaintext(workdir):
    manager = EncryptionManager()
    token = manager.encrypt_data("secret value")
    assert b"secret value" not in token


def test_tampering_is_rejected(workdir):
    manager = EncryptionManager()
    token = bytearray(manager.encrypt_data("important"))
    token[-5] ^= 0x01
    with pytest.raises(RuntimeError):
        manager.decrypt_data(bytes(token))


def test_associated_data_must_match(workdir):
    manager = EncryptionManager()
    token = manager.encrypt_data("payload", associated_data=b"profile:alice")
    assert manager.decrypt_data(token, associated_data=b"profile:alice") == "payload"
    with pytest.raises(RuntimeError):
        manager.decrypt_data(token, associated_data=b"profile:mallory")


def test_key_survives_restart(workdir):
    first = EncryptionManager()
    token = first.encrypt_data("persisted")
    second = EncryptionManager()
    assert second.decrypt_data(token) == "persisted"
    assert (workdir / "security" / "credentials" / ".master_key").exists()


def test_decryption_has_no_default_ttl(workdir):
    """Profiles must remain readable indefinitely; no implicit expiry."""
    manager = EncryptionManager()
    token = manager.encrypt_data("long-lived")
    assert manager.decrypt_data(token, max_age_seconds=None) == "long-lived"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX mode bits only")
def test_master_key_permissions(workdir):
    manager = EncryptionManager()
    mode = (workdir / "security" / "credentials" / ".master_key").stat().st_mode & 0o777
    assert mode == 0o600
