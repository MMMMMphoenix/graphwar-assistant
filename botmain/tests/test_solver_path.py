"""Deterministic polyline planner and its abs() formula encoding."""

from __future__ import annotations

import math

import numpy as np

from gwbot.sim import ShotContext, ShotObstacle, ShotTarget
from gwbot.solver import Family, SolveConfig, compile_expression, solve_shots
from gwbot.solver.path import path_candidates

ORIGIN = (400.0, 240.0)
PPU = 15.4


def world_target(dx: float, dy: float = 0.0) -> ShotTarget:
    return ShotTarget(ORIGIN[0] + dx * PPU, ORIGIN[1] - dy * PPU)


def make_context(
    *,
    facing: int = 1,
    targets: tuple[ShotTarget, ...] = (),
    obstacles: tuple[ShotObstacle, ...] = (),
    mask: np.ndarray | None = None,
) -> ShotContext:
    return ShotContext(
        shooter_px=ORIGIN,
        origin_px=ORIGIN,
        facing=facing,
        targets=targets,
        obstacles=obstacles,
        terrain_mask=mask,
    )


def _exact_hits(context: ShotContext, genome) -> tuple[int, ...]:
    from gwbot.solver import GameEvaluator

    evaluation, _trajectory = GameEvaluator(
        context, exact=True
    ).evaluate_with_trajectory(genome)
    return tuple(evaluation.hit_set)


def test_clear_shot_has_a_hitting_path() -> None:
    context = make_context(targets=(world_target(10.0, 0.0),))
    candidates = path_candidates(context)
    assert candidates
    assert any(_exact_hits(context, genome) for genome in candidates)


def test_path_detours_around_a_large_disc() -> None:
    context = make_context(
        targets=(world_target(12.0, 0.0),),
        obstacles=(ShotObstacle(ORIGIN[0] + 6.0 * PPU, ORIGIN[1], 60.0),),
    )
    candidates = path_candidates(context)
    assert candidates
    assert _exact_hits(context, candidates[0]) == (0,)


def test_full_wall_has_no_path() -> None:
    wall = tuple(
        ShotObstacle(ORIGIN[0] + 6.0 * PPU, ORIGIN[1] + offset, 30.0)
        for offset in range(-240, 241, 55)
    )
    context = make_context(
        targets=(world_target(12.0, 0.0),), obstacles=wall
    )
    assert path_candidates(context) == []


def test_path_works_for_the_right_team_facing_left() -> None:
    context = ShotContext(
        shooter_px=(554.0, 240.0),
        origin_px=ORIGIN,
        facing=-1,
        targets=(ShotTarget(323.0, 240.0),),
        obstacles=(ShotObstacle(477.0, 240.0, 60.0),),
    )
    candidates = path_candidates(context)
    assert candidates
    assert _exact_hits(context, candidates[0]) == (0,)


def test_multi_target_path_can_hit_both() -> None:
    context = make_context(
        targets=(world_target(8.0, 3.0), world_target(16.0, -4.0))
    )
    candidates = path_candidates(context)
    assert candidates
    assert any(len(_exact_hits(context, genome)) == 2 for genome in candidates)


def test_emitted_expression_matches_the_polyline_up_to_a_constant() -> None:
    context = make_context(
        targets=(world_target(12.0, 0.0),),
        obstacles=(ShotObstacle(ORIGIN[0] + 6.0 * PPU, ORIGIN[1], 60.0),),
    )
    genome = path_candidates(context)[0]
    expression = genome.expression_at(context.shooter_facing_x)
    function = compile_expression(expression)
    offset = function(context.shooter_facing_x) - genome.evaluate_scalar(0.0)
    for t in np.linspace(0.0, 14.0, 29):
        expected = genome.evaluate_scalar(float(t)) + offset
        assert abs(function(context.shooter_facing_x + float(t)) - expected) < 1e-6


def test_terrain_mask_is_authoritative_for_the_planner() -> None:
    rules = ShotContext(
        shooter_px=ORIGIN, origin_px=ORIGIN, facing=1
    ).rules
    mask = np.zeros(
        (rules.plane_height_px, rules.plane_width_px), dtype=np.uint8
    )
    # Disc of radius 60 px at plane x = centre + 6 units, y = centre.
    centre_x = rules.plane_width_px // 2 + int(round(6.0 * rules.px_per_unit))
    centre_y = rules.plane_height_px // 2
    yy, xx = np.ogrid[: rules.plane_height_px, : rules.plane_width_px]
    mask[(xx - centre_x) ** 2 + (yy - centre_y) ** 2 <= 60**2] = 255
    context = make_context(
        targets=(world_target(12.0, 0.0),), mask=mask
    )
    candidates = path_candidates(context)
    assert candidates
    assert _exact_hits(context, candidates[0]) == (0,)


def test_solve_shots_keeps_working_with_a_deterministic_candidate() -> None:
    context = make_context(
        targets=(world_target(12.0, 0.0),),
        obstacles=(ShotObstacle(ORIGIN[0] + 6.0 * PPU, ORIGIN[1], 60.0),),
    )
    solution = solve_shots(context, SolveConfig(time_budget_s=0.6, top_k=2))
    assert path_candidates(context)
    assert solution.candidates
    assert all(candidate.evaluation.hit_set for candidate in solution.candidates)


def test_extra_seeds_are_accepted_by_the_facade() -> None:
    from gwbot.solver import Genome

    context = make_context(targets=(world_target(10.0, 0.0),))
    solution = solve_shots(
        context,
        SolveConfig(
            time_budget_s=0.3,
            top_k=1,
            seeds=(Genome(Family.SIN, (1.0, 0.5, 0.0)),),
        ),
    )
    assert solution.candidates
    assert solution.candidates[0].evaluation.hit_set


def test_use_path_false_skips_the_planner(monkeypatch) -> None:
    import gwbot.solver.solve as solve_module

    calls: list[object] = []

    def fake_path(context):
        calls.append(context)
        return []

    monkeypatch.setattr(solve_module, "path_candidates", fake_path)
    context = make_context(targets=(world_target(10.0, 0.0),))
    solve_shots(
        context,
        SolveConfig(time_budget_s=0.3, top_k=1, use_path=False),
    )
    assert calls == []
    solve_shots(
        context,
        SolveConfig(time_budget_s=0.3, top_k=1, use_path=True),
    )
    assert len(calls) == 1


def test_restricted_families_disable_the_path_family() -> None:
    """MLP label generation must stay inside its four fixed heads."""
    from gwbot.solver import LEGACY_FAMILIES

    context = make_context(
        targets=(world_target(12.0, 0.0),),
        obstacles=(ShotObstacle(ORIGIN[0] + 6.0 * PPU, ORIGIN[1], 60.0),),
    )
    solution = solve_shots(
        context,
        SolveConfig(time_budget_s=0.4, top_k=2, families=LEGACY_FAMILIES),
    )
    assert all(
        candidate.genome.family is not Family.PATH
        for candidate in solution.candidates
    )
