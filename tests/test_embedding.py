"""Embedding math, quality gates, liveness, and a real speaker end-to-end test.

The end-to-end test uses the pretrained SpeechBrain ECAPA-TDNN model and
Windows SAPI speech fixtures. It is skipped when either is unavailable.
"""

from __future__ import annotations

import numpy as np
import pytest

from config.system_config import SystemConfig
from voice_auth.embedding_engine import (
    AudioQualityError,
    SpeakerEmbedder,
    analyse_quality,
    calibrate_threshold,
    cosine_similarity,
)
from voice_auth.enrollment_pipeline import EnrollmentPipeline
from voice_auth.liveness_detector import LivenessDetector
from voice_auth.verification_pipeline import VerificationPipeline


def test_cosine_similarity_range():
    assert cosine_similarity(np.array([1.0, 0.0]), np.array([1.0, 0.0])) == pytest.approx(1.0)
    assert cosine_similarity(np.array([1.0, 0.0]), np.array([0.0, 1.0])) == pytest.approx(0.5)
    assert cosine_similarity(np.array([1.0, 0.0]), np.array([-1.0, 0.0])) == pytest.approx(0.0)
    assert cosine_similarity(np.zeros(2), np.zeros(2)) == 0.0


def test_calibration_is_clamped():
    identical = [np.array([1.0, 0.0, 0.0]) for _ in range(3)]
    threshold, weakest = calibrate_threshold(identical)
    assert weakest == pytest.approx(1.0)
    assert 0.45 <= threshold <= 0.85


def test_quality_rejects_silence():
    quality = analyse_quality(np.zeros(16000, dtype=np.float32))
    assert quality.peak == 0.0
    assert quality.voiced_ratio == 0.0

    with pytest.raises(AudioQualityError):
        SpeakerEmbedder().embed(np.zeros(16000, dtype=np.float32))


def test_quality_accepts_real_speech(speech_samples):
    import soundfile as sf

    audio, sr = sf.read(str(speech_samples["david"][0]), dtype="float32")
    quality = analyse_quality(audio, sr=sr)
    assert quality.duration_seconds > 1.0
    assert quality.voiced_ratio > 0.1
    assert quality.clipping_ratio < 0.08


def test_liveness_separates_speech_from_silence(speech_samples):
    import soundfile as sf

    detector = LivenessDetector(sample_rate=16000)
    audio, sr = sf.read(str(speech_samples["david"][0]), dtype="float32")
    speech_score = detector.compute_liveness_score(audio, sr=sr)
    silence_score = detector.compute_liveness_score(np.zeros(16000 * 3, dtype=np.float32))

    assert speech_score > 0.45
    assert silence_score < 0.45
    assert speech_score > silence_score


def test_real_enrollment_and_verification(workdir, speech_samples, model_dir):
    if not (model_dir / "hyperparams.yaml").exists():
        pytest.skip("Pretrained speaker model is not installed")

    import soundfile as sf

    def load(path):
        audio, sr = sf.read(str(path), dtype="float32", always_2d=False)
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        return audio, sr

    config = SystemConfig.defaults()
    config.enrollment.samples = 4
    config.enrollment.min_samples = 3
    config.enrollment.seconds_per_sample = 4.0

    david = speech_samples["david"]
    zira = speech_samples["zira"]

    enrollment = EnrollmentPipeline("david", config=config).enroll_samples(
        [load(path)[0] for path in david[:4]]
    )
    assert enrollment.success, enrollment.message
    assert enrollment.samples_used >= 3
    assert 0.0 < enrollment.threshold <= 1.0

    held_out_david = load(david[4])
    genuine = VerificationPipeline("david", config=config).verify_audio(
        held_out_david[0], sr=held_out_david[1]
    )
    assert genuine["authenticated"] is True, genuine["reason"]
    assert genuine["similarity_score"] >= genuine["threshold"]

    impostor_audio = load(zira[4])
    impostor = VerificationPipeline("david", config=config).verify_audio(
        impostor_audio[0], sr=impostor_audio[1]
    )
    assert impostor["authenticated"] is False, impostor["reason"]
    assert impostor["similarity_score"] < genuine["similarity_score"]
