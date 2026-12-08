"""Tests for the calibrated shot model and the game-backed evaluator.

The expected numbers come from the rules documented in ``gwbot.sim.rules``:
the plane is 770x450 px = 50x29.22 world units, the shooter edge is 7 px from
the centre, and samples advance by 0.01 world units.  These tests do not claim
to prove agreement with the Java client; they pin the model's own behaviour so
that a future calibration change is visible.
"""

from __future__ import annotations

import math
import re

import numpy as np
import pytest

from gwbot.sim import ShotContext, ShotObstacle, ShotTarget, simulate
from gwbot.solver import (
    Family,
    GameEvaluator,
    Genome,
    ToyEvaluator,
    Target,
)

ORIGIN = (400.0, 240.0)
PPU = 15.4


def make_context(
    *,
    facing: int = 1,
    shooter: tuple[float, float] = (400.0, 240.0),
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


def flat(t: np.ndarray) -> np.ndarray:
    return np.zeros_like(t)


def test_flat_shot_starts_at_the_edge_and_hits_forward() -> None:
    context = make_context(targets=(ShotTarget(400.0 + 10 * PPU, 240.0),))
    trajectory = simulate(flat, context, exact=True)

    assert trajectory.points[0] == pytest.approx((407.0, 240.0))
    assert trajectory.stop_reason == "bounds"
    assert trajectory.hits and trajectory.hits[0].target == 0
    assert trajectory.endpoint_px[0] == pytest.approx(400.0 + 385.0, abs=0.2)


def test_team2_fires_left_from_its_own_edge() -> None:
    context = make_context(facing=-1, targets=(ShotTarget(400.0 - 10 * PPU, 240.0),))
    trajectory = simulate(flat, context, exact=True)

    assert trajectory.points[0] == pytest.approx((393.0, 240.0))
    assert trajectory.hits and trajectory.hits[0].target == 0
    # The client casts the plane coordinate to int before the border test, so
    # the left border effectively extends one pixel past the bitmap edge.
    assert trajectory.endpoint_px[0] == pytest.approx(400.0 - 386.15, abs=0.2)


def test_additive_constant_is_cancelled() -> None:
    context = make_context(targets=(ShotTarget(554.0, 240.0),))
    plain = simulate(flat, context, exact=True)
    shifted = simulate(lambda t: np.full_like(t, 5.0), context, exact=True)

    assert np.allclose(plain.points, shifted.points, atol=1e-9)
    assert plain.start_angle == pytest.approx(shifted.start_angle, abs=1e-12)
    assert [hit.target for hit in plain.hits] == [hit.target for hit in shifted.hits]


def test_obstacle_stops_the_shot_before_the_target() -> None:
    context = make_context(
        targets=(ShotTarget(554.0, 240.0),),
        obstacles=(ShotObstacle(477.0, 240.0, 10.0),),
    )
    trajectory = simulate(flat, context, exact=True)

    assert trajectory.stop_reason == "obstacle"
    assert trajectory.stopped_by_obstacle
    assert trajectory.hits == ()
    assert trajectory.endpoint_px[0] < 477.0
    assert trajectory.crater_px is not None
    assert trajectory.crater_px[0] < 462  # plane x; left of the disc centre
    assert trajectory.crater_px[1] == 225  # plane y of the shot line


def test_hit_radius_is_strict_and_seven_pixels() -> None:
    target_x = 400.0 + 10 * PPU
    inside = simulate(
        flat, make_context(targets=(ShotTarget(target_x, 240.0 + 6.9),)), exact=True
    )
    outside = simulate(
        flat, make_context(targets=(ShotTarget(target_x, 240.0 + 7.0),)), exact=True
    )

    assert inside.hits and inside.hits[0].target == 0
    assert outside.hits == ()


def test_every_shot_leaves_a_crater_at_its_last_valid_sample() -> None:
    context = make_context()
    trajectory = simulate(flat, context, exact=True)

    assert trajectory.stop_reason == "bounds"
    assert trajectory.crater_px is not None
    last_valid = trajectory.points[-2]
    assert trajectory.crater_px == (
        int(last_valid[0] - context.plane_left),
        int(last_valid[1] - context.plane_top),
    )


def test_explosion_has_no_splash_damage() -> None:
    # Ten pixels above the flat path is outside the strict 7 px hit test even
    # though it is inside the 12 px crater the shot leaves at the border.
    context = make_context(targets=(ShotTarget(400.0 + 380.0, 240.0 - 10.0),))
    trajectory = simulate(flat, context, exact=True)

    assert trajectory.stop_reason == "bounds"
    assert trajectory.crater_px is not None
    assert trajectory.hits == ()


def test_steep_curve_ends_early() -> None:
    trajectory = simulate(
        lambda t: 1e6 * t, make_context(), exact=True
    )

    assert trajectory.stop_reason == "steep"
    assert trajectory.steep
    assert trajectory.steps < 100


def test_fast_and_exact_agree_without_step_halving() -> None:
    context = make_context(targets=(ShotTarget(554.0, 260.0),))
    curve = lambda t: 0.02 * t * t  # noqa: E731
    fast = simulate(curve, context)
    exact = simulate(curve, context, exact=True)

    assert not fast.steep
    assert fast.stop_reason == exact.stop_reason
    assert np.allclose(fast.points, exact.points, atol=1e-6)
    assert [(hit.target, hit.step) for hit in fast.hits] == [
        (hit.target, hit.step) for hit in exact.hits
    ]


def test_expression_at_moves_the_origin() -> None:
    line = Genome(Family.POLY, (0.5,), 1)
    assert line.expression_at(3.2) == "0.5*(x - 3.2)"
    assert line.expression_at(-4.0) == "0.5*(x + 4)"

    sin = Genome(Family.SIN, (2.0, 0.3, 0.4))
    assert "(x - 3.2)" in sin.expression_at(3.2)
    assert "exp" in Genome(Family.EXP, (1.5, 0.25, 0.5)).expression_at(3.2)
    assert "abs" in Genome(Family.ABS, (-2.0, 1.5)).expression_at(3.2)


def test_generated_expressions_use_only_game_tokens() -> None:
    """Reproduce the client's preprocessing and token regex."""
    pattern = re.compile(
        r"[0-9]*\.?[0-9]+|\(|\)|x|y'|y|\+|\*|/|\^|sqrt|log|abs|sin|sen|cos|tan|tg|-|ln|e|pi"
    )
    genomes = [
        Genome(Family.POLY, (0.5, -0.02, 0.001), 3),
        Genome(Family.SIN, (-3.0, 0.3, -0.4)),
        Genome(Family.ABS, (2.0, -1.5)),
        Genome(Family.EXP, (1.5, -0.25, 0.5)),
        Genome(Family.POLY, (0.0,), 1),
    ]
    for shift in (0.0, 3.2, -4.0, 24.75):
        for genome in genomes:
            text = genome.expression_at(shift)
            assert not re.search(r"\d[eE][+-]?\d", text), text
            assert text.count("(") == text.count(")"), text
            cleaned = text.lower().replace(" ", "")
            cleaned = cleaned.replace("exp", "e^").replace(",", ".")
            matches = [m.group(0) for m in pattern.finditer(cleaned)]
            assert "".join(matches) == cleaned, (text, matches)


def test_game_evaluator_scores_real_hits_not_toy_proximity() -> None:
    genome = Genome(Family.POLY, (0.0,), 1)
    hit_context = make_context(targets=(ShotTarget(554.0, 240.0),))
    friendly_context = make_context(
        targets=(ShotTarget(554.0, 240.0, friendly=True),)
    )
    blocked_context = make_context(
        targets=(ShotTarget(554.0, 240.0),),
        obstacles=(ShotObstacle(477.0, 240.0, 10.0),),
    )

    hit = GameEvaluator(hit_context, exact=True).evaluate(genome)
    friendly = GameEvaluator(friendly_context, exact=True).evaluate(genome)
    blocked = GameEvaluator(blocked_context, exact=True).evaluate(genome)

    assert hit.hit_set == (0,)
    assert hit.friendly_hits == 0
    assert hit.obstacle_hits == 0
    assert friendly.friendly_hits == 1
    assert friendly.score < hit.score
    assert blocked.hit_set == ()
    assert blocked.obstacle_hits == 1
    assert blocked.score < hit.score


def test_game_evaluator_reports_hits_in_its_own_frame() -> None:
    genome = Genome(Family.POLY, (0.0,), 1)
    game = GameEvaluator(
        make_context(targets=(ShotTarget(554.0, 240.0),)), exact=True
    ).evaluate(genome)
    toy = ToyEvaluator([Target(dx=10.0, dy=0.0, radius=0.45)]).evaluate(genome)

    # Both can see this easy hit; the game path additionally models the edge
    # start, the bitmap terrain and the strict pixel radius.
    assert game.hit_set == (0,)
    assert toy.hit_set == (0,)
