"""End-to-end first-time user flow: enroll a voice profile, then verify it.

Covers the complete first-time setup path with no pre-existing profile:

1. fresh machine state (no profile, no PIN, no lockout)
2. enrollment from live-style audio samples (SpeechBrain ECAPA embeddings)
3. voice verification: genuine speaker accepted, impostor rejected

Uses synthesized Windows SAPI speech fixtures and the pretrained ECAPA model;
skipped on non-Windows or when the model/speech fixtures are unavailable.
"""

from __future__ import annotations

import numpy as np
import pytest

from config.system_config import SystemConfig
from security.profile_store import ProfileStore
from voice_auth.enrollment_pipeline import EnrollmentPipeline
from voice_auth.verification_pipeline import VerificationPipeline


def _load(path):
    import soundfile as sf

    audio, sample_rate = sf.read(str(path), dtype="float32", always_2d=False)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    return audio, sample_rate


@pytest.mark.end_to_end
def test_end_to_end_first_time_setup(workdir, speech_samples, model_dir):
    """First-time user: enroll from samples, then verify genuine / reject impostor."""
    if not (model_dir / "hyperparams.yaml").exists():
        pytest.skip("Pretrained speaker model is not installed")

    config = SystemConfig.defaults()
    config.enrollment.samples = 4
    config.enrollment.min_samples = 3
    config.enrollment.seconds_per_sample = 4.0

    # Fresh first-time state: no profile exists yet.
    store = ProfileStore()
    assert not store.exists("first_time_user")

    david = speech_samples["david"]
    zira = speech_samples["zira"]

    # --- Step 1: enroll (first-time setup, no pre-existing profile) ---
    enrollment = EnrollmentPipeline(
        "first_time_user", config=config
    ).enroll_samples([_load(p)[0] for p in david[:4]])
    assert enrollment.success, enrollment.message
    assert enrollment.samples_used >= 3
    assert 0.0 < enrollment.threshold <= 1.0
    assert store.exists("first_time_user")

    # --- Step 2: verify genuine speaker (held-out sample) is accepted ---
    genuine_audio, genuine_sr = _load(david[4])
    genuine = VerificationPipeline("first_time_user", config=config).verify_audio(
        genuine_audio, sr=genuine_sr
    )
    assert genuine["authenticated"] is True, genuine["reason"]
    assert genuine["similarity_score"] >= genuine["threshold"]

    # --- Step 3: verify impostor (different speaker) is rejected ---
    impostor_audio, impostor_sr = _load(zira[4])
    impostor = VerificationPipeline("first_time_user", config=config).verify_audio(
        impostor_audio, sr=impostor_sr
    )
    assert impostor["authenticated"] is False, impostor["reason"]
    assert impostor["similarity_score"] < genuine["similarity_score"]
