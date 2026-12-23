"""
Voice-based authentication integration for VoxLock.

Integrates voice authentication with the existing ECAPA verification pipeline,
lockout manager, PIN fallback, and audit logger. Provides spoken error
responses that respect the existing lockout and rate-limiting policies.

Security properties:
- Raw audio is never written to disk or sent to external AI services.
- Voice verification uses the existing local ECAPA-TDNN pipeline.
- Liveness detection is applied (anti-spoofing against recorded audio).
- Lockout state is shared with the PIN fallback path.
- All authentication events are audited.
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

from config.system_config import SystemConfig
from security.audit_logger import AuditLogger
from security.lockout_manager import LockoutManager
from security.pin_auth import PINAuthenticationSystem
from voice_auth.liveness_detector import LivenessDetector
from voice_auth.stt_engine import STTEngine, STTResult
from voice_auth.verification_pipeline import VerificationPipeline

logger = logging.getLogger("voxlock.voice_auth")


class VoiceAuthResult:
    """Result of a voice authentication attempt."""

    def __init__(
        self,
        authenticated: bool,
        confidence: float = 0.0,
        similarity_score: float = 0.0,
        liveness_score: float = 0.0,
        reason: str = "",
        attempts_remaining: int = 0,
        locked_out: bool = False,
    ) -> None:
        self.authenticated = authenticated
        self.confidence = confidence
        self.similarity_score = similarity_score
        self.liveness_score = liveness_score
        self.reason = reason
        self.attempts_remaining = attempts_remaining
        self.locked_out = locked_out


class VoiceAuthenticator:
    """Voice-based authentication using the existing ECAPA pipeline."""

    def __init__(
        self,
        username: str = "authorized_user",
        config: Optional[SystemConfig] = None,
        device: Optional[int] = None,
    ) -> None:
        self.username = username
        self.config = config or SystemConfig.defaults()
        self.device = device
        self.verifier = VerificationPipeline(
            username=username, config=self.config, device=device
        )
        self.lockout = LockoutManager(
            max_attempts=self.config.security.max_failed_attempts,
            lockout_duration_minutes=self.config.security.lockout_duration_minutes,
        )
        self.liveness = LivenessDetector(
            sample_rate=self.config.audio.sample_rate
        )
        self.stt = STTEngine()
        self.audit = AuditLogger()
        self._attempt_count = 0
        self._on_spoken_response: Optional[Callable[[str], None]] = None

    # ------------------------------------------------------------------
    # Callbacks
    # ------------------------------------------------------------------

    def set_spoken_response_callback(
        self, callback: Optional[Callable[[str], None]]
    ) -> None:
        """Register a callback to speak a response string."""
        self._on_spoken_response = callback

    def _speak(self, text: str) -> None:
        if self._on_spoken_response:
            self._on_spoken_response(text)

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------

    def authenticate_from_mic(
        self,
        max_seconds: Optional[float] = None,
        require_liveness: bool = True,
    ) -> VoiceAuthResult:
        """Capture audio from the microphone and authenticate the speaker.

        Steps:
        1. Check lockout state (reject if locked).
        2. Capture audio from microphone.
        3. Verify voice against enrolled ECAPA profile.
        4. Check liveness (anti-spoofing) if required.
        5. Record success/failure in lockout manager and audit log.
        6. Speak appropriate response via callback.
        """
        # Check lockout first
        if self.lockout.is_locked(self.username):
            remaining = self.lockout.get_lockout_time_remaining(self.username)
            minutes = max(1, remaining // 60)
            reason = (
                f"Account locked. Try again in {minutes} minute(s), "
                "or use your Windows password."
            )
            self._speak(
                "Three unsuccessful attempts. Access denied. "
                f"Try again in {minutes} minutes."
            )
            self.audit.log_authentication_attempt(
                self.username,
                {"authenticated": False, "reason": "LOCKED_OUT"},
                {"source": "voice_auth_mic"},
            )
            return VoiceAuthResult(
                authenticated=False,
                reason=reason,
                attempts_remaining=0,
                locked_out=True,
            )

        if not self.verifier.has_profile():
            reason = "No voice profile enrolled. Run setup first."
            self._speak("No voice profile is enrolled. Please run setup first.")
            return VoiceAuthResult(authenticated=False, reason=reason)

        # Capture audio
        try:
            result = self.verifier.verify_from_mic(
                max_seconds=max_seconds
                or self.config.audio.record_seconds,
            )
        except Exception as exc:  # noqa: BLE001
            reason = f"Microphone capture failed: {exc}"
            self._speak("Microphone capture failed. Please try again.")
            return VoiceAuthResult(authenticated=False, reason=reason)

        # Check for microphone errors
        if result.get("details", {}).get("status") == "MICROPHONE_ERROR":
            reason = result.get("reason", "Microphone error")
            self._speak("Microphone error. Please check your device and try again.")
            return VoiceAuthResult(authenticated=False, reason=reason)

        # Check audio quality gates
        status = result.get("details", {}).get("status", "")
        if status in ("TOO_SHORT", "SILENT", "NO_SPEECH", "CLIPPING", "LOW_QUALITY"):
            reason = result.get("reason", "Audio quality issue")
            self._speak(result.get("reason", "Audio quality issue. Please try again."))
            # Quality issues don't count as failed attempts
            return VoiceAuthResult(
                authenticated=False,
                reason=reason,
                attempts_remaining=max(
                    0,
                    self.config.security.max_failed_attempts
                    - self.lockout.get_failed_attempts(self.username),
                ),
            )

        # Liveness check (anti-spoofing)
        if require_liveness:
            liveness_score = float(result.get("liveness_score", 0.0))
            liveness_threshold = self.config.security.liveness_threshold
            if liveness_score < liveness_threshold:
                self.lockout.record_failed_attempt(self.username)
                remaining = self.lockout.get_failed_attempts(self.username)
                max_attempts = self.config.security.max_failed_attempts
                self._attempt_count += 1

                self.audit.log_authentication_attempt(
                    self.username,
                    {
                        "authenticated": False,
                        "reason": "LIVENESS_FAILED",
                        "liveness_score": liveness_score,
                    },
                    {"source": "voice_auth_mic"},
                )

                if self._attempt_count >= 3:
                    self._speak("Three unsuccessful attempts. Access denied.")
                elif self._attempt_count == 2:
                    self._speak(
                        "Your authentication attempt was unsuccessful."
                    )
                else:
                    self._speak("That is incorrect. Please try again.")

                locked = self.lockout.is_locked(self.username)
                return VoiceAuthResult(
                    authenticated=False,
                    reason="Liveness check failed; possible recorded audio.",
                    confidence=0.0,
                    similarity_score=0.0,
                    liveness_score=liveness_score,
                    attempts_remaining=max(0, max_attempts - remaining),
                    locked_out=locked,
                )

        # Voice similarity check
        authenticated = bool(result.get("authenticated", False))
        similarity = float(result.get("similarity_score", 0.0))
        threshold = float(result.get("threshold", 0.0))
        confidence = float(result.get("confidence", 0.0))

        if authenticated:
            self.lockout.record_successful_attempt(self.username)
            self._attempt_count = 0
            self.audit.log_authentication_attempt(
                self.username,
                {
                    "authenticated": True,
                    "confidence": confidence,
                    "similarity_score": similarity,
                },
                {"source": "voice_auth_mic"},
            )
            self._speak("Authentication successful. Voice verified. Access granted.")
            return VoiceAuthResult(
                authenticated=True,
                confidence=confidence,
                similarity_score=similarity,
                liveness_score=float(result.get("liveness_score", 0.0)),
                reason=result.get("reason", "Authenticated"),
                attempts_remaining=self.config.security.max_failed_attempts,
            )

        # Failed authentication
        self.lockout.record_failed_attempt(self.username)
        remaining_attempts = self.lockout.get_failed_attempts(self.username)
        max_attempts = self.config.security.max_failed_attempts
        self._attempt_count += 1

        self.audit.log_authentication_attempt(
            self.username,
            {
                "authenticated": False,
                "reason": result.get("reason", "Voice mismatch"),
                "similarity_score": similarity,
                "threshold": threshold,
            },
            {"source": "voice_auth_mic"},
        )

        if self._attempt_count >= 3:
            self._speak("Three unsuccessful attempts. Access denied.")
        elif self._attempt_count == 2:
            self._speak("Your authentication attempt was unsuccessful.")
        else:
            self._speak("That is incorrect. Please try again.")

        locked = self.lockout.is_locked(self.username)
        return VoiceAuthResult(
            authenticated=False,
            confidence=confidence,
            similarity_score=similarity,
            liveness_score=float(result.get("liveness_score", 0.0)),
            reason=result.get(
                "reason",
                f"Voice does not match (similarity {similarity:.2f}, threshold {threshold:.2f})",
            ),
            attempts_remaining=max(0, max_attempts - remaining_attempts),
            locked_out=locked,
        )

    def reset_attempts(self) -> None:
        """Reset the spoken attempt counter (called on successful auth or reset)."""
        self._attempt_count = 0
