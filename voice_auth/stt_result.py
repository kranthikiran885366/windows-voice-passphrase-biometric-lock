"""STTResult dataclass shared by all speech-to-text engines."""

from __future__ import annotations

from typing import Optional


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
