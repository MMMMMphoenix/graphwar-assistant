"""Perception benchmark metrics: matching, recall, precision, centre error.

The perception layer is vendored and must not be rewritten; the acceptance
work is calibration and regression.  This module is the pure metric part of
``scripts/perception_benchmark.py``:

* soldiers are matched greedily to manually corrected pixel centres;
* obstacles are matched greedily by centre distance and also report radius
  error;
* unmatched detections are false positives, unmatched labels are misses;
* plot-rect edge error is reported per frame.

Labels live in capture pixels (the same coordinate system as the screenshot),
so a human can edit them by looking at the image.  Detection output is in
world units and is converted with the frame's plot rect.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .vendor.graphwar_aim import geometry


@dataclass(frozen=True)
class Match:
    label_index: int
    detection_index: int
    distance: float


def match_points(
    labels: list[tuple[float, float]],
    detections: list[tuple[float, float]],
    *,
    max_distance: float,
) -> list[Match]:
    """Greedy nearest matching; each label/detection is used at most once."""
    candidates: list[tuple[float, int, int]] = []
    for label_index, (lx, ly) in enumerate(labels):
        for detection_index, (dx, dy) in enumerate(detections):
            distance = math.hypot(lx - dx, ly - dy)
            if distance <= max_distance:
                candidates.append((distance, label_index, detection_index))
    candidates.sort()
    used_labels: set[int] = set()
    used_detections: set[int] = set()
    matches: list[Match] = []
    for distance, label_index, detection_index in candidates:
        if label_index in used_labels or detection_index in used_detections:
            continue
        used_labels.add(label_index)
        used_detections.add(detection_index)
        matches.append(Match(label_index, detection_index, distance))
    return matches


def _rates(matched: int, label_count: int, detection_count: int) -> dict:
    return {
        "labels": label_count,
        "detections": detection_count,
        "matched": matched,
        "recall": matched / label_count if label_count else 1.0,
        "precision": matched / detection_count if detection_count else 1.0,
    }


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))
    return ordered[index]


def detection_pixels(state, frame_shape: tuple[int, int]) -> dict:
    """PerceivedState -> label-space pixels (soldiers and obstacle discs)."""
    rect = geometry.PlotRect(*state.plot_rect)
    sx, sy = geometry.world_scale_per_pixel(rect)
    units_per_pixel = (sx + sy) / 2.0
    soldiers: list[tuple[float, float]] = [
        (float(soldier.px), float(soldier.py)) for soldier in state.soldiers
    ]
    obstacles: list[tuple[float, float, float]] = []
    for obstacle in state.obstacles:
        px, py = geometry.world_to_pixel(obstacle.x, obstacle.y, rect)
        radius_px = obstacle.r / units_per_pixel if units_per_pixel else 0.0
        obstacles.append((float(px), float(py), float(radius_px)))
    return {
        "soldiers": soldiers,
        "obstacles": obstacles,
        "plot_rect": list(state.plot_rect),
    }


def evaluate_frame(
    label: dict,
    detection: dict,
    *,
    soldier_match_px: float = 20.0,
    obstacle_match_px: float = 40.0,
) -> dict:
    """Compare one corrected label frame with one detection result."""
    labelled_soldiers = [
        (float(item[0]), float(item[1])) for item in label.get("soldiers", [])
    ]
    detected_soldiers = [
        (float(item[0]), float(item[1]))
        for item in detection.get("soldiers", [])
    ]
    soldier_matches = match_points(
        labelled_soldiers,
        detected_soldiers,
        max_distance=soldier_match_px,
    )
    soldier_result = _rates(
        len(soldier_matches), len(labelled_soldiers), len(detected_soldiers)
    )
    distances = [match.distance for match in soldier_matches]
    soldier_result.update(
        {
            "centre_error_median_px": round(_median(distances), 3),
            "centre_error_p95_px": round(_percentile(distances, 0.95), 3),
        }
    )

    labelled_obstacles = [
        (float(item[0]), float(item[1]), float(item[2]))
        for item in label.get("obstacles", [])
    ]
    detected_obstacles = [
        (float(item[0]), float(item[1]), float(item[2]))
        for item in detection.get("obstacles", [])
    ]
    # Match on centres; radius is compared only for matched pairs.
    obstacle_matches = match_points(
        [(item[0], item[1]) for item in labelled_obstacles],
        [(item[0], item[1]) for item in detected_obstacles],
        max_distance=obstacle_match_px,
    )
    obstacle_result = _rates(
        len(obstacle_matches),
        len(labelled_obstacles),
        len(detected_obstacles),
    )
    radius_errors = [
        abs(
            labelled_obstacles[match.label_index][2]
            - detected_obstacles[match.detection_index][2]
        )
        for match in obstacle_matches
    ]
    obstacle_result.update(
        {
            "radius_error_median_px": round(_median(radius_errors), 3),
            "radius_error_p95_px": round(_percentile(radius_errors, 0.95), 3),
        }
    )

    labelled_rect = label.get("plot_rect")
    detected_rect = detection.get("plot_rect")
    rect_error = None
    if labelled_rect and detected_rect and len(labelled_rect) == 4:
        rect_error = max(
            abs(float(a) - float(b))
            for a, b in zip(labelled_rect, detected_rect)
        )

    return {
        "frame": label.get("frame", "?"),
        "verified": bool(label.get("verified", False)),
        "soldiers": soldier_result,
        "obstacles": obstacle_result,
        "plot_rect_error_px": (
            round(float(rect_error), 3) if rect_error is not None else None
        ),
    }


def summarize(rows: list[dict]) -> dict:
    """Aggregate per-frame metrics over verified rows only."""
    verified = [row for row in rows if row["verified"]]
    if not verified:
        return {"frames": 0, "verified_frames": 0}
    soldier_labels = sum(row["soldiers"]["labels"] for row in verified)
    soldier_detections = sum(row["soldiers"]["detections"] for row in verified)
    soldier_matches = sum(row["soldiers"]["matched"] for row in verified)
    obstacle_labels = sum(row["obstacles"]["labels"] for row in verified)
    obstacle_detections = sum(row["obstacles"]["detections"] for row in verified)
    obstacle_matches = sum(row["obstacles"]["matched"] for row in verified)
    centre_medians = [
        row["soldiers"]["centre_error_median_px"] for row in verified
    ]
    centre_p95 = [row["soldiers"]["centre_error_p95_px"] for row in verified]
    rect_errors = [
        row["plot_rect_error_px"]
        for row in verified
        if row["plot_rect_error_px"] is not None
    ]
    return {
        "frames": len(rows),
        "verified_frames": len(verified),
        "soldier_recall": (
            soldier_matches / soldier_labels if soldier_labels else 1.0
        ),
        "soldier_precision": (
            soldier_matches / soldier_detections if soldier_detections else 1.0
        ),
        "soldier_centre_error_median_px": round(_median(centre_medians), 3),
        "soldier_centre_error_p95_px": round(_percentile(centre_p95, 0.95), 3),
        "obstacle_recall": (
            obstacle_matches / obstacle_labels if obstacle_labels else 1.0
        ),
        "obstacle_precision": (
            obstacle_matches / obstacle_detections if obstacle_detections else 1.0
        ),
        "plot_rect_error_max_px": (
            round(max(rect_errors), 3) if rect_errors else None
        ),
        "frames_below_soldier_recall": [
            row["frame"]
            for row in verified
            if row["soldiers"]["recall"] < 1.0
        ],
    }
