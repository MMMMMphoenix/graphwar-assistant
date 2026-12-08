"""Tests for field-state advancement after a shot (sim/engine.py).

The important contract is that a crater written back into
``ShotContext.terrain_mask`` becomes the authoritative terrain: later
simulations pass through the hole instead of still colliding with the stale
perceived discs.  Dead soldiers are removed from the target list.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from gwbot.sim import (
    ShotContext,
    ShotObstacle,
    ShotTarget,
    advance,
    obstacle_mask,
    simulate,
)
from gwbot.solver import (
    SolveConfig,
    TerrainConfig,
    solve_shots,
    terrain_targets,
)

ORIGIN = (400.0, 240.0)
PLANE_SHAPE = (450, 770)


def make_context(
    *,
    shooter: tuple[float, float] = (246.0, 240.0),
    targets: tuple[ShotTarget, ...] = (),
    obstacles: tuple[ShotObstacle, ...] = (),
    facing: int = 1,
    terrain_mask: np.ndarray | None = None,
) -> ShotContext:
    return ShotContext(
        shooter_px=shooter,
        origin_px=ORIGIN,
        facing=facing,
        targets=targets,
        obstacles=obstacles,
        terrain_mask=terrain_mask,
    )


def wall_context() -> ShotContext:
    """Thin wall on x=400 between the shooter (x=246) and enemy (x=554)."""
    return make_context(
        targets=(ShotTarget(554.0, 240.0),),
        obstacles=tuple(
            ShotObstacle(400.0, 240.0 + 8.0 * k, 4.0) for k in range(-4, 5)
        ),
    )


def flat(t):
    return np.zeros_like(np.asarray(t, dtype=float))


def test_stored_mask_is_authoritative() -> None:
    hole = np.zeros(PLANE_SHAPE, dtype=np.uint8)
    context = make_context(
        targets=(ShotTarget(554.0, 240.0),),
        obstacles=(ShotObstacle(400.0, 240.0, 10.0),),
        terrain_mask=hole,
    )
    assert obstacle_mask(context) is hole

    trajectory = simulate(flat, context, exact=True)
    assert 0 in {hit.target for hit in trajectory.hits}


def test_advance_carves_the_crater_and_opens_the_wall() -> None:
    context = wall_context()
    before = obstacle_mask(context)
    assert before is not None and before.any()

    trajectory = simulate(flat, context, exact=True)
    assert trajectory.stop_reason == "obstacle"
    assert trajectory.crater_px is not None
    assert trajectory.hits == ()

    outcome = advance(context, trajectory)
    advanced = outcome.context
    assert advanced is not context
    assert outcome.killed == ()
    assert outcome.friendly_killed == ()
    assert advanced.targets == context.targets
    assert advanced.terrain_mask is not None
    assert context.terrain_mask is None  # input is not modified
    assert obstacle_mask(advanced) is advanced.terrain_mask
    assert np.array_equal(obstacle_mask(context), before)

    cx, cy = trajectory.crater_px
    assert advanced.terrain_mask[cy, cx] == 0

    after = simulate(flat, advanced, exact=True)
    assert 0 in {hit.target for hit in after.hits}


def test_advance_removes_hit_soldiers() -> None:
    context = make_context(
        targets=(ShotTarget(400.0, 240.0), ShotTarget(400.0, 100.0))
    )
    trajectory = simulate(flat, context, exact=True)
    assert trajectory.stop_reason == "bounds"
    assert [hit.target for hit in trajectory.hits] == [0]

    outcome = advance(context, trajectory)
    assert outcome.killed == (0,)
    assert outcome.friendly_killed == ()
    assert outcome.context.targets == (context.targets[1],)
    assert outcome.context.terrain_mask is None


def test_advance_reports_friendly_fire() -> None:
    context = make_context(
        targets=(
            ShotTarget(350.0, 240.0, friendly=True),
            ShotTarget(554.0, 240.0),
        )
    )
    trajectory = simulate(flat, context, exact=True)
    # The curve keeps going after a soldier hit, so both soldiers die.
    assert [hit.target for hit in trajectory.hits] == [0, 1]

    outcome = advance(context, trajectory)
    assert outcome.killed == (0, 1)
    assert outcome.friendly_killed == (0,)
    assert outcome.context.targets == ()


def test_advance_without_a_crater_does_not_freeze_the_discs() -> None:
    from gwbot.sim import Trajectory

    trajectory = Trajectory(
        points=np.array([[300.0, 240.0], [500.0, 240.0]]),
        start_angle=0.0,
        stop_index=1,
        stop_reason="bounds",
        hits=(),
        crater_px=None,
        steep=False,
        steps=1,
    )
    context = make_context(
        targets=(ShotTarget(554.0, 240.0),),
        obstacles=(ShotObstacle(477.0, 240.0, 10.0),),
    )
    outcome = advance(context, trajectory)
    assert outcome.context.terrain_mask is None

    frozen = np.ones(PLANE_SHAPE, dtype=np.uint8)
    masked = replace(context, terrain_mask=frozen)
    assert advance(masked, trajectory).context.terrain_mask is frozen


def test_terrain_targets_skip_points_removed_by_the_crater() -> None:
    context = wall_context()
    trajectory = simulate(flat, context, exact=True)
    outcome = advance(context, trajectory)

    before = terrain_targets(context, TerrainConfig(max_targets=20))
    assert any(target.obstacle_index == 4 for target in before)

    after = terrain_targets(
        outcome.context, TerrainConfig(max_targets=20)
    )
    assert after  # the rest of the wall is still there
    assert all(target.obstacle_index != 4 for target in after)


def test_solve_shots_uses_the_advanced_mask() -> None:
    wall = wall_context()
    # A wall that has already been shot through: the disc list is stale and
    # the authoritative mask is empty.
    opened = replace(
        wall, terrain_mask=np.zeros(PLANE_SHAPE, dtype=np.uint8)
    )
    solution = solve_shots(
        opened,
        SolveConfig(
            time_budget_s=1.0,
            population_size=20,
            generations=10,
            top_k=1,
            seed=3,
        ),
    )
    assert solution.candidates, solution.stop_reason
    best = solution.best
    assert best is not None
    assert best.evaluation.hit_set == (0,)
    assert best.evaluation.friendly_hits == 0


def test_terrain_mask_shape_is_validated() -> None:
    with pytest.raises(ValueError):
        make_context(terrain_mask=np.zeros((10, 10), dtype=np.uint8))
    with pytest.raises(ValueError):
        make_context(terrain_mask=np.zeros((450, 770, 1), dtype=np.uint8))
