"""
Real microphone capture for enrollment and authentication.

Uses PortAudio through ``sounddevice``. Recording is bounded by a maximum
duration and stops early after a configurable period of silence once speech
has started. The raw float32 samples are returned; nothing is written to disk.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, List, Optional

import numpy as np

try:  # Imported lazily by callers that need audio, so CLI commands still work
    import sounddevice as sd
except Exception as exc:  # pragma: no cover - depends on host audio stack
    sd = None
    _SOUNDDEVICE_ERROR = exc
else:
    _SOUNDDEVICE_ERROR = None


class MicrophoneError(RuntimeError):
    """Raised when no usable input device is available."""


@dataclass
class InputDevice:
    index: int
    name: str
    channels: int
    default_samplerate: float
    is_default: bool = False


def list_input_devices() -> List[InputDevice]:
    """Return available microphone devices. Never raises."""
    if sd is None:
        raise MicrophoneError(f"sounddevice is not available: {_SOUNDDEVICE_ERROR}")

    try:
        default_index = sd.default.device[0]
    except Exception:
        default_index = -1

    devices: List[InputDevice] = []
    for index, info in enumerate(sd.query_devices()):
        if int(info.get("max_input_channels", 0)) < 1:
            continue
        devices.append(
            InputDevice(
                index=index,
                name=str(info.get("name", f"Device {index}")),
                channels=int(info.get("max_input_channels", 1)),
                default_samplerate=float(info.get("default_samplerate", 48000)),
                is_default=(index == default_index),
            )
        )
    return devices


class AudioCapture:
    """Synchronous, cancellable microphone recorder."""

    def __init__(
        self,
        sample_rate: int = 16000,
        device: Optional[int] = None,
        channels: int = 1,
        blocksize: int = 1600,
        min_rms: float = 0.008,
    ) -> None:
        if sd is None:
            raise MicrophoneError(f"sounddevice is not available: {_SOUNDDEVICE_ERROR}")
        self.sample_rate = int(sample_rate)
        self.device = device
        self.channels = max(1, int(channels))
        self.blocksize = max(256, int(blocksize))
        self.min_rms = float(min_rms)

    # ------------------------------------------------------------------
    # Device helpers
    # ------------------------------------------------------------------
    def resolve_device(self) -> int:
        """Pick an explicit device or the system default input."""
        if self.device is not None:
            try:
                info = sd.query_devices(self.device, "input")
            except Exception as exc:
                raise MicrophoneError(f"Input device {self.device} is unavailable: {exc}")
            if int(info.get("max_input_channels", 0)) < 1:
                raise MicrophoneError(f"Device {self.device} has no input channels")
            return int(self.device)

        try:
            default = sd.default.device[0]
            info = sd.query_devices(default, "input")
            if int(info.get("max_input_channels", 0)) < 1:
                raise MicrophoneError("Default audio device has no input channels")
            return int(default)
        except MicrophoneError:
            raise
        except Exception as exc:
            raise MicrophoneError(f"No microphone is available: {exc}")

    def _open_stream(self, device: int):
        """Open at 16 kHz when supported, otherwise fall back to native rate."""
        common = dict(
            device=device,
            channels=self.channels,
            dtype="float32",
            blocksize=self.blocksize,
        )
        try:
            sd.check_input_settings(
                device=device,
                channels=self.channels,
                samplerate=self.sample_rate,
                dtype="float32",
            )
            return sd.InputStream(samplerate=self.sample_rate, **common), self.sample_rate
        except Exception:
            info = sd.query_devices(device, "input")
            native = int(round(float(info.get("default_samplerate", 48000))))
            return sd.InputStream(samplerate=native, **common), native

    # ------------------------------------------------------------------
    # Recording
    # ------------------------------------------------------------------
    def record(
        self,
        max_seconds: float = 5.0,
        silence_timeout: float = 1.2,
        min_seconds: float = 0.8,
        level_callback: Optional[Callable[[float, float], None]] = None,
        stop_event: Optional[threading.Event] = None,
        speech_threshold: Optional[float] = None,
    ) -> np.ndarray:
        """
        Record from the microphone.

        Recording begins immediately. Once the signal crosses the speech
        threshold, it continues until ``silence_timeout`` seconds of quiet or
        ``max_seconds`` total. Returns mono float32 samples at ``sample_rate``.
        """
        if max_seconds <= 0:
            raise ValueError("max_seconds must be positive")

        device = self.resolve_device()
        native_rate = self.sample_rate
        frames: List[np.ndarray] = []
        speech_started = False
        last_voice_at = 0.0
        started_at = time.monotonic()
        threshold = self.min_rms if speech_threshold is None else float(speech_threshold)

        stream, native_rate = self._open_stream(device)
        try:
            with stream:
                while True:
                    if stop_event is not None and stop_event.is_set():
                        break

                    now = time.monotonic()
                    if now - started_at >= max_seconds:
                        break

                    block, overflowed = stream.read(self.blocksize)
                    if block is None or len(block) == 0:
                        continue

                    mono = block[:, 0] if block.ndim > 1 else block
                    mono = np.asarray(mono, dtype=np.float32).copy()
                    frames.append(mono)

                    rms = float(np.sqrt(np.mean(np.square(mono)) + 1e-12))
                    peak = float(np.max(np.abs(mono))) if mono.size else 0.0
                    if level_callback is not None:
                        try:
                            level_callback(rms, peak)
                        except Exception:
                            pass

                    if rms >= threshold:
                        speech_started = True
                        last_voice_at = now
                    elif (
                        speech_started
                        and now - started_at >= min_seconds
                        and now - last_voice_at >= silence_timeout
                    ):
                        break
        except Exception as exc:
            raise MicrophoneError(f"Microphone capture failed: {exc}")

        if not frames:
            raise MicrophoneError("No audio was captured")

        audio = np.concatenate(frames).astype(np.float32, copy=False)

        # Resample to the pipeline rate if PortAudio had to use the native rate.
        if native_rate != self.sample_rate and audio.size:
            audio = _resample(audio, native_rate, self.sample_rate)

        # Remove DC offset without changing the timbre.
        if audio.size:
            audio = audio - float(np.mean(audio))

        return audio.astype(np.float32, copy=False)


def _resample(audio: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """Resample with librosa when the host device cannot run at 16 kHz."""
    import librosa

    return librosa.resample(
        audio.astype(np.float32), orig_sr=src_rate, target_sr=dst_rate
    ).astype(np.float32)


def record_once(
    seconds: float = 4.0,
    sample_rate: int = 16000,
    device: Optional[int] = None,
    level_callback: Optional[Callable[[float, float], None]] = None,
) -> np.ndarray:
    """Small convenience helper used by enrollment and diagnostics."""
    capture = AudioCapture(sample_rate=sample_rate, device=device)
    return capture.record(
        max_seconds=seconds,
        silence_timeout=max(0.6, seconds * 0.25),
        level_callback=level_callback,
    )
