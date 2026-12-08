"""Tests for Stage 3 solver upgrades: friendly-safe path, adaptive refine, QD pool."""

from __future__ import annotations

from gwbot.sim import DEFAULT_RULES, ShotContext, ShotObstacle, ShotTarget
from gwbot.solver import (
    Family,
    GameEvaluator,
    Genome,
    SolveConfig,
    coordinate_refine,
    path_candidates,
    solve_shots,
)
from gwbot.solver.pool import CandidatePool
from gwbot.solver.refine import target_repairs


def test_path_avoids_friendly_soldier_on_line_of_sight() -> None:
    """Path planner must route around a teammate sitting between shooter and enemy."""
    ppu = DEFAULT_RULES.px_per_unit
    sx, sy = 150.0, 240.0
    ctx = ShotContext(
        shooter_px=(sx, sy),
        origin_px=(400.0, 240.0),
        facing=1,
        targets=(
            ShotTarget(x=sx + 10.0 * ppu, y=sy, radius_px=7.0, friendly=True),
            ShotTarget(x=sx + 20.0 * ppu, y=sy, radius_px=7.0, friendly=False),
        ),
        obstacles=(),
    )
    paths = path_candidates(ctx)
    assert paths, "expected at least one detour path around teammate"
    exact = GameEvaluator(ctx, exact=True)
    legal_hits = [
        p
        for p in paths
        if (ev := exact.evaluate(p)).hit_set and ev.friendly_hits == 0
    ]
    assert legal_hits, "path planner failed to avoid teammate and hit enemy"


def test_target_repairs_prioritizes_closest_near_miss_enemy() -> None:
    """A curve nearly hitting enemy #3 should repair to enemy #3 first."""
    ppu = DEFAULT_RULES.px_per_unit
    sx, sy = 100.0, 240.0
    ctx = ShotContext(
        shooter_px=(sx, sy),
        origin_px=(400.0, 240.0),
        facing=1,
        targets=(
            ShotTarget(x=sx + 5.0 * ppu, y=sy - 8.0 * ppu, radius_px=7.0, friendly=False),
            ShotTarget(x=sx + 10.0 * ppu, y=sy + 8.0 * ppu, radius_px=7.0, friendly=False),
            ShotTarget(x=sx + 20.0 * ppu, y=sy - 2.0 * ppu, radius_px=7.0, friendly=False),
        ),
        obstacles=(),
    )
    exact = GameEvaluator(ctx, exact=True)
    # Near-miss flat curve at y = 0.08*x (at x=20 -> y=1.6, close to enemy #3 at y=2.0)
    near = Genome(Family.POLY, (0.08,), 1)
    repaired = target_repairs(near, exact.targets, max_targets=1)
    assert len(repaired) == 1
    ev = exact.evaluate(repaired[0])
    assert 2 in ev.hit_set


def test_coordinate_refine_nudges_cubic_near_miss_onto_target() -> None:
    """Degree-aware step sizes should fix a small cubic miss without overshooting."""
    ppu = DEFAULT_RULES.px_per_unit
    sx, sy = 100.0, 240.0
    # True target at dx=16, dy=0 -> 0.0005*x^3 gives y=2.048, target at y=2.55 (0.5 units off)
    ctx = ShotContext(
        shooter_px=(sx, sy),
        origin_px=(400.0, 240.0),
        facing=1,
        targets=(
            ShotTarget(x=sx + 16.0 * ppu, y=sy - 2.55 * ppu, radius_px=7.0, friendly=False),
        ),
        obstacles=(),
    )
    fast = GameEvaluator(ctx, exact=False)
    exact = GameEvaluator(ctx, exact=True)
    near = Genome(Family.POLY, (0.0, 0.0, 0.0005), 3)
    assert not exact.evaluate(near).hit_set
    refined = coordinate_refine(fast, near, rounds=4)
    assert exact.evaluate(refined).hit_set


def test_candidate_pool_preserves_distinct_hit_sets() -> None:
    """Quality-diversity top() must keep distinct hit_sets even if one has higher score."""
    from gwbot.solver.objective import Evaluation

    pool = CandidatePool(shape_tolerance=0.0)
    # Three variants hitting {0} with high score, one hitting {1} with slightly lower score
    for i, slope in enumerate((0.1, 0.2, 0.3)):
        pool.add(
            Genome(Family.POLY, (slope,), 1),
            Evaluation(score=100.0 - i, hit_set=frozenset({0}), friendly_hits=0, complexity=2),
        )
    pool.add(
        Genome(Family.POLY, (-0.2,), 1),
        Evaluation(score=90.0, hit_set=frozenset({1}), friendly_hits=0, complexity=2),
    )
    top2 = pool.top(2)
    hit_sets = {c.evaluation.hit_set for c in top2}
    assert hit_sets == {frozenset({0}), frozenset({1})}


def test_close_enemy_pair_with_obstacle_achieves_double_kill() -> None:
    """Two nearby enemies with a disc blocking the direct parabola must still get a 2-kill."""
    from gwbot.learning.infer import infer_context
    from gwbot.learning.mlp import MLPConfig, init_params

    ppu = DEFAULT_RULES.px_per_unit
    sx, sy = 120.0, 240.0
    # Two close enemies at dx=16, dy=1.5 and dx=19, dy=3.5; obstacle at dx=8, dy=1.0
    ctx = ShotContext(
        shooter_px=(sx, sy),
        origin_px=(400.0, 240.0),
        facing=1,
        targets=(
            ShotTarget(x=sx + 16.0 * ppu, y=sy - 1.5 * ppu, radius_px=7.0, friendly=False),
            ShotTarget(x=sx + 19.0 * ppu, y=sy - 3.5 * ppu, radius_px=7.0, friendly=False),
        ),
        obstacles=(
            ShotObstacle(x=sx + 8.0 * ppu, y=sy - 1.0 * ppu, r=2.0 * ppu),
        ),
    )
    sol = solve_shots(ctx, SolveConfig(time_budget_s=0.4, top_k=3, seed=0))
    assert sol.best is not None
    assert len(sol.best.evaluation.hit_set) == 2

    cfg = MLPConfig()
    params = init_params(cfg)
    recs = infer_context(ctx, params, cfg, top_k=3, ga_fallback=False)
    assert recs and recs[0].kills == 2 and recs[0].friendly == 0


def test_terrain_mask_keeps_translucent_tag_over_obstacle_solid() -> None:
    """A name tag sitting over a black obstacle must not carve a hole in terrain_mask."""
    import cv2
    import numpy as np
    from gwbot.perception.terrain_mask import extract_terrain_mask

    frame = np.full((500, 800, 3), 255, dtype=np.uint8)
    plot_rect = (15, 15, 785, 465)
    origin_px = (400.0, 240.0)
    # Large black obstacle at (300, 220) r=45
    cv2.circle(frame, (300, 220), 45, (0, 0, 0), -1)
    # Translucent grey name tag with green border right on top of the black obstacle
    cv2.rectangle(frame, (280, 210), (325, 226), (175, 175, 175), -1)
    cv2.rectangle(frame, (279, 209), (326, 227), (40, 190, 60), 1)

    mask = extract_terrain_mask(frame, plot_rect, (), origin_px=origin_px)
    plane_left = int(round(origin_px[0] - 385.0))
    plane_top = int(round(origin_px[1] - 225.0))
    # Centre of the tag sitting over the black obstacle must stay SOLID (1)
    assert mask[218 - plane_top, 302 - plane_left] == 1


def test_path_visibility_shortcut_navigates_narrow_multi_bend_maze() -> None:
    """Visibility-shortcut path planner must weave through a tight S-corridor without corner clipping."""
    import cv2
    import numpy as np

    ppu = DEFAULT_RULES.px_per_unit
    plane_h, plane_w = 450, 770
    origin_px = (400.0, 240.0)
    plane_left = origin_px[0] - plane_w / 2.0
    plane_top = origin_px[1] - plane_h / 2.0

    # Build a maze bitmap: upper wall + lower wall leaving a 16 px corridor,
    # followed by a mid-right blocker forcing a second bend down to the enemy.
    mask = np.zeros((plane_h, plane_w), dtype=np.uint8)
    # Upper giant disc blocking top half at x=260
    cv2.circle(mask, (int(260 - plane_left), int(170 - plane_top)), 110, 1, -1)
    # Lower giant disc leaving ~16 px corridor around y=296..312
    cv2.circle(mask, (int(260 - plane_left), int(400 - plane_top)), 96, 1, -1)
    # Second blocker forcing dip down-right to enemy at (600, 380)
    cv2.circle(mask, (int(440 - plane_left), int(250 - plane_top)), 75, 1, -1)

    ctx = ShotContext(
        shooter_px=(140.0, 300.0),
        origin_px=origin_px,
        facing=1,
        targets=(
            ShotTarget(x=600.0, y=380.0, radius_px=7.0, friendly=False),
        ),
        obstacles=(),
        terrain_mask=mask,
    )
    paths = path_candidates(ctx)
    assert paths, "expected visibility-shortcut path through narrow S-corridor"
    exact = GameEvaluator(ctx, exact=True)
    hits = [
        p
        for p in paths
        if (ev := exact.evaluate(p)).hit_set and ev.friendly_hits == 0
    ]
    assert hits, "simplified path clipped obstacle in narrow maze"
