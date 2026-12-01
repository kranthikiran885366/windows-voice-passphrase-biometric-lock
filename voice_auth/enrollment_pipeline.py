"""
Voice enrollment pipeline.

Records real audio from the microphone, extracts pretrained ECAPA embeddings,
checks that the samples are consistent, calibrates a per-user threshold, and
stores an encrypted profile. Raw audio is not persisted.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Optional

import numpy as np

from config.system_config import SystemConfig
from security.audit_logger import AuditLogger
from security.profile_store import ProfileStore
from voice_auth.audio_capture import AudioCapture, MicrophoneError
from voice_auth.embedding_engine import (
    EMBEDDING_DIM,
    EMBEDDING_VERSION,
    ENGINE_NAME,
    AudioQualityError,
    SpeakerEmbedder,
    analyse_quality,
    calibrate_threshold,
)
from voice_auth.liveness_detector import LivenessDetector

ENROLLMENT_SENTENCES = [
    "The quick brown fox jumps over the lazy dog near the river bank.",
    "Please confirm my identity with the voice security system today.",
    "This is a different sentence used to build my voice profile.",
    "Authentication should work reliably in a quiet room with a good microphone.",
    "My voice is my password and I am the only person who should have access.",
    "The meeting starts at nine thirty in the morning on Tuesday next week.",
]


@dataclass
class EnrollmentResult:
    success: bool
    username: str
    samples_used: int
    threshold: float
    intra_similarity: float
    message: str
    profile_path: Optional[str] = None


def _progress_bar(value: float, width: int = 24) -> str:
    value = float(np.clip(value, 0.0, 1.0))
    filled = int(round(value * width))
    return "[" + "#" * filled + "." * (width - filled) + "]"


class EnrollmentPipeline:
    """Enroll one user from live microphone samples."""

    def __init__(
        self,
        username: str = "authorized_user",
        config: Optional[SystemConfig] = None,
        device: Optional[int] = None,
        allow_download: bool = True,
        debug: bool = False,
    ) -> None:
        self.username = username
        self.config = config or SystemConfig.defaults()
        self.device = device if device is not None else self.config.audio.input_device
        self.allow_download = allow_download
        self.debug = debug

        self.store = ProfileStore()
        self.audit = AuditLogger()
        self.liveness = LivenessDetector(sample_rate=self.config.audio.sample_rate)
        self.embedder = SpeakerEmbedder.instance(allow_download=allow_download)

    # ------------------------------------------------------------------
    # Model / readiness
    # ------------------------------------------------------------------
    def prepare(self) -> None:
        """Load (or download) the pretrained speaker model up front."""
        if not self.embedder.is_downloaded:
            print("[..] Downloading pretrained speaker model (one time, ~85 MB)...")
        self.embedder.load()

    # ------------------------------------------------------------------
    # Pure enrollment from provided audio
    # ------------------------------------------------------------------
    def enroll_samples(self, samples: List[np.ndarray]) -> EnrollmentResult:
        """
        Build a profile from already-captured audio samples.

        This path is used by tests and by the GUI onboarding flow. It performs
        the same quality, liveness, consistency, and calibration checks as the
        microphone flow.
        """
        min_samples = self.config.enrollment.min_samples

        embeddings: list[np.ndarray] = []
        liveness_scores: list[float] = []
        durations: list[float] = []
        rejected: list[str] = []

        for index, sample in enumerate(samples, start=1):
            try:
                quality = analyse_quality(sample, sr=self.config.audio.sample_rate)
                if quality.duration_seconds < self.config.security.min_audio_seconds:
                    rejected.append(f"sample {index}: too short")
                    continue

                liveness = float(
                    self.liveness.compute_liveness_score(
                        sample, sr=self.config.audio.sample_rate
                    )
                )
                if liveness < 0.35:
                    rejected.append(f"sample {index}: liveness check failed")
                    continue

                embedding = self.embedder.embed(sample, sr=self.config.audio.sample_rate)
                embeddings.append(embedding)
                liveness_scores.append(liveness)
                durations.append(quality.duration_seconds)
                if self.debug:
                    print(f"[OK] Sample {index}: liveness={liveness:.2f}")
            except (AudioQualityError, Exception) as exc:
                rejected.append(f"sample {index}: {exc}")

        if len(embeddings) < min_samples:
            message = (
                f"Enrollment failed: {len(embeddings)} usable samples, "
                f"{min_samples} required. " + "; ".join(rejected[:4])
            )
            self.audit.log_security_event(
                "ENROLLMENT_FAILED", f"user={self.username} reason={message}"
            )
            return EnrollmentResult(
                False, self.username, len(embeddings), 0.0, 0.0, message
            )

        threshold, weakest = calibrate_threshold(
            embeddings,
            margin=self.config.enrollment.threshold_margin,
        )
        if weakest < self.config.enrollment.min_intra_similarity:
            message = (
                "Enrollment rejected: the samples do not sound consistent "
                f"(weakest same-speaker similarity {weakest:.2f}, need "
                f"{self.config.enrollment.min_intra_similarity:.2f}). "
                "Record again in the same quiet room, without changing microphone."
            )
            self.audit.log_security_event(
                "ENROLLMENT_INCONSISTENT", f"user={self.username} weakest={weakest:.3f}"
            )
            return EnrollmentResult(
                False, self.username, len(embeddings), 0.0, weakest, message
            )

        centroid = np.mean(np.stack(embeddings), axis=0)
        norm = float(np.linalg.norm(centroid))
        if norm > 0:
            centroid = centroid / norm

        profile: Dict = {
            "schema_version": 2,
            "username": self.username,
            "engine": ENGINE_NAME,
            "embedding_version": EMBEDDING_VERSION,
            "embedding_dim": EMBEDDING_DIM,
            "sample_rate": self.config.audio.sample_rate,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "num_samples": len(embeddings),
            "embeddings": [e.astype(float).tolist() for e in embeddings],
            "centroid": centroid.astype(float).tolist(),
            "threshold": float(threshold),
            "intra_similarity": float(weakest),
            "liveness_mean": float(np.mean(liveness_scores)),
            "duration_mean_seconds": float(np.mean(durations)),
        }

        path = self.store.save(self.username, profile)
        self.audit.log_security_event(
            "ENROLLMENT_COMPLETE",
            f"user={self.username} samples={len(embeddings)} threshold={threshold:.3f}",
        )
        message = (
            f"Enrollment complete: {len(embeddings)} samples, "
            f"threshold {threshold:.2f}, consistency {weakest:.2f}."
        )
        return EnrollmentResult(
            True,
            self.username,
            len(embeddings),
            float(threshold),
            float(weakest),
            message,
            str(path),
        )

    # ------------------------------------------------------------------
    # Interactive microphone enrollment
    # ------------------------------------------------------------------
    def run_enrollment(self) -> EnrollmentResult:
        """Guided CLI enrollment. Returns a structured result."""
        print("\n" + "=" * 66)
        print(f"VOICE ENROLLMENT - {self.username}")
        print("=" * 66)
        print(f"Samples required: {self.config.enrollment.min_samples} "
              f"(of {self.config.enrollment.samples} attempts)")
        print("Use the same microphone and a quiet room for every sample.\n")

        try:
            self.prepare()
        except Exception as exc:
            return EnrollmentResult(
                False, self.username, 0, 0.0, 0.0, f"Speaker model unavailable: {exc}"
            )

        capture = AudioCapture(
            sample_rate=self.config.audio.sample_rate,
            device=self.device,
            blocksize=self.config.audio.blocksize,
            min_rms=self.config.audio.min_rms,
        )

        samples: list[np.ndarray] = []
        attempts = 0
        max_attempts = max(self.config.enrollment.samples, self.config.enrollment.min_samples)

        while len(samples) < self.config.enrollment.min_samples and attempts < max_attempts:
            sentence = ENROLLMENT_SENTENCES[attempts % len(ENROLLMENT_SENTENCES)]
            print(f"\n[{len(samples) + 1}/{self.config.enrollment.min_samples}] Say:")
            print(f'    "{sentence}"')
            input("Press ENTER, then start speaking...")

            remaining = self.config.enrollment.seconds_per_sample
            print("Recording", end="", flush=True)
            last = [0.0]

            def on_level(rms: float, peak: float) -> None:
                # Print a compact live level bar at most 20 times per second.
                now = time.monotonic()
                if now - last[0] < 0.05:
                    return
                last[0] = now
                print("\rRecording " + _progress_bar(min(rms * 8, 1.0)), end="", flush=True)

            try:
                audio = capture.record(
                    max_seconds=remaining,
                    silence_timeout=self.config.audio.silence_timeout_seconds,
                    min_seconds=0.8,
                    level_callback=on_level,
                )
            except MicrophoneError as exc:
                print(f"\n[FAIL] {exc}")
                attempts += 1
                continue
            finally:
                print("\r" + " " * 50 + "\r", end="", flush=True)

            attempts += 1
            try:
                liveness = float(
                    self.liveness.compute_liveness_score(
                        audio, sr=self.config.audio.sample_rate
                    )
                )
                if liveness < 0.35:
                    print(f"[FAIL] Liveness check failed ({liveness:.2f}). Try again.")
                    continue
                self.embedder.embed(audio, sr=self.config.audio.sample_rate)
                samples.append(audio)
                print(f"[OK] Sample captured ({audio.size / self.config.audio.sample_rate:.1f}s, "
                      f"liveness {liveness:.2f})")
            except AudioQualityError as exc:
                print(f"[FAIL] {exc}. Try again.")

        result = self.enroll_samples(samples)
        print("\n" + result.message)
        return result
