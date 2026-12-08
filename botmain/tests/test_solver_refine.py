"""Target-point repairs for near-miss GA candidates."""

from __future__ import annotations

import math

import pytest

from gwbot.sim import ShotContext, ShotTarget
from gwbot.solver import (
    Family,
    GameEvaluator,
    Genome,
    Target,
    coordinate_refine,
    target_repairs,
)


def _target(dx: float, dy: float) -> Target:
    return Target(
        dx=dx,
        dy=dy,
        radius=7.0 / 15.4,
        weight=1.0,
        friendly=False,
    )


def test_poly_repair_passes_through_target() -> None:
    genome = Genome(Family.POLY, (0.05,), 1)
    repairs = target_repairs(
        genome, (_target(10.0, 1.0),), max_targets=1
    )
    assert repairs
    assert float(repairs[0].evaluate(10.0)) == pytest.approx(1.0, abs=1e-6)


def test_poly_repair_keeps_flat_line_legal() -> None:
    genome = Genome(Family.POLY, (0.05,), 1)
    repairs = target_repairs(
        genome, (_target(10.0, 0.0),), max_targets=1
    )
    assert repairs
    assert abs(float(repairs[0].evaluate(10.0))) < 0.01


def test_sin_repair_passes_through_target() -> None:
    genome = Genome(Family.SIN, (3.0, 0.4, 0.2))
    repairs = target_repairs(
        genome, (_target(8.0, 2.0),), max_targets=1
    )
    assert repairs
    assert float(repairs[0].evaluate(8.0)) == pytest.approx(2.0, abs=1e-6)


def test_coordinate_refine_turns_a_near_miss_into_a_hit() -> None:
    context = ShotContext(
        shooter_px=(400.0, 240.0),
        origin_px=(400.0, 240.0),
        facing=1,
        targets=(ShotTarget(400.0 + 10.0 * 15.4, 240.0),),
    )
    evaluator = GameEvaluator(context, exact=True)
    genome = Genome(Family.POLY, (0.05,), 1)
    before = evaluator.evaluate(genome)
    refined = coordinate_refine(evaluator, genome)
    after = evaluator.evaluate(refined)
    assert after.score > before.score
    assert after.hit_set


def test_repair_skips_targets_behind_shooter() -> None:
    genome = Genome(Family.POLY, (0.05,), 1)
    assert target_repairs(genome, (_target(-3.0, 0.0),), max_targets=1) == []


def test_repair_handles_degenerate_family_denominator() -> None:
    genome = Genome(Family.ABS, (1.0, 0.0))
    # |x| - |0| is nonzero at x=10, so the repair is well-defined; a zero
    # distance target is skipped by the dx > 0.5 guard.
    assert target_repairs(genome, (_target(0.0, 0.0),), max_targets=1) == []
    assert math.isfinite(
        float(target_repairs(genome, (_target(10.0, 1.0),), max_targets=1)[0].evaluate(10.0))
    )
