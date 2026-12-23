"""
Speech-to-Text engine for VoxLock voice assistant.

Uses PocketSphinx for offline speech recognition as the primary engine,
with Google Web Speech as an online fallback when network is available.

All audio is processed in memory. No raw audio is written to disk.
No spoken content is sent to external AI services when using the offline
engine; the online fallback sends audio to Google's speech-to-text service
only when explicitly available and the user has network access.
"""

from __future__ import annotations

import logging
from typing import Optional

import speech_recognition as sr

logger = logging.getLogger("voxlock.stt")


class STTResult:
    """Result of a speech-to-text transcription."""

    def __init__(
        self,
        text: str,
        confidence: float = 0.0,
        engine: str = "unknown",
        success: bool = False,
        error: Optional[str] = None,
    ) -> None:
        self.text = text.strip()
        self.confidence = float(confidence)
        self.engine = engine
        self.success = bool(success)
        self.error = error

    def __bool__(self) -> bool:
        return self.success and bool(self.text)

    def __repr__(self) -> str:
        return (
            f"STTResult(text={self.text!r}, confidence={self.confidence:.2f}, "
            f"engine={self.engine!r}, success={self.success})"
        )


class STTEngine:
    """Speech-to-text engine with offline-first operation."""

    def __init__(
        self,
        sample_rate: int = 16000,
        prefer_offline: bool = True,
        online_fallback: bool = True,
    ) -> None:
        self.sample_rate = sample_rate
        self.prefer_offline = prefer_offline
        self.online_fallback = online_fallback
        self.recognizer = sr.Recognizer()
        self.recognizer.energy_threshold = 300
        self.recognizer.dynamic_energy_threshold = True
        self.recognizer.pause_threshold = 0.8
        self.recognizer.phrase_threshold = 0.3
        self._offline_available = self._check_offline()
        self._online_available = self._check_online()

    def _check_offline(self) -> bool:
        """Check if PocketSphinx offline recognition is available.

        Only importing the package is not enough: the native ``_pocketsphinx``
        DLL may be blocked by Smart App Control or missing. We try a real
        recognition on silence to confirm the native library loads.
        """
        try:
            import pocketsphinx  # noqa: F401
        except ImportError:
            logger.warning("PocketSphinx not installed; offline STT unavailable")
            return False

        # Verify the native DLL loads by attempting recognition on silence.
        # UnknownValueError on silence means the engine works (no speech found).
        try:
            test_audio = sr.AudioData(b"\x00" * 3200, self.sample_rate, 2)
            self.recognizer.recognize_sphinx(test_audio)
        except sr.UnknownValueError:
            # Silence correctly rejected — engine works.
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "PocketSphinx native library unavailable: %s", exc
            )
            return False
        return True

    def _check_online(self) -> bool:
        """Check if the online recognizer is importable (network required at runtime)."""
        try:
            # speech_recognition is already imported; just confirm the method exists
            return hasattr(self.recognizer, "recognize_google")
        except Exception:
            return False

    @property
    def is_available(self) -> bool:
        return self._offline_available or self._online_available

    def transcribe_audio_data(
        self,
        audio_data: sr.AudioData,
        prefer_offline: Optional[bool] = None,
    ) -> STTResult:
        """Transcribe an ``sr.AudioData`` object to text.

        Tries the offline engine first (PocketSphinx), then falls back to
        Google Web Speech if configured and network is available.
        """
        if not self.is_available:
            return STTResult(
                "",
                0.0,
                "none",
                False,
                "No speech recognition engine available",
            )

        use_offline = self._offline_available if prefer_offline is None else prefer_offline

        # Try offline first
        if use_offline and self._offline_available:
            try:
                text = self.recognizer.recognize_sphinx(audio_data)
                return STTResult(text, 0.7, "pocketsphinx", True)
            except sr.UnknownValueError:
                logger.debug("PocketSphinx could not understand audio")
            except sr.RequestError as exc:
                logger.warning("PocketSphinx request error: %s", exc)
            except Exception as exc:  # noqa: BLE001
                logger.warning("PocketSphinx transcription failed: %s", exc)

        # Fall back to online
        if self.online_fallback and self._online_available:
            try:
                text = self.recognizer.recognize_google(audio_data)
                return STTResult(text, 0.8, "google", True)
            except sr.UnknownValueError:
                logger.debug("Google Web Speech could not understand audio")
                return STTResult("", 0.0, "google", False, "Could not understand audio")
            except sr.RequestError as exc:
                logger.warning("Google Web Speech request error: %s", exc)
                return STTResult(
                    "", 0.0, "google", False, f"Service unavailable: {exc}"
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Google transcription failed: %s", exc)

        return STTResult(
            "", 0.0, "none", False, "No engine could transcribe the audio"
        )

    def transcribe_from_microphone(
        self,
        device_index: Optional[int] = None,
        timeout: float = 10.0,
        phrase_time_limit: float = 7.0,
        prefer_offline: Optional[bool] = None,
    ) -> STTResult:
        """Capture audio from the microphone and transcribe it.

        Uses the system microphone via ``speech_recognition`` with VAD-based
        phrase detection. Returns a result whether or not speech was detected.
        """
        if not self.is_available:
            return STTResult(
                "", 0.0, "none", False, "No speech recognition engine available"
            )

        try:
            mic = sr.Microphone(
                device_index=device_index, sample_rate=self.sample_rate
            )
        except Exception as exc:  # noqa: BLE001
            return STTResult(
                "", 0.0, "none", False, f"Microphone unavailable: {exc}"
            )

        try:
            with mic as source:
                self.recognizer.adjust_for_ambient_noise(source, duration=0.5)
                audio = self.recognizer.listen(
                    source,
                    timeout=timeout,
                    phrase_time_limit=phrase_time_limit,
                )
        except sr.WaitTimeoutError:
            return STTResult(
                "", 0.0, "none", False, "No speech detected within timeout"
            )
            return STTResult("", 0.0, "none", False, "No speech detected")
        except Exception as exc:  # noqa: BLE001
            return STTResult(
                "", 0.0, "none", False, f"Microphone capture failed: {exc}"
            )

        return self.transcribe_audio_data(audio, prefer_offline=prefer_offline)
