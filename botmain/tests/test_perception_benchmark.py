"""Perception benchmark matching and metric checks."""

from __future__ import annotations

import pytest

from gwbot.perception.benchmark import (
    evaluate_frame,
    match_points,
    summarize,
)


def test_match_points_is_greedy_and_one_to_one() -> None:
    matches = match_points(
        [(0.0, 0.0), (10.0, 0.0)],
        [(0.5, 0.0), (100.0, 0.0), (10.2, 0.0)],
        max_distance=2.0,
    )
    assert len(matches) == 2
    assert {match.label_index for match in matches} == {0, 1}
    assert {match.detection_index for match in matches} == {0, 2}
    assert all(match.distance <= 2.0 for match in matches)


def test_evaluate_frame_reports_recall_precision_and_error() -> None:
    label = {
        "frame": "frame.png",
        "plot_rect": [0, 0, 100, 100],
        "soldiers": [[0.0, 0.0], [10.0, 0.0]],
        "obstacles": [[50.0, 50.0, 20.0]],
        "verified": True,
    }
    detection = {
        "plot_rect": [1, 0, 100, 100],
        "soldiers": [[1.0, 0.0]],
        "obstacles": [[52.0, 50.0, 22.0]],
    }
    row = evaluate_frame(label, detection)
    assert row["soldiers"]["recall"] == pytest.approx(0.5)
    assert row["soldiers"]["precision"] == pytest.approx(1.0)
    assert row["soldiers"]["centre_error_median_px"] == pytest.approx(1.0)
    assert row["obstacles"]["recall"] == pytest.approx(1.0)
    assert row["obstacles"]["radius_error_median_px"] == pytest.approx(2.0)
    assert row["plot_rect_error_px"] == pytest.approx(1.0)


def test_summary_uses_only_verified_frames() -> None:
    verified = {
        "frame": "good.png",
        "verified": True,
        "plot_rect_error_px": 1.0,
        "soldiers": {
            "labels": 2,
            "detections": 2,
            "matched": 2,
            "recall": 1.0,
            "precision": 1.0,
            "centre_error_median_px": 0.5,
            "centre_error_p95_px": 0.8,
        },
        "obstacles": {
            "labels": 1,
            "detections": 1,
            "matched": 1,
            "recall": 1.0,
            "precision": 1.0,
            "radius_error_median_px": 0.5,
            "radius_error_p95_px": 0.5,
        },
    }
    raw = {
        "frame": "raw.png",
        "verified": False,
        "plot_rect_error_px": 50.0,
        "soldiers": {
            "labels": 10,
            "detections": 0,
            "matched": 0,
            "recall": 0.0,
            "precision": 0.0,
            "centre_error_median_px": 0.0,
            "centre_error_p95_px": 0.0,
        },
        "obstacles": {
            "labels": 10,
            "detections": 0,
            "matched": 0,
            "recall": 0.0,
            "precision": 0.0,
            "radius_error_median_px": 0.0,
            "radius_error_p95_px": 0.0,
        },
    }
    summary = summarize([verified, raw])
    assert summary["frames"] == 2
    assert summary["verified_frames"] == 1
    assert summary["soldier_recall"] == pytest.approx(1.0)
    assert summary["plot_rect_error_max_px"] == pytest.approx(1.0)
