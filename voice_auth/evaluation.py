"""Offline accuracy evaluation for an enrolled voice profile.

The product must not claim accuracy it has not measured. This module scores a
folder of *genuine* recordings (the enrolled speaker) and a folder of
*impostor* recordings (other speakers) against a stored profile, then reports
the false-accept rate (FAR), false-reject rate (FRR), and equal-error rate
(EER).

Recordings are scored with the same ECAPA embedder and profile comparison used
at unlock time. Audio quality and liveness gates are reported separately so a
low score can be attributed to the right stage.

Example::

    python main.py evaluate --user david --genuine data/eval/david \
        --impostor data/eval/others --json report.json
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import numpy as np

from voice_auth.embedding_engine import (
    SpeakerEmbedder,
    analyse_quality,
    score_against_profile,
)
from voice_auth.liveness_detector import LivenessDetector

AUDIO_SUFFIXES = {".wav", ".flac", ".ogg", ".mp3", ".m4a"}


@dataclass
class ClipScore:
    path: str
    score: Optional[float]
    liveness: Optional[float]
    quality: Optional[float]
    status: str
    error: str = ""

    def as_dict(self) -> Dict[str, object]:
        return {
            "path": self.path,
            "score": self.score,
            "liveness": self.liveness,
            "quality": self.quality,
            "status": self.status,
            "error": self.error,
        }


@dataclass
class EvaluationReport:
    username: str
    threshold: float
    genuine: List[ClipScore] = field(default_factory=list)
    impostor: List[ClipScore] = field(default_factory=list)

    # ------------------------------------------------------------------
    # Metrics
    # ------------------------------------------------------------------
    @staticmethod
    def _valid(clips: Iterable[ClipScore]) -> List[float]:
        return [clip.score for clip in clips if clip.score is not None]

    def false_reject_rate(self, threshold: float) -> Optional[float]:
        scores = self._valid(self.genuine)
        if not scores:
            return None
        return sum(1 for score in scores if score < threshold) / len(scores)

    def false_accept_rate(self, threshold: float) -> Optional[float]:
        scores = self._valid(self.impostor)
        if not scores:
            return None
        return sum(1 for score in scores if score >= threshold) / len(scores)

    def equal_error_rate(self) -> Optional[Dict[str, float]]:
        genuine = self._valid(self.genuine)
        impostor = self._valid(self.impostor)
        if not genuine or not impostor:
            return None

        candidates = sorted(set(genuine + impostor))
        best: Optional[Dict[str, float]] = None
        for threshold in candidates:
            frr = sum(1 for score in genuine if score < threshold) / len(genuine)
            far = sum(1 for score in impostor if score >= threshold) / len(impostor)
            gap = abs(frr - far)
            if best is None or gap < best["gap"]:
                best = {
                    "threshold": float(threshold),
                    "far": float(far),
                    "frr": float(frr),
                    "gap": float(gap),
                    "eer": float((far + frr) / 2.0),
                }
        return best

    def summary(self) -> Dict[str, object]:
        genuine = self._valid(self.genuine)
        impostor = self._valid(self.impostor)
        eer = self.equal_error_rate()
        return {
            "username": self.username,
            "threshold": self.threshold,
            "genuine_clips": len(self.genuine),
            "impostor_clips": len(self.impostor),
            "genuine_scored": len(genuine),
            "impostor_scored": len(impostor),
            "genuine_mean": float(np.mean(genuine)) if genuine else None,
            "genuine_min": float(np.min(genuine)) if genuine else None,
            "impostor_mean": float(np.mean(impostor)) if impostor else None,
            "impostor_max": float(np.max(impostor)) if impostor else None,
            "far_at_threshold": self.false_accept_rate(self.threshold),
            "frr_at_threshold": self.false_reject_rate(self.threshold),
            "eer": eer,
            "genuine": [clip.as_dict() for clip in self.genuine],
            "impostor": [clip.as_dict() for clip in self.impostor],
        }


def _audio_files(folder: Path) -> List[Path]:
    if not folder.exists():
        return []
    return sorted(
        path
        for path in folder.rglob("*")
        if path.is_file() and path.suffix.lower() in AUDIO_SUFFIXES
    )


def _read_audio(path: Path) -> tuple[np.ndarray, int]:
    import soundfile as sf

    audio, sr = sf.read(str(path), dtype="float32", always_2d=False)
    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    return audio, int(sr)


def _score_clip(
    path: Path,
    embedder: SpeakerEmbedder,
    profile: Dict,
    liveness: LivenessDetector,
) -> ClipScore:
    try:
        audio, sr = _read_audio(path)
    except Exception as exc:  # noqa: BLE001 - reported per clip
        return ClipScore(str(path), None, None, None, "READ_ERROR", str(exc))

    quality = analyse_quality(audio, sr=sr)
    quality_score = float(
        np.clip(
            0.55 * min(quality.voiced_ratio / 0.6, 1.0)
            + 0.25 * min(quality.speech_rms / 0.08, 1.0)
            + 0.20 * (1.0 - min(quality.clipping_ratio / 0.08, 1.0)),
            0.0,
            1.0,
        )
    )
    try:
        liveness_score = float(liveness.compute_liveness_score(audio, sr=sr))
    except Exception:  # noqa: BLE001 - liveness is auxiliary here
        liveness_score = None

    try:
        embedding = embedder.embed(audio, sr=sr)
    except Exception as exc:  # noqa: BLE001 - reported per clip
        return ClipScore(
            str(path), None, liveness_score, quality_score, "EMBED_ERROR", str(exc)
        )

    score, _details = score_against_profile(embedding, profile)
    return ClipScore(str(path), float(score), liveness_score, quality_score, "SCORED")


def evaluate_profile(
    username: str,
    genuine_dir: str | Path,
    impostor_dir: str | Path,
    profile: Optional[Dict] = None,
    default_threshold: float = 0.75,
    max_files: Optional[int] = None,
) -> EvaluationReport:
    """Score genuine and impostor folders against a stored profile."""
    from security.profile_store import ProfileStore

    if profile is None:
        profile = ProfileStore().load(username)

    threshold = float(profile.get("threshold", default_threshold))
    report = EvaluationReport(username=username, threshold=threshold)

    embedder = SpeakerEmbedder.instance(allow_download=False)
    embedder.load()
    liveness = LivenessDetector(sample_rate=16000)

    genuine_files = _audio_files(Path(genuine_dir))
    impostor_files = _audio_files(Path(impostor_dir))
    if max_files is not None:
        genuine_files = genuine_files[:max_files]
        impostor_files = impostor_files[:max_files]

    for path in genuine_files:
        report.genuine.append(_score_clip(path, embedder, profile, liveness))
    for path in impostor_files:
        report.impostor.append(_score_clip(path, embedder, profile, liveness))
    return report


def format_report(report: EvaluationReport) -> str:
    """Human-readable summary for the CLI."""
    summary = report.summary()
    eer = summary["eer"]

    def pct(value: Optional[float]) -> str:
        return "n/a" if value is None else f"{value * 100:.1f}%"

    def num(value: Optional[float]) -> str:
        return "n/a" if value is None else f"{value:.3f}"

    lines = [
        f"Evaluation for '{report.username}'",
        f"Profile threshold: {report.threshold:.3f}",
        f"Genuine clips: {summary['genuine_scored']}/{summary['genuine_clips']} scored"
        f" (mean {num(summary['genuine_mean'])}, min {num(summary['genuine_min'])})",
        f"Impostor clips: {summary['impostor_scored']}/{summary['impostor_clips']} scored"
        f" (mean {num(summary['impostor_mean'])}, max {num(summary['impostor_max'])})",
        f"FAR at threshold: {pct(summary['far_at_threshold'])}",
        f"FRR at threshold: {pct(summary['frr_at_threshold'])}",
    ]
    if eer:
        lines.append(
            f"EER: {pct(eer['eer'])} at threshold {eer['threshold']:.3f} "
            f"(FAR {pct(eer['far'])}, FRR {pct(eer['frr'])})"
        )
    else:
        lines.append("EER: n/a (need at least one genuine and one impostor clip)")

    failed = [
        clip
        for clip in report.genuine + report.impostor
        if clip.status != "SCORED"
    ]
    if failed:
        lines.append(f"Clips that could not be scored: {len(failed)}")
        for clip in failed[:10]:
            lines.append(f"  - {clip.path}: {clip.status} {clip.error}".rstrip())
    return "\n".join(lines)


def report_to_json(report: EvaluationReport) -> str:
    return json.dumps(report.summary(), indent=2, default=float)
