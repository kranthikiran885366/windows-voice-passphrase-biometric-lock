"""
Speaker embedding engine backed by a real pretrained model.

Primary model: SpeechBrain ECAPA-TDNN trained on VoxCeleb
(``speechbrain/spkrec-ecapa-voxceleb``). It produces 192-dimensional speaker
embeddings that are compared with cosine similarity.

The model is downloaded once, then runs fully offline from
``ai_models/pretrained/spkrec-ecapa-voxceleb``. Run ``python main.py setup`` or
``python main.py download-models`` to prefetch it.

Why this model: ECAPA-TDNN is a standard, published text-independent speaker
verification architecture. Unlike the previous untrained Keras model, it
actually separates speakers.
"""

from __future__ import annotations

import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Tuple

import librosa
import numpy as np
ENGINE_NAME = "speechbrain-ecapa-voxceleb"
EMBEDDING_VERSION = 2
PROJECT_ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent.parent
)
DEFAULT_MODEL_DIR = PROJECT_ROOT / "ai_models" / "pretrained" / "spkrec-ecapa-voxceleb"
MODEL_SOURCE = "speechbrain/spkrec-ecapa-voxceleb"
EMBEDDING_DIM = 192


class AudioQualityError(ValueError):
    """Raised when audio cannot produce a meaningful embedding."""


class ModelNotAvailableError(RuntimeError):
    """Raised when the pretrained model cannot be loaded."""


@dataclass
class AudioQuality:
    duration_seconds: float
    rms: float
    peak: float
    clipping_ratio: float
    voiced_ratio: float
    speech_rms: float

    def as_dict(self) -> Dict[str, float]:
        return {
            "duration_seconds": round(self.duration_seconds, 3),
            "rms": round(self.rms, 5),
            "peak": round(self.peak, 5),
            "clipping_ratio": round(self.clipping_ratio, 5),
            "voiced_ratio": round(self.voiced_ratio, 4),
            "speech_rms": round(self.speech_rms, 5),
        }


def _as_mono(audio: np.ndarray, sr: int, target_sr: int = 16000) -> np.ndarray:
    x = np.asarray(audio, dtype=np.float32)
    if x.ndim > 1:
        x = np.mean(x, axis=1)
    x = np.ascontiguousarray(x.reshape(-1))
    if sr != target_sr and x.size:
        x = librosa.resample(x, orig_sr=sr, target_sr=target_sr).astype(np.float32)
    return x


def trim_silence(audio: np.ndarray, sr: int = 16000, top_db: int = 35) -> np.ndarray:
    x = _as_mono(audio, sr)
    if x.size == 0:
        return x
    trimmed, _ = librosa.effects.trim(x, top_db=top_db)
    return trimmed if trimmed.size else x


def analyse_quality(audio: np.ndarray, sr: int = 16000) -> AudioQuality:
    """Deterministic, cheap quality metrics used to reject unusable clips."""
    x = _as_mono(audio, sr)
    if x.size == 0:
        return AudioQuality(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    duration = x.size / 16000.0
    rms = float(np.sqrt(np.mean(np.square(x)) + 1e-12))
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    clipping_ratio = float(np.mean(np.abs(x) >= 0.985))

    frame_rms = librosa.feature.rms(y=x, frame_length=400, hop_length=160)[0]
    if frame_rms.size:
        noise_floor = float(np.percentile(frame_rms, 15))
        speech_threshold = max(noise_floor * 2.5, rms * 0.35, 0.004)
        speech_frames = frame_rms >= speech_threshold
        voiced_ratio = float(np.mean(speech_frames))
        speech_rms = float(np.mean(frame_rms[speech_frames])) if np.any(speech_frames) else 0.0
    else:
        voiced_ratio = 0.0
        speech_rms = 0.0

    return AudioQuality(duration, rms, peak, clipping_ratio, voiced_ratio, speech_rms)


class SpeakerEmbedder:
    """
    Thread-safe wrapper around the pretrained ECAPA model.

    The model is loaded once per process. Loading takes a few seconds; inference
    on a 3-5 second clip takes roughly 1-3 seconds on a typical CPU.
    """

    _instance: "SpeakerEmbedder | None" = None
    _lock = threading.Lock()

    def __init__(
        self,
        model_dir: str | Path | None = None,
        device: str = "cpu",
        allow_download: bool = False,
    ) -> None:
        self.model_dir = Path(model_dir or DEFAULT_MODEL_DIR)
        self.device = device
        self.allow_download = allow_download
        self._classifier = None
        self._load_lock = threading.Lock()

    # ------------------------------------------------------------------
    # Model lifecycle
    # ------------------------------------------------------------------
    @classmethod
    def instance(
        cls,
        model_dir: str | Path | None = None,
        device: str = "cpu",
        allow_download: bool = False,
    ) -> "SpeakerEmbedder":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls(
                    model_dir=model_dir, device=device, allow_download=allow_download
                )
            elif allow_download:
                # A later caller may need to fetch the model even if an earlier
                # verification-only caller did not.
                cls._instance.allow_download = True
            return cls._instance

    @property
    def is_downloaded(self) -> bool:
        return (self.model_dir / "hyperparams.yaml").exists() and any(
            self.model_dir.glob("*.ckpt")
        )

    def download(self, source: str = MODEL_SOURCE) -> Path:
        """Download the pretrained model into ``model_dir`` (one-time)."""
        from speechbrain.inference.speaker import EncoderClassifier
        from speechbrain.utils.fetching import LocalStrategy

        self.model_dir.mkdir(parents=True, exist_ok=True)
        self._classifier = EncoderClassifier.from_hparams(
            source=source,
            savedir=str(self.model_dir),
            local_strategy=LocalStrategy.COPY,
            run_opts={"device": self.device},
        )
        return self.model_dir

    def load(self):
        """Load the model. Raises ``ModelNotAvailableError`` with a clear fix."""
        if self._classifier is not None:
            return self._classifier

        with self._load_lock:
            if self._classifier is not None:
                return self._classifier

            if not self.is_downloaded and not self.allow_download:
                raise ModelNotAvailableError(
                    "Speaker model is not installed. Run "
                    "`python main.py download-models` once."
                )

            try:
                if not self.is_downloaded:
                    self.download()
                    if self._classifier is not None:
                        return self._classifier

                from speechbrain.inference.speaker import EncoderClassifier
                from speechbrain.utils.fetching import LocalStrategy

                self._classifier = EncoderClassifier.from_hparams(
                    source=str(self.model_dir),
                    savedir=str(self.model_dir),
                    local_strategy=LocalStrategy.COPY,
                    run_opts={"device": self.device},
                )
            except Exception as exc:
                raise ModelNotAvailableError(
                    f"Could not load the speaker model: {exc}. Run "
                    "`python main.py download-models`."
                ) from exc

            return self._classifier

    # ------------------------------------------------------------------
    # Inference
    # ------------------------------------------------------------------
    def embed(self, audio: np.ndarray, sr: int = 16000) -> np.ndarray:
        """
        Return an L2-normalised 192-D speaker embedding.

        Raises ``AudioQualityError`` for silent/clipped/too-short clips and
        ``ModelNotAvailableError`` when the model has not been installed.
        """
        import torch

        x = _as_mono(audio, sr, target_sr=16000)
        if x.size < int(16000 * 0.9):
            raise AudioQualityError("Audio is shorter than 0.9 seconds")

        quality = analyse_quality(x)
        if quality.peak < 1e-4:
            raise AudioQualityError("Audio is silent")
        if quality.clipping_ratio > 0.08:
            raise AudioQualityError("Audio is clipping; move away from the microphone")
        if quality.voiced_ratio < 0.10:
            raise AudioQualityError("No speech detected")

        x = trim_silence(x)
        if x.size < int(16000 * 0.9):
            raise AudioQualityError("Not enough speech after trimming silence")

        # Limit to 8 seconds; ECAPA handles variable length, but longer clips
        # cost more CPU and add little accuracy for a single utterance.
        max_samples = int(16000 * 8)
        if x.size > max_samples:
            start = (x.size - max_samples) // 2
            x = x[start : start + max_samples]

        peak = float(np.max(np.abs(x)))
        if peak > 0:
            x = x / peak

        classifier = self.load()
        with torch.no_grad():
            waveform = torch.from_numpy(x.astype(np.float32)).unsqueeze(0)
            embedding = classifier.encode_batch(waveform)
            embedding = embedding.squeeze().detach().cpu().numpy().astype(np.float32)

        embedding = np.nan_to_num(embedding, nan=0.0, posinf=0.0, neginf=0.0)
        norm = float(np.linalg.norm(embedding))
        if norm < 1e-8:
            raise AudioQualityError("Could not extract a speaker embedding")
        return (embedding / norm).astype(np.float32)


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine similarity mapped to [0, 1] for stable thresholds."""
    a = np.asarray(a, dtype=np.float32).reshape(-1)
    b = np.asarray(b, dtype=np.float32).reshape(-1)
    if a.size == 0 or b.size == 0 or a.size != b.size:
        return 0.0
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom < 1e-8:
        return 0.0
    cosine = float(np.dot(a, b) / denom)
    return float(np.clip((cosine + 1.0) / 2.0, 0.0, 1.0))


def score_against_profile(embedding: np.ndarray, profile: Dict) -> Tuple[float, Dict]:
    """Compare an embedding against enrolled samples and a centroid."""
    stored = profile.get("embeddings") or []
    similarities = [cosine_similarity(embedding, np.asarray(e)) for e in stored]

    centroid = profile.get("centroid") or profile.get("mean_embedding")
    centroid_similarity = (
        cosine_similarity(embedding, np.asarray(centroid)) if centroid is not None else 0.0
    )

    if similarities:
        best = float(max(similarities))
        mean = float(np.mean(similarities))
        score = 0.45 * best + 0.30 * mean + 0.25 * centroid_similarity
    else:
        best = mean = centroid_similarity
        score = centroid_similarity

    return float(np.clip(score, 0.0, 1.0)), {
        "max": round(best, 4),
        "mean": round(mean, 4),
        "centroid": round(centroid_similarity, 4),
        "count": len(similarities),
        "all": [round(s, 4) for s in similarities],
    }


def calibrate_threshold(
    embeddings: list[np.ndarray],
    margin: float = 0.10,
    floor: float = 0.45,
    ceiling: float = 0.85,
) -> Tuple[float, float]:
    """
    Set a per-user threshold from enrollment consistency.

    The threshold sits just below the weakest same-speaker pair. Floor and
    ceiling prevent nonsensical values for tiny or unusually clean enrollments.
    Returns ``(threshold, weakest_intra_similarity)``.
    """
    if len(embeddings) < 2:
        return 0.65, 1.0

    pairwise = [
        cosine_similarity(embeddings[i], embeddings[j])
        for i in range(len(embeddings))
        for j in range(i + 1, len(embeddings))
    ]
    weakest = float(min(pairwise))
    threshold = float(np.clip(weakest - margin, floor, ceiling))
    return threshold, weakest
