"""Accuracy metric calculations for the evaluation command."""

from __future__ import annotations

from voice_auth.evaluation import ClipScore, EvaluationReport


def _clip(score: float) -> ClipScore:
    return ClipScore("clip.wav", score, 0.8, 0.9, "SCORED")


def test_rates_at_threshold():
    report = EvaluationReport(
        username="alice",
        threshold=0.8,
        genuine=[_clip(0.9), _clip(0.7), _clip(0.85), _clip(0.6)],
        impostor=[_clip(0.5), _clip(0.81), _clip(0.2), _clip(0.79)],
    )
    assert report.false_reject_rate(0.8) == 0.5
    assert report.false_accept_rate(0.8) == 0.25


def test_eer_is_zero_for_separable_scores():
    report = EvaluationReport(
        username="alice",
        threshold=0.8,
        genuine=[_clip(0.9), _clip(0.85)],
        impostor=[_clip(0.4), _clip(0.5)],
    )
    eer = report.equal_error_rate()
    assert eer is not None
    assert eer["eer"] == 0.0
    assert eer["far"] == 0.0
    assert eer["frr"] == 0.0


def test_eer_for_overlapping_scores():
    report = EvaluationReport(
        username="alice",
        threshold=0.5,
        genuine=[_clip(0.9), _clip(0.4)],
        impostor=[_clip(0.6), _clip(0.3)],
    )
    eer = report.equal_error_rate()
    assert eer is not None
    # At a threshold between 0.4 and 0.6: FRR = 0.5, FAR = 0.5.
    assert eer["eer"] == 0.5


def test_missing_clips_are_ignored():
    report = EvaluationReport(
        username="alice",
        threshold=0.8,
        genuine=[_clip(0.9), ClipScore("bad.wav", None, None, None, "READ_ERROR", "bad")],
        impostor=[],
    )
    assert report.false_reject_rate(0.8) == 0.0
    assert report.false_accept_rate(0.8) is None
    assert report.equal_error_rate() is None
    summary = report.summary()
    assert summary["genuine_scored"] == 1
    assert summary["genuine_clips"] == 2
