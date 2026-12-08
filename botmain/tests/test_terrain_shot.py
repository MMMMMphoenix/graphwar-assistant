"""Tests for terrain-remodelling candidates (plan 5.7).

The acceptance scenario is a thin vertical wall between the shooter and the
enemy.  A radius-12 crater at the wall's near face removes the whole thin disc
and opens the straight lane, so the solver must return a candidate whose
crater is on the wall and whose post-crater straight shot reaches the enemy.

These tests pin the solver's own contracts on the calibrated model; they do
not claim agreement with a live client.
"""

from __future__ import annotations

import math

import cv2
import numpy as np
import pytest

from gwbot.sim import (
    ShotContext,
    ShotObstacle,
    ShotTarget,
    apply_crater,
    crater_disc,
    crater_removed_px,
    obstacle_mask,
    simulate,
)
from gwbot.solver import (
    OUR_SHOOTER_KEY,
    Family,
    Genome,
    LaneBaseline,
    TerrainConfig,
    solve_terrain_shots,
    terrain_seeds,
    terrain_targets,
    terrain_value,
)

ORIGIN = (400.0, 240.0)


def make_context(
    *,
    shooter: tuple[float, float] = (246.0, 240.0),
    targets: tuple[ShotTarget, ...] = (),
    obstacles: tuple[ShotObstacle, ...] = (),
    facing: int = 1,
) -> ShotContext:
    return ShotContext(
        shooter_px=shooter,
        origin_px=ORIGIN,
        facing=facing,
        targets=targets,
        obstacles=obstacles,
    )


def wall_context() -> ShotContext:
    """A thin wall on x=400, shooter left at x=246, enemy right at x=554."""
    return make_context(
        targets=(ShotTarget(554.0, 240.0),),
        obstacles=tuple(
            ShotObstacle(400.0, 240.0 + 8.0 * k, 4.0) for k in range(-4, 5)
        ),
    )


# --- crater helpers -------------------------------------------------------


def test_apply_crater_returns_a_copy_and_removes_a_disc() -> None:
    mask = np.zeros((450, 770), dtype=np.uint8)
    cv2.circle(mask, (300, 200), 20, 1, thickness=-1)
    before = mask.copy()

    post = apply_crater(mask, (300, 200), 5)
    assert post is not None
    assert np.array_equal(mask, before)  # input is not modified
    assert post[200, 300] == 0
    assert post[200, 320] == 1
    assert post.sum() < mask.sum()

    removed = crater_removed_px(mask, (300, 200), 5)
    assert removed > 0
    assert post.sum() == mask.sum() - removed
    assert crater_disc(mask.shape, (300, 200), 5).dtype == np.uint8

    assert apply_crater(None, (0, 0), 12) is None
    assert crater_removed_px(None, (0, 0), 12) == 0


def test_crater_at_the_plane_border_is_clipped() -> None:
    mask = np.ones((20, 20), dtype=np.uint8)
    post = apply_crater(mask, (0, 0), 12)
    assert post is not None
    assert post[0, 0] == 0
    assert post[19, 19] == 1
    assert 0 < post.sum() < mask.sum()


# --- target sampling ------------------------------------------------------


def test_terrain_targets_lie_on_the_shooter_facing_edge() -> None:
    context = make_context(
        targets=(ShotTarget(554.0, 240.0),),
        obstacles=(ShotObstacle(400.0, 240.0, 20.0),),
    )
    targets = terrain_targets(context, TerrainConfig(max_targets=4))
    assert targets
    assert len(targets) <= 4
    for target in targets:
        radius = math.hypot(target.point_px[0] - 400.0, target.point_px[1] - 240.0)
        assert radius == pytest.approx(20.5)
        assert target.point_px[0] < 400.0  # near face
        assert target.point_px[0] > 246.0  # in front of the shooter
    # The disc blocks the only straight lane, so it is the priority target.
    assert targets[0].blocking == (0,)
    assert targets[0].priority == pytest.approx(1.0)

    again = terrain_targets(context, TerrainConfig(max_targets=4))
    assert [target.point_px for target in targets] == [
        target.point_px for target in again
    ]


def test_terrain_targets_skip_a_disc_hidden_behind_another() -> None:
    context = make_context(
        targets=(ShotTarget(700.0, 240.0),),
        obstacles=(
            ShotObstacle(500.0, 240.0, 60.0),
            ShotObstacle(600.0, 240.0, 5.0),
        ),
    )
    targets = terrain_targets(
        context, TerrainConfig(max_targets=10, samples_per_obstacle=8)
    )
    assert any(target.obstacle_index == 0 for target in targets)
    assert not any(target.obstacle_index == 1 for target in targets)


def test_terrain_targets_need_an_enemy_and_obstacles() -> None:
    no_obstacles = make_context(targets=(ShotTarget(554.0, 240.0),))
    assert terrain_targets(no_obstacles) == []

    no_enemy = make_context(
        targets=(ShotTarget(300.0, 240.0, friendly=True),),
        obstacles=(ShotObstacle(400.0, 240.0, 10.0),),
    )
    assert terrain_targets(no_enemy) == []


# --- lane baseline and value ---------------------------------------------


def test_a_teammate_makes_the_lane_unusable() -> None:
    context = make_context(
        targets=(
            ShotTarget(554.0, 240.0),
            ShotTarget(350.0, 240.0, friendly=True),
        )
    )
    baseline = LaneBaseline(context)
    # The shot passes through the ally on the way to the enemy.
    assert baseline.our[(OUR_SHOOTER_KEY, 0)] == (False, 0.0)
    # The enemy's reverse line still reaches us.
    assert baseline.exposure[(OUR_SHOOTER_KEY, 0)][0] is True


def test_terrain_value_opens_both_directions_of_a_thin_wall() -> None:
    context = wall_context()
    targets = terrain_targets(context, TerrainConfig(max_targets=1))
    target = targets[0]
    genome = terrain_seeds(context, target)[0]
    trajectory = simulate(genome.evaluate, context, exact=True)
    assert trajectory.stop_reason == "obstacle"
    assert trajectory.crater_px is not None

    value = terrain_value(
        context, trajectory.crater_px, TerrainConfig()
    )
    # Both sides see the same segment, so a mutual corridor nets
    # our_lane_gain - exposure_penalty = 1.0 - 0.75 under the defaults.
    assert value.opened_our == ((OUR_SHOOTER_KEY, 0),)
    assert value.opened_exposure == ((OUR_SHOOTER_KEY, 0),)
    assert value.our_effect == pytest.approx(1.0)
    assert value.exposure_effect == pytest.approx(1.0)
    assert value.value == pytest.approx(0.25)
    assert value.removed_px > 0


def test_exposure_penalty_can_flip_the_sign() -> None:
    context = wall_context()
    target = terrain_targets(context, TerrainConfig(max_targets=1))[0]
    genome = terrain_seeds(context, target)[0]
    trajectory = simulate(genome.evaluate, context, exact=True)
    assert trajectory.crater_px is not None

    conservative = terrain_value(
        context,
        trajectory.crater_px,
        TerrainConfig(exposure_penalty=2.0),
    )
    assert conservative.value == pytest.approx(-1.0)


def test_partial_carving_is_discounted_below_a_real_opening() -> None:
    context = make_context(
        targets=(ShotTarget(620.0, 240.0),),
        obstacles=(ShotObstacle(400.0, 240.0, 40.0),),
    )
    target = terrain_targets(context, TerrainConfig(max_targets=1))[0]
    genome = terrain_seeds(context, target)[0]
    trajectory = simulate(genome.evaluate, context, exact=True)
    assert trajectory.stop_reason == "obstacle"
    assert trajectory.crater_px is not None

    value = terrain_value(context, trajectory.crater_px, TerrainConfig())
    # The disc is thicker than one crater: nothing opens, only digging value.
    assert value.opened_our == ()
    assert value.opened_exposure == ()
    assert value.removed_px > 0
    assert 0.0 < value.value < 0.05


def test_terrain_value_is_zero_for_an_unrelated_crater() -> None:
    context = wall_context()
    value = terrain_value(context, (100, 100), TerrainConfig())
    assert value.value == pytest.approx(0.0)
    assert value.opened_our == ()
    assert value.removed_px == 0


def test_terrain_value_without_terrain_is_zero() -> None:
    context = make_context(targets=(ShotTarget(554.0, 240.0),))
    assert terrain_value(context, (100, 100)).value == pytest.approx(0.0)


# --- solver ---------------------------------------------------------------


def small_config(**overrides) -> TerrainConfig:
    values = dict(
        time_budget_s=30.0,  # generation cap binds -> deterministic
        generations=6,
        population_size=16,
        top_k=2,
        seed=7,
        max_targets=3,
        exact_candidates=6,
    )
    values.update(overrides)
    return TerrainConfig(**values)


def test_solve_terrain_shots_finds_and_verifies_a_wall_shot() -> None:
    context = wall_context()
    config = small_config()
    solution = solve_terrain_shots(context, config)

    assert solution.candidates, solution.stop_reason
    best = solution.best
    assert best is not None
    assert best.legal and best.problems == ()
    assert best.value.value > 0.0
    assert best.value.opened_our
    assert best.value.removed_px > 0
    assert best.target.obstacle_index == 4
    assert best.target_distance_px <= config.target_tolerance_px
    assert solution.targets

    # The accepted shot stops on the wall and its crater opens the lane: a
    # straight shot from the shooter reaches the enemy on the post-shot mask.
    assert best.trajectory.stop_reason == "obstacle"
    assert best.trajectory.crater_px is not None
    pre_mask = obstacle_mask(context)
    assert pre_mask is not None
    post_mask = apply_crater(
        pre_mask, best.trajectory.crater_px, config.crater_radius_px
    )
    straight = Genome(Family.POLY, (0.0,), 1)
    after = simulate(straight.evaluate, context, exact=True, mask=post_mask)
    assert 0 in {hit.target for hit in after.hits}


def test_solve_terrain_shots_is_deterministic_when_the_cap_binds() -> None:
    context = wall_context()
    config = small_config()
    first = solve_terrain_shots(context, config)
    second = solve_terrain_shots(context, config)

    assert first.stop_reason == "generations"
    assert [c.expression for c in first.candidates] == [
        c.expression for c in second.candidates
    ]
    assert first.evaluations == second.evaluations
    assert [t.point_px for t in first.targets] == [
        t.point_px for t in second.targets
    ]


def test_solve_terrain_shots_returns_nothing_without_obstacles() -> None:
    context = make_context(targets=(ShotTarget(554.0, 240.0),))
    solution = solve_terrain_shots(context, small_config())
    assert solution.candidates == []
    assert solution.stop_reason == "no_obstacles"


def test_solve_terrain_shots_returns_no_targets_without_enemies() -> None:
    context = make_context(
        targets=(ShotTarget(300.0, 240.0, friendly=True),),
        obstacles=(ShotObstacle(400.0, 240.0, 10.0),),
    )
    solution = solve_terrain_shots(context, small_config())
    assert solution.candidates == []
    assert solution.stop_reason == "no_targets"


def test_terrain_candidates_never_recommend_friendly_fire() -> None:
    context = make_context(
        targets=(
            ShotTarget(554.0, 240.0),
            ShotTarget(350.0, 240.0, friendly=True),
        ),
        obstacles=tuple(
            ShotObstacle(400.0, 240.0 + 8.0 * k, 4.0) for k in range(-4, 5)
        ),
    )
    solution = solve_terrain_shots(context, small_config(max_targets=2))
    for candidate in solution.candidates:
        assert candidate.problems == ()
        assert candidate.evaluation.friendly_hits == 0


def test_terrain_config_validation() -> None:
    with pytest.raises(ValueError):
        TerrainConfig(time_budget_s=0.0).validate()
    with pytest.raises(ValueError):
        TerrainConfig(population_size=1).validate()
    with pytest.raises(ValueError):
        TerrainConfig(top_k=0).validate()
    with pytest.raises(ValueError):
        TerrainConfig(spread_rad=0.0).validate()
    with pytest.raises(ValueError):
        TerrainConfig(crater_radius_px=-1).validate()
    TerrainConfig().validate()
