"""Encrypted profile persistence."""

from __future__ import annotations

import json

import pytest

from security.profile_store import ProfileError, ProfileStore, validate_username


def _profile() -> dict:
    return {
        "schema_version": 2,
        "engine": "test-engine",
        "embedding_dim": 3,
        "embeddings": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
        "centroid": [0.7, 0.7, 0.0],
        "threshold": 0.8,
        "num_samples": 2,
    }


def test_save_and_load(workdir):
    store = ProfileStore()
    path = store.save("alice", _profile())
    assert path.exists()
    assert store.exists("alice")

    loaded = store.load("alice")
    assert loaded["username"] == "alice"
    assert loaded["embeddings"] == _profile()["embeddings"]
    assert loaded["threshold"] == 0.8
    assert "updated_at" in loaded


def test_profile_file_is_encrypted(workdir):
    store = ProfileStore()
    path = store.save("alice", _profile())
    raw = path.read_bytes()
    assert b"embeddings" not in raw
    assert b"alice" not in raw


def test_missing_profile_raises(workdir):
    store = ProfileStore()
    with pytest.raises(ProfileError):
        store.load("nobody")


def test_tampered_profile_raises(workdir):
    store = ProfileStore()
    path = store.save("alice", _profile())
    data = bytearray(path.read_bytes())
    data[-1] ^= 0x01
    path.write_bytes(bytes(data))
    with pytest.raises(ProfileError):
        store.load("alice")


def test_delete_and_list(workdir):
    store = ProfileStore()
    store.save("alice", _profile())
    store.save("bob", _profile())
    assert store.list_users() == ["alice", "bob"]

    assert store.delete("alice") is True
    assert store.delete("alice") is False
    assert store.list_users() == ["bob"]


def test_username_validation():
    assert validate_username("alice") == "alice"
    assert validate_username("alice.smith-1") == "alice.smith-1"
    for invalid in ("", "a" * 65, "alice/bob", "alice bob", "../alice"):
        with pytest.raises(ProfileError):
            validate_username(invalid)


def test_saved_profile_is_valid_json(workdir):
    store = ProfileStore()
    path = store.save("alice", _profile())
    raw = store.encryption.decrypt_data(path.read_bytes())
    parsed = json.loads(raw)
    assert parsed["username"] == "alice"
    assert parsed["schema_version"] == 2
