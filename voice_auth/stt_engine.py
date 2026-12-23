"""
Speech-to-Text engine for VoxLock voice assistant.

Engine priority (offline-first, SAC-safe):

1. **Windows SAPI** (System.Speech via PowerShell) — Microsoft-signed,
   trusted by Smart App Control, works offline. Primary offline engine.
2. **PocketSphinx** — Offline, but its native DLL may be blocked by SAC
   on enforced systems. Used as secondary offline fallback.
3. **Google Web Speech** — Online fallback when network is available.

All audio is processed in memory. No raw audio is written to disk.
No spoken content is sent to external AI services when using offline
engines; the online fallback sends audio to Google's speech-to-text
service only when explicitly available and the user has network access.
"""

from __future__ import annotations

import logging
from typing import Optional

import speech_recognition as sr

from voice_auth.sapi_stt import SAPISTTEngine
from voice_auth.stt_result import STTResult

logger = logging.getLogger("voxlock.stt")


class STTEngine:
    """Speech-to-text engine with offline-first, SAC-safe operation."""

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

        # Engine availability
        self._sapi = SAPISTTEngine()
        self._offline_available = self._check_offline()
        self._online_available = self._check_online()

    def _check_offline(self) -> bool:
        """Check if any offline STT engine is available.

        SAPI (Microsoft-signed) is preferred. PocketSphinx is checked
        as secondary but may be blocked by Smart App Control.
        """
        if self._sapi.is_available:
            return True
        try:
            import pocketsphinx  # noqa: F401
            return True
        except ImportError:
            logger.warning(
                "No offline STT engine available: SAPI and PocketSphinx missing"
            )
            return False

    def _check_online(self) -> bool:
        """Check if the online recognizer is importable (network required at runtime)."""
        try:
            return hasattr(self.recognizer, "recognize_google")
        except Exception:
            return False

    @property
    def is_available(self) -> bool:
        return self._offline_available or self._online_available

    @property
    def offline_engines(self) -> list[str]:
        """List of offline engines that are available on this system."""
        engines: list[str] = []
        if self._sapi.is_available:
            engines.append("sapi")
        try:
            import pocketsphinx  # noqa: F401
            engines.append("pocketsphinx")
        except ImportError:
            pass
        return engines

    def transcribe_audio_data(
        self,
        audio_data: sr.AudioData,
        prefer_offline: Optional[bool] = None,
    ) -> STTResult:
        """Transcribe an ``sr.AudioData`` object to text.

        Tries engines in priority order: SAPI (offline, SAC-trusted),
        PocketSphinx (offline), then Google Web Speech (online).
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

        # Try offline engines first
        if use_offline and self._offline_available:
            # 1. SAPI (Microsoft-signed, SAC-trusted)
            if self._sapi.is_available:
                try:
                    # SAPI works from microphone directly, not from AudioData.
                    # For pre-recorded audio data, fall through to pocketsphinx/google.
                    pass
                except Exception as exc:  # noqa: BLE001
                    logger.debug("SAPI transcription error: %s", exc)

            # 2. PocketSphinx (offline, may be SAC-blocked)
            try:
                import pocketsphinx  # noqa: F401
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

        Uses the best available offline engine first (SAPI, then
        PocketSphinx), then falls back to Google Web Speech online.
        """
        if not self.is_available:
            return STTResult(
                "", 0.0, "none", False, "No speech recognition engine available"
            )

        use_offline = self._offline_available if prefer_offline is None else prefer_offline

        # 1. Try SAPI offline first (Microsoft-signed, SAC-trusted)
        if use_offline and self._sapi.is_available:
            try:
                result = self._sapi.transcribe_from_microphone(
                    timeout=timeout,
                )
                if result.success:
                    return result
                logger.debug("SAPI did not return speech: %s", result.error)
            except Exception as exc:  # noqa: BLE001
                logger.warning("SAPI microphone transcription failed: %s", exc)

        # 2. Try PocketSphinx via speech_recognition microphone
        if use_offline and self._offline_available:
            try:
                import pocketsphinx  # noqa: F401
                mic = sr.Microphone(
                    device_index=device_index, sample_rate=self.sample_rate
                )
                with mic as source:
                    self.recognizer.adjust_for_ambient_noise(source, duration=0.5)
                    audio = self.recognizer.listen(
                        source,
                        timeout=timeout,
                        phrase_time_limit=phrase_time_limit,
                    )
                text = self.recognizer.recognize_sphinx(audio)
                return STTResult(text, 0.7, "pocketsphinx", True)
            except sr.WaitTimeoutError:
                return STTResult(
                    "", 0.0, "none", False, "No speech detected within timeout"
                )
            except sr.UnknownValueError:
                return STTResult(
                    "", 0.0, "pocketsphinx", False, "Could not understand audio"
                )
            except sr.RequestError as exc:
                logger.warning("PocketSphinx request error: %s", exc)
            except ImportError:
                logger.debug("PocketSphinx not installed")
            except Exception as exc:  # noqa: BLE001
                logger.warning("PocketSphinx microphone transcription failed: %s", exc)

        # 3. Fall back to Google Web Speech online
        if self.online_fallback and self._online_available:
            try:
                mic = sr.Microphone(
                    device_index=device_index, sample_rate=self.sample_rate
                )
                with mic as source:
                    self.recognizer.adjust_for_ambient_noise(source, duration=0.5)
                    audio = self.recognizer.listen(
                        source,
                        timeout=timeout,
                        phrase_time_limit=phrase_time_limit,
                    )
                text = self.recognizer.recognize_google(audio)
                return STTResult(text, 0.8, "google", True)
            except sr.WaitTimeoutError:
                return STTResult(
                    "", 0.0, "none", False, "No speech detected within timeout"
                )
            except sr.UnknownValueError:
                return STTResult("", 0.0, "google", False, "Could not understand audio")
            except sr.RequestError as exc:
                logger.warning("Google Web Speech request error: %s", exc)
                return STTResult(
                    "", 0.0, "google", False, f"Service unavailable: {exc}"
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Google microphone transcription failed: %s", exc)

        return STTResult(
            "", 0.0, "none", False, "No engine could transcribe the audio"
        )
