"""
Voice verification pipeline.

Loads the encrypted profile, checks audio quality and liveness, extracts a
pretrained ECAPA embedding, compares it with every enrolled sample, and applies
the per-user calibrated threshold.
"""

from __future__ import annotations

from typing import Callable, Dict, Optional

import numpy as np

from config.system_config import SystemConfig
from security.profile_store import ProfileError, ProfileStore
from voice_auth.audio_capture import AudioCapture, MicrophoneError
from voice_auth.embedding_engine import (
    AudioQualityError,
    SpeakerEmbedder,
    analyse_quality,
    score_against_profile,
)
from voice_auth.liveness_detector import LivenessDetector


class VerificationPipeline:
    """One-user voice verification with calibrated scoring."""

    def __init__(
        self,
        username: str = "authorized_user",
        config: Optional[SystemConfig] = None,
        device: Optional[int] = None,
    ) -> None:
        self.username = username
        self.config = config or SystemConfig.defaults()
        self.device = device if device is not None else self.config.audio.input_device
        self.store = ProfileStore()
        self.liveness = LivenessDetector(sample_rate=self.config.audio.sample_rate)
        self.embedder = SpeakerEmbedder.instance(allow_download=False)

    # ------------------------------------------------------------------
    # Profile helpers
    # ------------------------------------------------------------------
    def has_profile(self) -> bool:
        return self.store.exists(self.username)

    def load_profile(self) -> Dict:
        return self.store.load(self.username)

    def threshold_for(self, profile: Dict) -> float:
        return float(
            profile.get(
                "threshold", self.config.security.default_similarity_threshold
            )
        )

    # ------------------------------------------------------------------
    # Verification
    # ------------------------------------------------------------------
    def verify_audio(self, audio: np.ndarray, sr: Optional[int] = None) -> Dict:
        """Verify an already-recorded clip. Never raises for normal failures."""
        sample_rate = sr or self.config.audio.sample_rate
        base = {
            "authenticated": False,
            "confidence": 0.0,
            "similarity_score": 0.0,
            "liveness_score": 0.0,
            "voice_quality": 0.0,
            "threshold": self.config.security.default_similarity_threshold,
            "reason": "",
            "details": {},
        }

        try:
            profile = self.load_profile()
        except ProfileError as exc:
            base["reason"] = str(exc)
            base["details"] = {"status": "NO_PROFILE"}
            return base

        threshold = self.threshold_for(profile)
        base["threshold"] = threshold

        quality = analyse_quality(audio, sr=sample_rate)
        minimum_seconds = self.config.security.min_audio_seconds
        if quality.duration_seconds < minimum_seconds:
            base["reason"] = (
                f"Recording is too short ({quality.duration_seconds:.1f}s; "
                f"need at least {minimum_seconds:.1f}s)"
            )
            base["voice_quality"] = 0.0
            base["details"] = {"status": "TOO_SHORT", "quality": quality.as_dict()}
            return base
        if quality.peak < 1e-4:
            base["reason"] = "No audio detected"
            base["details"] = {"status": "SILENT", "quality": quality.as_dict()}
            return base
        if quality.clipping_ratio > 0.08:
            base["reason"] = "Audio is clipping; move away from the microphone"
            base["details"] = {"status": "CLIPPING", "quality": quality.as_dict()}
            return base
        if quality.voiced_ratio < 0.10:
            base["reason"] = "No speech detected; speak clearly"
            base["details"] = {"status": "NO_SPEECH", "quality": quality.as_dict()}
            return base

        quality_score = float(
            np.clip(
                0.55 * min(quality.voiced_ratio / 0.6, 1.0)
                + 0.25 * min(quality.speech_rms / 0.08, 1.0)
                + 0.20 * (1.0 - min(quality.clipping_ratio / 0.08, 1.0)),
                0.0,
                1.0,
            )
        )
        base["voice_quality"] = quality_score
        base["details"] = {"quality": quality.as_dict()}

        if quality_score < 0.25:
            base["reason"] = "Audio quality is too low; use a quieter room"
            base["details"]["status"] = "LOW_QUALITY"
            return base

        try:
            liveness_score = float(self.liveness.compute_liveness_score(audio, sr=sample_rate))
        except Exception as exc:
            liveness_score = 0.0
            base["details"]["liveness_error"] = str(exc)

        base["liveness_score"] = liveness_score
        if liveness_score < self.config.security.liveness_threshold:
            base["reason"] = (
                f"Liveness check failed ({liveness_score:.2f} < "
                f"{self.config.security.liveness_threshold:.2f})"
            )
            base["details"]["status"] = "LIVENESS_FAILED"
            return base

        try:
            embedding = self.embedder.embed(audio, sr=sample_rate)
        except AudioQualityError as exc:
            base["reason"] = str(exc)
            base["details"]["status"] = "FEATURE_EXTRACTION_FAILED"
            return base
        except Exception as exc:
            base["reason"] = f"Speaker model error: {exc}"
            base["details"]["status"] = "MODEL_ERROR"
            return base

        similarity, match_details = score_against_profile(embedding, profile)
        confidence = float(np.clip(0.85 * similarity + 0.15 * liveness_score, 0.0, 1.0))
        authenticated = bool(similarity >= threshold)

        base.update(
            {
                "authenticated": authenticated,
                "confidence": confidence,
                "similarity_score": similarity,
                "threshold": threshold,
                "reason": (
                    "Authenticated"
                    if authenticated
                    else (
                        f"Voice does not match (similarity {similarity:.3f}, "
                        f"threshold {threshold:.3f})"
                    )
                ),
                "details": {
                    "status": "AUTHENTICATED" if authenticated else "IDENTITY_MISMATCH",
                    "quality": quality.as_dict(),
                    "match": match_details,
                    "engine": profile.get("engine"),
                },
            }
        )
        return base

    def verify_from_mic(
        self,
        level_callback: Optional[Callable[[float, float], None]] = None,
        stop_event: Optional[threading.Event] = None,
        max_seconds: Optional[float] = None,
    ) -> Dict:
        """Capture from the microphone and verify the recording."""
        try:
            capture = AudioCapture(
                sample_rate=self.config.audio.sample_rate,
                device=self.device,
                blocksize=self.config.audio.blocksize,
                min_rms=self.config.audio.min_rms,
            )
            audio = capture.record(
                max_seconds=max_seconds or self.config.audio.record_seconds,
                silence_timeout=self.config.audio.silence_timeout_seconds,
                min_seconds=0.8,
                level_callback=level_callback,
                stop_event=stop_event,
            )
        except MicrophoneError as exc:
            return {
                "authenticated": False,
                "confidence": 0.0,
                "similarity_score": 0.0,
                "liveness_score": 0.0,
                "voice_quality": 0.0,
                "threshold": self.config.security.default_similarity_threshold,
                "reason": str(exc),
                "details": {"status": "MICROPHONE_ERROR"},
            }

        return self.verify_audio(audio, sr=self.config.audio.sample_rate)
