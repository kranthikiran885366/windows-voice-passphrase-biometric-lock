"""Configuration loading, saving, and forward compatibility."""

from __future__ import annotations

import json

from config.system_config import SystemConfig


def test_defaults_are_sane():
    config = SystemConfig.defaults()
    assert config.security.max_failed_attempts >= 3
    assert config.security.default_similarity_threshold == 0.80
    assert config.audio.sample_rate == 16000
    assert config.biometric.enable_voice is True
    assert config.biometric.enable_face is False
    assert config.biometric.enable_iris is False


def test_round_trip(workdir):
    config = SystemConfig.defaults()
    config.security.max_failed_attempts = 7
    config.ui.kiosk = False
    config.enrollment.min_samples = 3

    path = workdir / "config" / "custom.json"
    config.save_to_file(str(path))

    loaded = SystemConfig.load_from_file(str(path))
    assert loaded.security.max_failed_attempts == 7
    assert loaded.ui.kiosk is False
    assert loaded.enrollment.min_samples == 3


def test_unknown_keys_are_ignored(workdir):
    path = workdir / "config" / "future.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "security": {"max_failed_attempts": 4, "future_option": True},
                "brand_new_section": {"anything": 1},
            }
        ),
        encoding="utf-8",
    )

    loaded = SystemConfig.load_from_file(str(path))
    assert loaded.security.max_failed_attempts == 4
    assert loaded.audio.sample_rate == 16000


def test_missing_file_uses_defaults(workdir):
    loaded = SystemConfig.load_from_file(str(workdir / "does-not-exist.json"))
    assert loaded.security.max_failed_attempts == 5


def test_active_biometrics_only_voice_by_default():
    assert SystemConfig.defaults().get_active_biometrics() == ["voice"]
