"""
Configuration for VoxLock.

All runtime settings live in one place and are loaded from
``config/system_config.json``. Unknown keys in the JSON file are ignored so
that newer configuration files do not crash older builds.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any, Dict, Type, TypeVar

T = TypeVar("T")

DEFAULT_CONFIG_PATH = "config/system_config.json"


def _from_dict(cls: Type[T], values: Dict[str, Any] | None) -> T:
    """Build a dataclass from a dict while ignoring unknown keys."""
    if not values:
        return cls()
    allowed = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in values.items() if k in allowed})


@dataclass
class SecurityConfig:
    """Authentication and lockout policy."""

    max_failed_attempts: int = 5
    lockout_duration_minutes: int = 15
    lock_on_max_attempts: bool = True
    require_pin_fallback: bool = True
    # Used only when an enrolled profile has no calibrated threshold.
    default_similarity_threshold: float = 0.80
    liveness_threshold: float = 0.45
    min_audio_seconds: float = 1.5
    max_audio_seconds: float = 7.0


@dataclass
class AudioConfig:
    """Microphone capture settings."""

    sample_rate: int = 16000
    input_device: int | None = None
    record_seconds: float = 5.0
    silence_timeout_seconds: float = 1.2
    min_rms: float = 0.008
    blocksize: int = 1600


@dataclass
class EnrollmentConfig:
    """Voice enrollment settings."""

    samples: int = 5
    min_samples: int = 4
    seconds_per_sample: float = 4.0
    min_intra_similarity: float = 0.70
    threshold_margin: float = 0.12


@dataclass
class BiometricConfig:
    """Which biometrics are active. Only voice is production-ready."""

    enable_voice: bool = True
    # Face and iris modules remain experimental and are not wired into auth.
    enable_face: bool = False
    enable_iris: bool = False


@dataclass
class UIConfig:
    """Desktop UI settings."""

    theme: str = "dark"
    fullscreen: bool = True
    kiosk: bool = True
    hide_taskbar: bool = True
    show_prompt: bool = True
    brand_name: str = "VoxLock"


@dataclass
class NotificationConfig:
    """Optional alerting. Disabled by default; the product is local-first."""

    enable_system: bool = False
    enable_email: bool = False
    enable_sms: bool = False
    alert_on_failure: bool = True
    alert_on_lockout: bool = True


@dataclass
class VoiceConfig:
    """Voice assistant configuration."""

    enabled: bool = False
    microphone_device: int | None = None
    stt_offline_first: bool = True
    stt_online_fallback: bool = True
    voice_responses: bool = True
    require_liveness: bool = True
    max_auth_seconds: float = 7.0


@dataclass
class SystemConfig:
    """Complete application configuration."""

    security: SecurityConfig
    audio: AudioConfig
    enrollment: EnrollmentConfig
    biometric: BiometricConfig
    ui: UIConfig
    notification: NotificationConfig
    voice: VoiceConfig

    @classmethod
    def defaults(cls) -> "SystemConfig":
        return cls(
            security=SecurityConfig(),
            audio=AudioConfig(),
            enrollment=EnrollmentConfig(),
            biometric=BiometricConfig(),
            ui=UIConfig(),
            notification=NotificationConfig(),
            voice=VoiceConfig(),
        )

    @classmethod
    def load_from_file(cls, config_path: str = DEFAULT_CONFIG_PATH) -> "SystemConfig":
        path = Path(config_path)
        if not path.exists():
            return cls.defaults()

        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)

        return cls(
            security=_from_dict(SecurityConfig, data.get("security")),
            audio=_from_dict(AudioConfig, data.get("audio")),
            enrollment=_from_dict(EnrollmentConfig, data.get("enrollment")),
            biometric=_from_dict(BiometricConfig, data.get("biometric")),
            ui=_from_dict(UIConfig, data.get("ui")),
            notification=_from_dict(NotificationConfig, data.get("notification")),
            voice=_from_dict(VoiceConfig, data.get("voice")),
        )

    def save_to_file(self, config_path: str = DEFAULT_CONFIG_PATH) -> None:
        path = Path(config_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "security": asdict(self.security),
            "audio": asdict(self.audio),
            "enrollment": asdict(self.enrollment),
            "biometric": asdict(self.biometric),
            "ui": asdict(self.ui),
            "notification": asdict(self.notification),
        }
        tmp = path.with_suffix(path.suffix + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        tmp.replace(path)

    def get_active_biometrics(self) -> list[str]:
        active = []
        if self.biometric.enable_voice:
            active.append("voice")
        if self.biometric.enable_face:
            active.append("face (experimental)")
        if self.biometric.enable_iris:
            active.append("iris (experimental)")
        return active
