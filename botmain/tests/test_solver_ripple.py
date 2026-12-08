"""The composite "broad trend + small sine ripple" family.

The family is a polynomial trend with a high-frequency sine riding on it.  It
is anchored at the shooter like every other family, and its text must be
parseable by the client grammar both in shooter-relative and world form.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from gwbot.sim import ShotContext, ShotTarget
from gwbot.solver import (
    Family,
    GameEvaluator,
    Genome,
    Target,
    compile_expression,
    repair,
    ripple_seeds,
    solve_shots,
    SolveConfig,
    target_repairs,
)
from gwbot.solver.families import random_genome


def _target(dx: float, dy: float) -> Target:
    return Target(
        dx=dx,
        dy=dy,
        radius=7.0 / 15.4,
        weight=1.0,
        friendly=False,
    )


def test_ripple_is_anchored_at_the_shooter() -> None:
    genome = repair(Genome(Family.RIPPLE, (0.3, 0.02, 1.5, 3.0, 0.4)))
    assert float(genome.evaluate(0.0)) == pytest.approx(0.0, abs=1e-9)
    assert genome.offset() == pytest.approx(-1.5 * math.sin(0.4))


def test_ripple_expression_matches_the_simulator() -> None:
    genome = repair(Genome(Family.RIPPLE, (0.25, -0.01, 1.2, 2.5, -0.7)))
    text = genome.expression()
    function = compile_expression(text)
    xs = np.linspace(-4.0, 21.0, 41)
    expected = np.array([function(float(x)) for x in xs])
    assert np.max(np.abs(expected - genome.evaluate(xs))) < 1e-5


def test_ripple_expression_at_omits_the_constant_like_the_game() -> None:
    genome = repair(Genome(Family.RIPPLE, (0.4, 0.03, 0.9, 4.0, 1.1)))
    shooter = 3.2
    function = compile_expression(genome.expression_at(shooter))
    # The client shifts the curve vertically onto the soldier, which is the
    # same as subtracting the text value at the shooter.
    base = function(shooter)
    for offset in (0.5, 2.0, 6.0, 11.0):
        world = shooter + offset
        assert function(world) - base == pytest.approx(
            float(genome.evaluate(offset)), abs=1e-5
        )


def test_ripple_repair_clips_amplitude_and_frequency() -> None:
    genome = repair(Genome(Family.RIPPLE, (0.1, 0.0, -3.0, 0.0, 0.0)))
    _c1, _c2, amplitude, frequency, _phase = genome.params
    assert amplitude >= 0.0
    assert frequency >= 0.5
    assert 0.0 <= amplitude <= 6.0
    assert 0.5 <= frequency <= 8.0


def test_ripple_random_genome_is_finite() -> None:
    rng = np.random.default_rng(7)
    for _ in range(10):
        genome = random_genome(Family.RIPPLE, rng)
        values = genome.evaluate(np.linspace(0.0, 25.0, 100))
        assert np.all(np.isfinite(values))


def test_ripple_seeds_pass_through_at_least_one_enemy() -> None:
    targets = [_target(6.0, 2.0), _target(11.0, -1.0)]
    seeds = ripple_seeds(targets)
    assert seeds
    assert all(seed.family is Family.RIPPLE for seed in seeds)
    exact = []
    for seed in seeds:
        for target in targets:
            if abs(float(seed.evaluate(target.dx)) - target.dy) < 1e-6:
                exact.append(seed)
                break
    assert exact


def test_ripple_target_repair_passes_through_target() -> None:
    genome = Genome(Family.RIPPLE, (0.2, 0.01, 1.0, 3.0, 0.2))
    repairs = target_repairs(genome, (_target(9.0, 2.5),), max_targets=1)
    assert repairs
    assert float(repairs[0].evaluate(9.0)) == pytest.approx(2.5, abs=1e-6)


def test_solve_shots_can_use_only_the_ripple_family() -> None:
    context = ShotContext(
        shooter_px=(400.0, 240.0),
        origin_px=(400.0, 240.0),
        facing=1,
        targets=(ShotTarget(400.0 + 10.0 * 15.4, 240.0 - 1.5 * 15.4),),
    )
    solution = solve_shots(
        context,
        SolveConfig(
            time_budget_s=1.0,
            generations=12,
            population_size=24,
            top_k=2,
            seed=3,
            families=(Family.RIPPLE,),
            target_repairs=1,
            refine_candidates=1,
        ),
    )
    assert solution.candidates
    assert solution.candidates[0].evaluation.hit_set
    assert solution.candidates[0].genome.family is Family.RIPPLE
