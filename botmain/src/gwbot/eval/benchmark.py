"""Synthetic shot states for GA/MLP evaluation.

The benchmark follows plan 9.8: states are produced by the calibrated
simulator, split by map seed, and come in in-distribution, density-OOD and
team-size-OOD variants.  No screenshots are needed, so the set is fully
reproducible from a seed.

Positions are generated in world units and converted to capture pixels with
the confirmed fixed cross: ``px = 400 + 15.4 x``, ``py = 240 - 15.4 y``.  A
state always has at least one enemy with a corridor that is clear of terrain
(and of teammates), so a legal straight shot exists; otherwise the 95% hit-rate
acceptance would measure map generation rather than the solver.  The other
enemies and the remaining terrain still make the shot non-trivial.

``split="ood_perception"`` is not synthesised here: it needs real screenshots
with detection noise, which the perception layer will provide later.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from gwbot.sim import DEFAULT_RULES, ShotContext, ShotObstacle, ShotTarget

ORIGIN_PX = (400.0, 240.0)
PX_PER_UNIT = DEFAULT_RULES.px_per_unit
HALF_WIDTH = DEFAULT_RULES.plane_width_px / (2.0 * PX_PER_UNIT)
HALF_HEIGHT = DEFAULT_RULES.plane_height_px / (2.0 * PX_PER_UNIT)
SOLDIER_RADIUS = 0.45

SPLITS = ("id", "ood_density", "ood_teams")


@dataclass(frozen=True)
class BenchmarkState:
    state_id: str
    split: str
    map_seed: int
    context: ShotContext
    enemies: int
    friends: int
    obstacles: int


def world_to_pixel(x: float, y: float) -> tuple[float, float]:
    return ORIGIN_PX[0] + PX_PER_UNIT * x, ORIGIN_PX[1] - PX_PER_UNIT * y


def _distance_point_segment(
    px: float,
    py: float,
    ax: float,
    ay: float,
    bx: float,
    by: float,
) -> float:
    abx = bx - ax
    aby = by - ay
    length_sq = abx * abx + aby * aby
    if length_sq < 1e-12:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * abx + (py - ay) * aby) / length_sq
    t = min(1.0, max(0.0, t))
    return math.hypot(px - (ax + t * abx), py - (ay + t * aby))


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _counts(split: str, rng: np.random.Generator) -> tuple[int, int, int]:
    if split == "ood_density":
        return (
            int(rng.integers(1, 4)),
            int(rng.integers(0, 3)),
            int(rng.integers(18, 29)),
        )
    if split == "ood_teams":
        return (
            int(rng.integers(2, 6)),
            int(rng.integers(1, 5)),
            int(rng.integers(6, 15)),
        )
    return (
        int(rng.integers(1, 4)),
        int(rng.integers(0, 3)),
        int(rng.integers(5, 13)),
    )


def _in_bounds(point: tuple[float, float], margin: float) -> bool:
    return (
        abs(point[0]) <= HALF_WIDTH - margin
        and abs(point[1]) <= HALF_HEIGHT - margin
    )


def _place_soldiers(
    rng: np.random.Generator,
    facing: int,
    enemies: int,
    friends: int,
) -> tuple[tuple[float, float], list[tuple[float, float]], list[tuple[float, float]]]:
    shooter = (-facing * float(rng.uniform(2.0, 12.0)), float(rng.uniform(-10.0, 10.0)))
    max_dx = HALF_WIDTH - 1.0 - facing * shooter[0]

    enemy_points: list[tuple[float, float]] = []
    attempts = 0
    while len(enemy_points) < enemies and attempts < 500:
        attempts += 1
        dx = float(rng.uniform(4.0, min(30.0, max_dx)))
        dy = float(rng.uniform(-8.0, 8.0))
        point = (shooter[0] + facing * dx, min(HALF_HEIGHT - 1.0, max(-HALF_HEIGHT + 1.0, shooter[1] + dy)))
        if not _in_bounds(point, 1.0):
            continue
        if _distance(point, shooter) < 1.5:
            continue
        if any(_distance(point, other) < 1.2 for other in enemy_points):
            continue
        enemy_points.append(point)

    friend_points: list[tuple[float, float]] = []
    attempts = 0
    while len(friend_points) < friends and attempts < 800:
        attempts += 1
        # Friends ahead of the shooter create friendly-fire pressure; friends
        # behind it are unreachable by this shot and cannot test the penalty.
        ahead = rng.random() < 0.65
        dx = float(rng.uniform(1.5, 9.0)) if ahead else -float(rng.uniform(1.5, 7.0))
        dy = float(rng.uniform(-7.0, 7.0))
        if ahead and abs(dy) < 2.0:
            continue
        point = (
            shooter[0] + facing * dx,
            min(HALF_HEIGHT - 1.0, max(-HALF_HEIGHT + 1.0, shooter[1] + dy)),
        )
        if not _in_bounds(point, 1.0):
            continue
        if _distance(point, shooter) < 1.5:
            continue
        if any(_distance(point, other) < 1.2 for other in enemy_points):
            continue
        if any(_distance(point, other) < 1.2 for other in friend_points):
            continue
        # Keep every enemy corridor free of teammates, so the guaranteed
        # straight shot is not a friendly-fire shot.
        if any(
            _distance_point_segment(
                point[0], point[1], shooter[0], shooter[1], enemy[0], enemy[1]
            )
            < SOLDIER_RADIUS + 0.65
            for enemy in enemy_points
        ):
            continue
        friend_points.append(point)

    return shooter, enemy_points, friend_points


def _place_obstacles(
    rng: np.random.Generator,
    count: int,
    shooter: tuple[float, float],
    enemies: list[tuple[float, float]],
    friends: list[tuple[float, float]],
    dense: bool,
) -> list[tuple[float, float, float]]:
    soldiers = [shooter, *enemies, *friends]
    obstacles: list[tuple[float, float, float]] = []
    attempts = 0
    limit = max(200, count * 80)
    while len(obstacles) < count and attempts < limit:
        attempts += 1
        radius = float(rng.uniform(1.0, 5.5 if dense else 3.5))
        point = (
            float(rng.uniform(-HALF_WIDTH + radius, HALF_WIDTH - radius)),
            float(rng.uniform(-HALF_HEIGHT + radius, HALF_HEIGHT - radius)),
        )
        if any(
            _distance(point, soldier) < radius + SOLDIER_RADIUS + 0.6
            for soldier in soldiers
        ):
            continue
        # Overlapping discs are allowed (they form larger blobs), but keep the
        # centres from coinciding so the detection problem stays realistic.
        if any(_distance(point, (o[0], o[1])) < 0.5 for o in obstacles):
            continue
        obstacles.append((point[0], point[1], radius))
    return obstacles


def _clear_corridor(
    shooter: tuple[float, float],
    enemies: list[tuple[float, float]],
    friends: list[tuple[float, float]],
    obstacles: list[tuple[float, float, float]],
) -> list[tuple[float, float, float]]:
    """Ensure at least one enemy has a terrain- and teammate-free line."""
    candidates = sorted(enemies, key=lambda enemy: _distance(shooter, enemy))
    for enemy in candidates:
        clear = True
        for ox, oy, radius in obstacles:
            if (
                _distance_point_segment(
                    ox, oy, shooter[0], shooter[1], enemy[0], enemy[1]
                )
                < radius + 0.75
            ):
                clear = False
                break
        if not clear:
            continue
        for friend in friends:
            if (
                _distance_point_segment(
                    friend[0], friend[1], shooter[0], shooter[1], enemy[0], enemy[1]
                )
                < SOLDIER_RADIUS + 0.65
            ):
                clear = False
                break
        if clear:
            return obstacles

    # Dense OOD maps can seal every line.  Carve the nearest enemy's corridor
    # by removing the discs that block it; the rest of the map keeps its
    # density.  Friend placement above already avoids every enemy corridor.
    primary = candidates[0]
    carved: list[tuple[float, float, float]] = []
    for obstacle in obstacles:
        ox, oy, radius = obstacle
        distance = _distance_point_segment(
            ox, oy, shooter[0], shooter[1], primary[0], primary[1]
        )
        if distance >= radius + 0.75:
            carved.append(obstacle)
    return carved


def generate_state(
    map_seed: int,
    split: str = "id",
    index: int = 0,
    difficulty: str = "normal",
) -> BenchmarkState:
    """Build one reproducible benchmark state from ``map_seed``.

    ``difficulty="hard"`` skips the clear-corridor guarantee: random terrain
    may seal every direct line, so some states are unsolvable for any method.
    This is the point of a hard split - it stops the hit rate from saturating
    at 1.000 and lets the E1 comparison separate the generators.
    """
    if split not in SPLITS:
        raise ValueError(f"unknown split {split!r}; expected one of {SPLITS}")
    if difficulty not in ("normal", "hard"):
        raise ValueError(
            f"unknown difficulty {difficulty!r}; expected 'normal' or 'hard'"
        )
    rng = np.random.default_rng(map_seed)
    facing = 1 if rng.random() < 0.5 else -1
    enemies_wanted, friends_wanted, obstacle_count = _counts(split, rng)
    dense = split == "ood_density"
    if difficulty == "hard":
        # More, larger discs than the split default: removing the corridor
        # guarantee alone still left a straight line in 22/30 id states.
        obstacle_count = int(round(obstacle_count * 1.8)) + 6
        dense = True

    shooter, enemies, friends = _place_soldiers(
        rng, facing, enemies_wanted, friends_wanted
    )
    if not enemies:
        # A state without an enemy is useless for shot evaluation.  The
        # placement loop only fails when the shooter is at the edge, which the
        # ranges above prevent, so this is a guard, not a normal path.
        raise RuntimeError(f"map seed {map_seed} produced no enemies")
    obstacles = _place_obstacles(
        rng,
        obstacle_count,
        shooter,
        enemies,
        friends,
        dense=dense,
    )
    if difficulty == "normal":
        obstacles = _clear_corridor(shooter, enemies, friends, obstacles)

    shooter_px = world_to_pixel(*shooter)
    targets = tuple(
        ShotTarget(
            x=world_to_pixel(*point)[0],
            y=world_to_pixel(*point)[1],
            radius_px=SOLDIER_RADIUS * PX_PER_UNIT,
            friendly=False,
        )
        for point in enemies
    ) + tuple(
        ShotTarget(
            x=world_to_pixel(*point)[0],
            y=world_to_pixel(*point)[1],
            radius_px=SOLDIER_RADIUS * PX_PER_UNIT,
            friendly=True,
        )
        for point in friends
    )
    context = ShotContext(
        shooter_px=shooter_px,
        origin_px=ORIGIN_PX,
        facing=facing,
        targets=targets,
        obstacles=tuple(
            ShotObstacle(
                x=world_to_pixel(ox, oy)[0],
                y=world_to_pixel(ox, oy)[1],
                r=radius * PX_PER_UNIT,
            )
            for ox, oy, radius in obstacles
        ),
    )
    state_id = f"{split}-{index:04d}-{map_seed}"
    if difficulty != "normal":
        state_id = f"{split}-{difficulty}-{index:04d}-{map_seed}"
    return BenchmarkState(
        state_id=state_id,
        split=split,
        map_seed=map_seed,
        context=context,
        enemies=len(enemies),
        friends=len(friends),
        obstacles=len(obstacles),
    )


def generate_benchmark(
    count: int,
    *,
    split: str = "id",
    seed: int = 0,
    split_offset: int = 0,
    difficulty: str = "normal",
) -> list[BenchmarkState]:
    """Deterministic states: same ``(count, split, seed)`` gives same states."""
    if count < 1:
        return []
    states: list[BenchmarkState] = []
    for index in range(count):
        map_seed = seed * 1_000_003 + split_offset * 100_003 + index * 1009
        states.append(
            generate_state(
                map_seed,
                split=split,
                index=index,
                difficulty=difficulty,
            )
        )
    return states
