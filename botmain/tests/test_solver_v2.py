"""Tests for the multi-subset solver and its new pieces (plan 5.5-5.8).

Covered here:

* the client-grammar expression parser and the output hard constraints;
* enemy target subsets, including the forward-only and cap behaviour;
* the square-Vandermonde polynomial seed;
* candidate-pool de-duplication by expression and by trajectory shape;
* the ``solve_shots`` facade on small hand-built contexts;
* the synthetic benchmark used by ``scripts/eval_ga.py`` and its metrics.

Numbers are pinned to the calibrated model in ``gwbot.sim.rules`` (770 px = 50
units, 15.4 px/unit, 7 px hit radius).  These tests do not claim agreement with
a live client; they pin the solver's own contracts.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from gwbot.eval import (
    EvalRecord,
    format_summary,
    generate_benchmark,
    summarize,
    world_to_pixel,
)
from gwbot.sim import ShotContext, ShotObstacle, ShotTarget, simulate
from gwbot.solver import (
    CandidatePool,
    Evaluation,
    ExpressionError,
    Family,
    Genome,
    SolveConfig,
    Target,
    compile_expression,
    enemy_subsets,
    evaluate_safely,
    expression_problems,
    genome_problems,
    poly_through,
    solve_shots,
    subset_seeds,
    terrain_clearance_seeds,
)
from gwbot.solver.legality import _facing_range  # noqa: PLC2701 - range contract

ORIGIN = (400.0, 240.0)
PPU = 15.4


def make_context(
    *,
    facing: int = 1,
    shooter: tuple[float, float] = ORIGIN,
    targets: tuple[ShotTarget, ...] = (),
    obstacles: tuple[ShotObstacle, ...] = (),
) -> ShotContext:
    return ShotContext(
        shooter_px=shooter,
        origin_px=ORIGIN,
        facing=facing,
        targets=targets,
        obstacles=obstacles,
    )


def world_target(dx: float, dy: float = 0.0, **kwargs) -> ShotTarget:
    return ShotTarget(ORIGIN[0] + dx * PPU, ORIGIN[1] - dy * PPU, **kwargs)


# --- client grammar -------------------------------------------------------


def test_parser_accepts_the_client_language() -> None:
    assert compile_expression("2*x + 1")(3.0) == pytest.approx(7.0)
    assert compile_expression("2x")(4.0) == pytest.approx(8.0)
    assert compile_expression("2(x + 1)")(3.0) == pytest.approx(8.0)
    assert compile_expression("3sin(x)")(math.pi / 2) == pytest.approx(3.0)
    assert compile_expression("sin(x)cos(x)")(math.pi / 4) == pytest.approx(0.5)
    assert compile_expression("-x^2")(2.0) == pytest.approx(-4.0)
    assert compile_expression("x^2^3")(2.0) == pytest.approx(256.0)
    assert compile_expression("e^0")(0.0) == pytest.approx(1.0)
    assert compile_expression("2pi")(0.0) == pytest.approx(2.0 * math.pi)
    assert compile_expression("abs(x - 1)")(0.0) == pytest.approx(1.0)


@pytest.mark.parametrize(
    "text",
    ["", "2*", "sin x", "x@2", "(x + 1", ")", "x + +", "2..5", "cos"],
)
def test_parser_rejects_malformed_text(text: str) -> None:
    with pytest.raises(ExpressionError):
        compile_expression(text)


def test_evaluate_safely_turns_exceptions_into_nan() -> None:
    assert math.isnan(evaluate_safely(compile_expression("ln(x)"), -1.0))
    assert math.isnan(evaluate_safely(compile_expression("1/x"), 0.0))
    assert evaluate_safely(compile_expression("x + 1"), 2.0) == pytest.approx(3.0)


def test_expression_problems_reports_length_and_parse_errors() -> None:
    assert expression_problems("2 * sin(x + 1)") == []
    assert expression_problems("") == ["empty expression"]
    assert any("characters" in problem for problem in expression_problems("1+" * 200))
    assert any("parser" in problem for problem in expression_problems("2*"))


def test_facing_range_is_the_shooter_to_the_plane_edge() -> None:
    context = make_context(shooter=(400.0 - 10.0 * PPU, 240.0))
    assert _facing_range(context) == pytest.approx((-10.0, 25.0))

    mirrored = make_context(facing=-1, shooter=(400.0 + 10.0 * PPU, 240.0))
    assert _facing_range(mirrored) == pytest.approx((-10.0, 25.0))


def test_genome_problems_accepts_generated_text() -> None:
    context = make_context(targets=(world_target(10.0, 2.0),))
    for genome in (
        Genome(Family.POLY, (0.2,), 1),
        Genome(Family.SIN, (3.0, 0.4, 0.2)),
        Genome(Family.ABS, (2.0, 3.0)),
        Genome(Family.EXP, (2.0, 0.1, 1.0)),
    ):
        assert genome_problems(genome, context) == [], genome.expression()


def test_genome_problems_rejects_a_shooter_past_the_edge() -> None:
    context = make_context(shooter=(400.0 + 25.0 * PPU, 240.0))
    problems = genome_problems(Genome(Family.POLY, (0.1,), 1), context)
    assert problems == ["no firing range in front of the shooter"]


# --- target subsets -------------------------------------------------------


def test_subsets_keep_only_front_enemies() -> None:
    context = make_context(
        targets=(
            world_target(10.0),
            world_target(-6.0),
            world_target(14.0, friendly=True),
        )
    )
    subsets = enemy_subsets(context)
    assert subsets
    assert all(0 in subset.indices for subset in subsets)
    assert all(1 not in subset.indices and 2 not in subset.indices for subset in subsets)


def test_subsets_respect_caps_and_tier_order() -> None:
    context = make_context(
        targets=tuple(world_target(dx, dy) for dx, dy in ((4.0, 1.0), (8.0, -1.0), (12.0, 2.0), (16.0, 0.0)))
    )
    subsets = enemy_subsets(context, max_subsets=6, pair_cap=2, triple_cap=1)
    assert len(subsets) <= 6
    kinds = [subset.kind for subset in subsets]
    assert kinds[0] == "single"
    assert kinds == sorted(kinds, key=["single", "pair", "triple"].index)
    assert kinds.count("pair") <= 2
    assert kinds.count("triple") <= 1


def test_subsets_drop_triples_with_close_x() -> None:
    context = make_context(
        targets=(
            world_target(8.0, 0.0),
            world_target(8.2, 1.0),
            world_target(12.0, 0.5),
        )
    )
    subsets = enemy_subsets(context, max_size=3, max_subsets=10)
    assert not any(subset.kind == "triple" for subset in subsets)


def test_subsets_single_only_when_max_size_is_one() -> None:
    context = make_context(targets=(world_target(6.0), world_target(11.0)))
    subsets = enemy_subsets(context, max_size=1, max_subsets=8)
    assert subsets and all(subset.kind == "single" for subset in subsets)


def test_subsets_empty_without_front_enemies() -> None:
    context = make_context(targets=(world_target(-5.0), world_target(-9.0)))
    assert enemy_subsets(context) == []


# --- polynomial seed ------------------------------------------------------


def test_poly_through_interpolates_two_and_three_targets() -> None:
    two = [Target(dx=5.0, dy=2.0), Target(dx=10.0, dy=1.0)]
    genome = poly_through(two)
    assert genome is not None
    values = genome.evaluate(np.array([5.0, 10.0]))
    assert values == pytest.approx([2.0, 1.0])

    three = [
        Target(dx=4.0, dy=1.0),
        Target(dx=8.0, dy=-2.0),
        Target(dx=13.0, dy=3.0),
    ]
    genome = poly_through(three)
    assert genome is not None and genome.degree == 3
    values = genome.evaluate(np.array([4.0, 8.0, 13.0]))
    assert values == pytest.approx([1.0, -2.0, 3.0])


def test_poly_through_rejects_degenerate_sets() -> None:
    assert poly_through([Target(dx=5.0, dy=1.0)]) is None
    # Two targets at the same x give a singular Vandermonde matrix.
    assert poly_through([Target(dx=7.0, dy=1.0), Target(dx=7.0, dy=3.0)]) is None
    # Friendly targets are not part of the aim subset.
    assert poly_through(
        [Target(dx=5.0, dy=1.0, friendly=True), Target(dx=9.0, dy=2.0)]
    ) is None


def test_subset_seeds_include_the_interpolating_polynomial() -> None:
    targets = [Target(dx=5.0, dy=2.0), Target(dx=10.0, dy=1.0)]
    expressions = [genome.expression() for genome in subset_seeds(targets)]
    through = poly_through(targets)
    assert through is not None
    assert through.expression() in expressions
    assert len(expressions) == len(set(expressions))


# --- candidate pool -------------------------------------------------------


def test_pool_deduplicates_identical_genomes() -> None:
    pool = CandidatePool(shape_tolerance=1.0)
    genome = Genome(Family.POLY, (0.1,), 1)
    pool.add(genome, Evaluation(score=10.0, hit_set=(0,)))
    pool.add(genome, Evaluation(score=20.0, hit_set=(0, 1)))
    assert len(pool) == 1
    assert pool.top(1)[0].evaluation.score == pytest.approx(20.0)


def test_pool_deduplicates_equal_shapes_with_different_keys() -> None:
    flat = Genome(Family.POLY, (0.1,), 1)
    padded = Genome(Family.POLY, (0.1, 0.0), 2)  # same curve, different key
    pool = CandidatePool(shape_tolerance=1.0)
    pool.add(flat, Evaluation(score=10.0))
    pool.add(padded, Evaluation(score=5.0))
    assert len(pool) == 1
    assert pool.top(1)[0].genome.key() == flat.key()

    exact = CandidatePool(shape_tolerance=0.0)
    exact.add(flat, Evaluation(score=10.0))
    exact.add(padded, Evaluation(score=5.0))
    assert len(exact) == 2


def test_pool_keeps_different_shapes_and_ranks_by_score() -> None:
    pool = CandidatePool(shape_tolerance=1.0)
    pool.add(Genome(Family.POLY, (0.1,), 1), Evaluation(score=10.0), subset=(0,))
    pool.add(Genome(Family.POLY, (0.0, 0.1), 2), Evaluation(score=30.0), subset=(0, 1))
    pool.add(Genome(Family.SIN, (4.0, 0.5, 0.0)), Evaluation(score=20.0))
    assert len(pool) == 3
    scores = [candidate.evaluation.score for candidate in pool.top(3)]
    assert scores == sorted(scores, reverse=True)
    assert pool.top(3)[0].subset == (0, 1)


# --- solve_shots facade ---------------------------------------------------


def small_config(**overrides) -> SolveConfig:
    values = dict(
        time_budget_s=30.0,  # generation cap binds, so runs are deterministic
        generations=4,
        population_size=16,
        top_k=3,
        seed=7,
        max_subsets=2,
        exact_candidates=6,
    )
    values.update(overrides)
    return SolveConfig(**values)


def test_solve_shots_hits_a_straight_target() -> None:
    context = make_context(targets=(world_target(10.0),))
    solution = solve_shots(context, small_config(max_subsets=1))

    assert solution.candidates, solution.stop_reason
    best = solution.best
    assert best is not None
    assert best.legal and best.problems == ()
    assert 0 in best.evaluation.hit_set
    assert best.evaluation.friendly_hits == 0
    assert best.trajectory.stop_reason in ("bounds", "obstacle")
    assert compile_expression(best.expression)(0.0) is not None
    assert solution.exact_checked >= 1
    assert solution.runs and solution.runs[0].subset == (0,)

    # The typed text is the world-frame expression for this shooter.
    function = compile_expression(best.expression)
    world_x = 10.0
    assert math.isfinite(evaluate_safely(function, world_x))


def test_terrain_seeds_include_a_cubic_clearance() -> None:
    context = make_context(
        targets=(world_target(10.0),),
        obstacles=(
            ShotObstacle(ORIGIN[0] + 5 * PPU, ORIGIN[1], r=3.0 * PPU),
        ),
    )
    targets = (
        Target(
            dx=10.0,
            dy=0.0,
            radius=7.0 / PPU,
            weight=1.0,
            friendly=False,
        ),
    )
    seeds = terrain_clearance_seeds(targets, context)
    assert any(genome.degree == 3 for genome in seeds)


def test_solve_shots_curves_over_a_blocking_obstacle() -> None:
    context = make_context(
        targets=(world_target(10.0),),
        obstacles=(
            ShotObstacle(ORIGIN[0] + 5 * PPU, ORIGIN[1], r=2.0 * PPU),
        ),
    )
    solution = solve_shots(context, small_config(max_subsets=1))

    best = solution.best
    assert best is not None, solution.stop_reason
    assert 0 in best.evaluation.hit_set
    assert best.evaluation.obstacle_hits == 0
    assert best.evaluation.friendly_hits == 0


def test_solve_shots_is_deterministic_when_the_generation_cap_binds() -> None:
    context = make_context(targets=(world_target(9.0, 1.0),))
    config = small_config(max_subsets=1)
    first = solve_shots(context, config)
    second = solve_shots(context, config)

    assert first.stop_reason == "generations"
    assert first.best is not None and second.best is not None
    assert first.best.expression == second.best.expression
    assert first.evaluations == second.evaluations
    assert first.generations == second.generations


def test_solve_shots_can_hit_a_pair() -> None:
    context = make_context(targets=(world_target(7.0), world_target(14.0)))
    solution = solve_shots(context, small_config(max_subsets=3))
    best = solution.best
    assert best is not None, solution.stop_reason
    assert {0, 1} <= set(best.evaluation.hit_set)
    assert best.evaluation.friendly_hits == 0


def test_solve_shots_never_returns_a_teammate_kill() -> None:
    context = make_context(
        targets=(
            world_target(12.0, 2.0),
            world_target(7.0, 0.0, friendly=True),
        )
    )
    solution = solve_shots(context, small_config(max_subsets=2))
    for candidate in solution.candidates:
        assert candidate.problems == ()
        assert candidate.evaluation.friendly_hits == 0


def test_solve_shots_never_returns_terrain_only_candidates() -> None:
    # A full-height wall at x=5 leaves no legal curve to the target at x=10.
    # The old solver returned zero-hit "legal" candidates here, which the UI
    # displayed as a straight line digging into the wall.
    wall = tuple(
        ShotObstacle(
            ORIGIN[0] + 5 * PPU,
            ORIGIN[1] - dy * PPU,
            r=3.0 * PPU,
        )
        for dy in (-12.0, -6.0, 0.0, 6.0, 12.0)
    )
    context = make_context(
        targets=(world_target(10.0),),
        obstacles=wall,
    )
    solution = solve_shots(context, small_config(max_subsets=1))

    assert solution.candidates == []
    assert solution.stop_reason in {
        "no_hit_candidate",
        "no_legal_candidate",
        "empty_pool",
    }


def test_solve_shots_without_front_enemies_returns_nothing() -> None:
    context = make_context(targets=(world_target(-5.0),))
    solution = solve_shots(context, small_config())
    assert solution.candidates == []
    assert solution.runs == []
    assert solution.stop_reason == "no_targets"


def test_solve_shots_trims_the_plan_for_a_tiny_budget() -> None:
    context = make_context(
        targets=(world_target(6.0), world_target(11.0), world_target(16.0))
    )
    solution = solve_shots(
        context,
        small_config(time_budget_s=0.02, population_size=8, generations=1),
    )
    assert len(solution.runs) == 1


def test_solve_config_validation() -> None:
    with pytest.raises(ValueError):
        SolveConfig(time_budget_s=0.0).validate()
    with pytest.raises(ValueError):
        SolveConfig(population_size=1).validate()
    with pytest.raises(ValueError):
        SolveConfig(top_k=0).validate()
    with pytest.raises(ValueError):
        SolveConfig(max_subsets=0).validate()
    with pytest.raises(ValueError):
        SolveConfig(max_size=4).validate()
    SolveConfig().validate()


# --- benchmark ------------------------------------------------------------


def test_world_to_pixel_uses_the_fixed_cross() -> None:
    assert world_to_pixel(0.0, 0.0) == pytest.approx((400.0, 240.0))
    assert world_to_pixel(10.0, 0.0) == pytest.approx((554.0, 240.0))
    assert world_to_pixel(0.0, 5.0) == pytest.approx((400.0, 163.0))


def test_benchmark_is_deterministic_per_seed() -> None:
    first = generate_benchmark(4, split="id", seed=3)
    second = generate_benchmark(4, split="id", seed=3)
    assert [state.state_id for state in first] == [state.state_id for state in second]
    assert [state.context.shooter_px for state in first] == [
        state.context.shooter_px for state in second
    ]

    other = generate_benchmark(4, split="id", seed=4)
    assert [state.state_id for state in first] != [state.state_id for state in other]


def test_hard_benchmark_skips_the_corridor_guarantee() -> None:
    hard = generate_benchmark(6, split="id", seed=3, difficulty="hard")
    again = generate_benchmark(6, split="id", seed=3, difficulty="hard")
    assert [state.state_id for state in hard] == [
        state.state_id for state in again
    ]
    assert all("-hard-" in state.state_id for state in hard)

    normal = generate_benchmark(6, split="id", seed=3)
    assert all("-hard-" not in state.state_id for state in normal)
    # The corridor pass removes blocking discs; hard mode keeps them.
    assert any(
        hard_state.context.obstacles != normal_state.context.obstacles
        for hard_state, normal_state in zip(hard, normal)
    )


def test_benchmark_states_are_in_bounds_and_capped() -> None:
    for split in ("id", "ood_density", "ood_teams"):
        for state in generate_benchmark(4, split=split, seed=2):
            context = state.context
            left = ORIGIN[0] - context.rules.plane_width_px / 2.0
            right = ORIGIN[0] + context.rules.plane_width_px / 2.0
            top = ORIGIN[1] - context.rules.plane_height_px / 2.0
            bottom = ORIGIN[1] + context.rules.plane_height_px / 2.0
            points = [context.shooter_px] + [(t.x, t.y) for t in context.targets]
            for x, y in points:
                assert left <= x <= right, state.state_id
                assert top <= y <= bottom, state.state_id
            assert state.enemies >= 1
            if split == "ood_density":
                assert state.obstacles <= 28
            if split == "ood_teams":
                assert state.enemies <= 5 and state.friends <= 4


def test_every_benchmark_state_has_a_legal_straight_shot() -> None:
    for split in ("id", "ood_density", "ood_teams"):
        for state in generate_benchmark(4, split=split, seed=5):
            context = state.context
            found = False
            for index, target in enumerate(context.targets):
                if target.friendly:
                    continue
                dx = context.facing * (target.x - context.shooter_px[0]) / PPU
                dy = (context.shooter_px[1] - target.y) / PPU
                if dx <= 0.5:
                    continue
                genome = Genome(Family.POLY, (dy / dx,), 1)
                trajectory = simulate(genome.evaluate, context, exact=True)
                hit_targets = {hit.target for hit in trajectory.hits}
                friendly_hit = any(
                    context.targets[hit].friendly for hit in hit_targets
                )
                if index in hit_targets and not friendly_hit:
                    found = True
                    break
            assert found, state.state_id


# --- metrics --------------------------------------------------------------


def test_summarize_reports_the_plan_metrics() -> None:
    records = [
        EvalRecord("a", "id", 0, 2000, hits=(0, 1), legal=True, elapsed_ms=10.0),
        EvalRecord("b", "id", 0, 2000, hits=(2,), legal=True, elapsed_ms=20.0),
        EvalRecord(
            "c",
            "id",
            0,
            2000,
            friendly_hits=1,
            legal=False,
            problems=("hits 1 teammate(s)",),
            elapsed_ms=30.0,
        ),
        EvalRecord("d", "id", 0, 2000, legal=True, elapsed_ms=40.0),
    ]
    summary = summarize(records)
    assert summary["count"] == 4
    assert summary["hit_rate"] == pytest.approx(0.5)
    assert summary["multi_hit_rate"] == pytest.approx(0.25)
    assert summary["friendly_fire_rate"] == pytest.approx(0.25)
    assert summary["legal_rate"] == pytest.approx(0.75)
    assert summary["mean_hits"] == pytest.approx(0.75)
    assert summary["median_ms"] == pytest.approx(25.0)
    assert summary["p95_ms"] == pytest.approx(38.5)

    text = format_summary(summary)
    assert "hit=0.500" in text and "p95=38ms" in text
    assert format_summary({"count": 0}) == "count=0"
