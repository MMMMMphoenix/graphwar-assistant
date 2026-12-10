"""Tests for automatic sprite-facing team grouping and live terrain_mask."""

from __future__ import annotations

from pathlib import Path
import sys

import cv2
import numpy as np
import pytest

from gwbot.perception.state import analyze_image
from gwbot.perception.team_vision import (
    auto_group_team,
    classify_soldier_facing,
    detect_soldier_facings,
)
from gwbot.perception.terrain_mask import extract_terrain_mask

ROOT = Path(__file__).resolve().parents[1]
FRAMES_DIR = ROOT / "data" / "perception_benchmark" / "frames"
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))


class _DummySoldier:
    def __init__(self, index: int, px: float, py: float):
        self.index = index
        self.px = px
        self.py = py


def _draw_synthetic_soldier(
    frame: np.ndarray, cx: int, cy: int, facing: int
) -> None:
    """Draw a minimal right-facing (+1) or left-facing (-1) Graphwar soldier."""
    # Yellow face shifted slightly toward facing direction
    cv2.circle(frame, (cx + facing * 1, cy + 1), 6, (40, 220, 235), -1)
    # Dark beret on the top-back side
    cv2.circle(frame, (cx - facing * 4, cy - 3), 4, (30, 30, 30), -1)


def test_synthetic_sprite_facing_and_auto_team() -> None:
    frame = np.full((500, 800, 3), 255, dtype=np.uint8)
    plot_rect = (15, 15, 785, 465)
    # 3 Team 1 soldiers (facing +1) + 2 Team 2 soldiers (facing -1)
    specs = [
        (0, 100, 200, 1),
        (1, 250, 260, 1),
        (2, 395, 180, 1),  # crosses 385 px midline, still Team 1!
        (3, 520, 220, -1),
        (4, 680, 300, -1),
    ]
    soldiers = []
    for idx, x, y, facing in specs:
        _draw_synthetic_soldier(frame, x, y, facing)
        soldiers.append(_DummySoldier(idx, float(x), float(y)))

    facings = detect_soldier_facings(frame, soldiers)
    for idx, _x, _y, expected in specs:
        assert facings[idx].facing == expected
        assert facings[idx].confidence > 0.5

    result = auto_group_team(frame, plot_rect, soldiers, shooter_index=1)
    assert result.shooter_facing == 1
    assert result.allies == frozenset({0, 2})
    assert result.enemies == frozenset({3, 4})
    assert not result.uncertain

    result_t2 = auto_group_team(frame, plot_rect, soldiers, shooter_index=3)
    assert result_t2.shooter_facing == -1
    assert result_t2.allies == frozenset({4})
    assert result_t2.enemies == frozenset({0, 1, 2})


def test_extract_terrain_mask_removes_axes_and_soldiers() -> None:
    frame = np.full((500, 800, 3), 255, dtype=np.uint8)
    plot_rect = (15, 15, 785, 465)
    origin_px = (400.0, 240.0)
    # Draw 1 px coordinate crosshair axes
    cv2.line(frame, (400, 15), (400, 465), (0, 0, 0), 1)
    cv2.line(frame, (15, 240), (785, 240), (0, 0, 0), 1)
    # Draw one real black obstacle disc at (300, 200) r=35
    cv2.circle(frame, (300, 200), 35, (0, 0, 0), -1)
    # Draw one soldier at (150, 250)
    _draw_synthetic_soldier(frame, 150, 250, 1)
    soldiers = [_DummySoldier(0, 150.0, 250.0)]

    mask = extract_terrain_mask(frame, plot_rect, soldiers, origin_px=origin_px)
    assert mask.shape == (450, 770)
    assert mask.dtype == np.uint8
    # Obstacle centre must be solid (1)
    plane_left = int(round(origin_px[0] - 385.0))
    plane_top = int(round(origin_px[1] - 225.0))
    assert mask[200 - plane_top, 300 - plane_left] == 1
    # Soldier position must be cleared (0)
    assert mask[250 - plane_top, 150 - plane_left] == 0
    # Axis away from obstacle must be cleared (0)
    assert mask[100 - plane_top, 400 - plane_left] == 0
    assert mask[240 - plane_top, 600 - plane_left] == 0


@pytest.mark.skipif(
    not (FRAMES_DIR / "live_check2.png").exists(),
    reason="real benchmark frames not present",
)
def test_real_frames_auto_team_and_terrain_mask() -> None:
    pytest.importorskip("tkinter")
    import overlay as ov

    # live_check2: 6 Team 1 soldiers (idx 0..5, 3 different players!) + 4 Team 2 (idx 6..9)
    state, frame = analyze_image(FRAMES_DIR / "live_check2.png")
    soldiers = ov.reindex_left_to_right(list(state.soldiers))
    ring = ov.detect_active_ring(frame, state.plot_rect, soldiers)
    assert ring is not None
    shooter_idx, _ = ov._nearest_soldier(soldiers, ring)
    auto = auto_group_team(frame, state.plot_rect, soldiers, shooter_idx)
    assert auto.shooter_facing == 1
    assert auto.allies == frozenset({0, 1, 2, 3, 4, 5} - {shooter_idx})
    assert auto.enemies == frozenset({6, 7, 8, 9})
    assert not auto.uncertain

    # seq1-field-test: all 6 soldiers are Team 1 (including idx=5 at x=387.7!)
    state_seq, frame_seq = analyze_image(FRAMES_DIR / "seq1-field-test.png")
    soldiers_seq = ov.reindex_left_to_right(list(state_seq.soldiers))
    facings_seq = detect_soldier_facings(frame_seq, soldiers_seq)
    assert all(f.facing == 1 for f in facings_seq.values())

    # ga_battle1: Team 2 shooter facing -1, auto-detected with ZERO manual team_indices!
    state_ga, frame_ga = analyze_image(FRAMES_DIR / "ga_battle1.png")
    result = ov.analyse_capture(
        state_ga,
        frame_ga,
        team_indices=set(),
        budget_ms=400,
        top_k=3,
        tag_grouping=True,
    )
    assert result.mode == "auto"
    assert result.facing == -1
    assert len(result.allies) == 1
    assert not result.team_uncertain


def test_overlay_ui_helpers_click_toggle_and_formula_point() -> None:
    pytest.importorskip("tkinter")
    import overlay as ov

    assert ov.formula_click_point(None) == ov.FORMULA_CLICK
    assert ov.formula_click_point((15, 15, 785, 465)) == (332, 494)
    assert ov.formula_click_point((25, 20, 795, 470)) == (342, 499)

    text = ov.toggle_soldier_in_team_text("", 3)
    assert text == "3"
    text = ov.toggle_soldier_in_team_text(text, 1)
    assert text == "1,3"
    text = ov.toggle_soldier_in_team_text(text, 3)
    assert text == "1"

    plot_rect = (15, 15, 785, 465)  # 770x450
    detected = ((0, 115.0, 115.0), (1, 400.0, 240.0))
    # 385x225 is exactly 0.5x scale of 770x450: (400-15)*0.5 = 192.5, (240-15)*0.5 = 112.5
    assert ov.hit_test_preview_soldier(193, 113, (385, 225), plot_rect, detected) == 1
    assert ov.hit_test_preview_soldier(50, 50, (385, 225), plot_rect, detected) == 0
    assert ov.hit_test_preview_soldier(350, 200, (385, 225), plot_rect, detected) is None


def test_fire_ready_survives_long_black_formula_text() -> None:
    pytest.importorskip("tkinter")
    import overlay as ov

    # Create a 591x784 client frame with white formula box and yellow Fire button
    frame = np.full((591, 784, 3), 200, dtype=np.uint8)
    plot_rect = (15, 15, 784, 465)
    # Formula box (left+190..445, bottom+21..38) = white background + dense black text
    frame[486:503, 205:460] = 255
    # Fill 40% of the box with black stripes (simulating a long abs() formula!)
    frame[489:500, 210:450:2] = 0
    assert float(frame[486:503, 205:460].mean()) < 200.0  # old heuristic would FAIL!
    # Active Fire button with orange-yellow pixels (BGR: B=30, G=180, R=240)
    frame[520:552, 145:285] = (180, 180, 180)
    frame[528:544, 180:250] = (30, 180, 240)
    assert ov.fire_ready(frame, plot_rect) is True

    # Grayed-out disabled Fire button (not your turn) must return False
    frame[520:552, 145:285] = (170, 170, 170)
    assert ov.fire_ready(frame, plot_rect) is False
