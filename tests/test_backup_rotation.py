"""Backup, restore, and master-key rotation."""

from __future__ import annotations

import pytest

from security.audit_logger import AuditLogger
from security.backup import BackupError, backup_info, create_backup, restore_backup
from security.encryption import EncryptionManager
from security.key_rotation import RotationError, rotate_master_key
from security.profile_store import ProfileStore

PROFILE = {
    "embeddings": [[0.1, 0.2, 0.3]],
    "centroid": [0.1, 0.2, 0.3],
    "threshold": 0.8,
    "engine": "test",
}


def _seed(workdir):
    store = ProfileStore()
    store.save("alice", PROFILE)
    AuditLogger().log_authentication_attempt(
        "alice",
        {
            "authenticated": True,
            "similarity_score": 0.91,
            "liveness_score": 0.8,
            "confidence": 0.9,
            "threshold": 0.8,
        },
    )
    return store


def test_backup_and_restore_round_trip(workdir):
    store = _seed(workdir)
    path = create_backup(workdir / "backup.svlbak", "correct horse battery", root=workdir)
    assert path.exists()

    store.delete("alice")
    assert not store.exists("alice")

    restored = restore_backup(path, "correct horse battery", root=workdir)
    assert "security/credentials/alice.enc" in restored
    profile = ProfileStore().load("alice")
    assert profile["threshold"] == 0.8
    entries = AuditLogger().read_logs()
    assert entries and entries[-1]["username"] == "alice"


def test_backup_requires_existing_profiles(workdir):
    with pytest.raises(BackupError):
        create_backup(workdir / "empty.svlbak", "long enough pass", root=workdir)


def test_wrong_passphrase_is_rejected(workdir):
    _seed(workdir)
    path = create_backup(workdir / "backup.svlbak", "correct horse battery", root=workdir)
    with pytest.raises(BackupError):
        restore_backup(path, "wrong passphrase", root=workdir, force=True)


def test_restore_refuses_to_overwrite_without_force(workdir):
    _seed(workdir)
    path = create_backup(workdir / "backup.svlbak", "correct horse battery", root=workdir)
    with pytest.raises(BackupError):
        restore_backup(path, "correct horse battery", root=workdir)


def test_backup_info(workdir):
    _seed(workdir)
    path = create_backup(workdir / "backup.svlbak", "correct horse battery", root=workdir)
    info = backup_info(path, "correct horse battery")
    assert "security/credentials/alice.enc" in info["files"]
    assert info["created_at"]


def test_key_rotation_reencrypts_profiles_and_audit(workdir):
    _seed(workdir)
    old = EncryptionManager()
    old_profile = (workdir / "security" / "credentials" / "alice.enc").read_bytes()

    result = rotate_master_key(root=workdir)
    assert result["rotated_files"]

    new = EncryptionManager()
    assert ProfileStore().load("alice")["threshold"] == 0.8
    assert AuditLogger().read_logs()

    new_profile = (workdir / "security" / "credentials" / "alice.enc").read_bytes()
    assert new_profile != old_profile
    with pytest.raises(RuntimeError):
        old.decrypt_data(new_profile)
    with pytest.raises(RuntimeError):
        new.decrypt_data(old_profile)


def test_key_rotation_without_key_fails(workdir):
    with pytest.raises(RotationError):
        rotate_master_key(root=workdir)
