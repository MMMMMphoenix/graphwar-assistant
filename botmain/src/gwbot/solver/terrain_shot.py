"""Terrain-remodelling candidates (plan 5.7).

Kill shots aim at soldiers; terrain shots aim at the terrain itself.  The
client removes a radius-12 px disc where a shot stops and never damages
soldiers with that explosion, so a terrain shot can open or widen a firing
lane, or shave covering terrain.  This module builds that second kind of
candidate and keeps it strictly separate from :func:`solve_shots`: callers
print its list next to, never mixed into, the kill recommendations.

Pipeline
--------
1. :func:`terrain_targets` samples the shooter-facing edge of every terrain
   disc, keeps points where that disc is the first collision along the ray,
   and ranks discs that block a straight line from one of our soldiers to an
   enemy.
2. One focused GA per target searches curves whose end point lands on the
   sampled edge (:class:`TerrainEvaluator` scores proximity and friendly fire
   only; terrain value is too expensive for the search loop).
3. Pooled finalists are replayed exactly, checked against the crater
   tolerance and the output hard constraints, and scored with
   :func:`terrain_value` on the pre-shot mask.

Terrain value is a first-version *geometric proxy* (plan 5.7).  For every
pair (our soldier ``u``, enemy ``i``) it compares the straight shot ``u -> i``
before and after the crater:

* a lane that was blocked by terrain and becomes open is worth the enemy's
  weight (``our_lane_gain``);
* the reverse lane ``i -> u`` that becomes open is charged at
  ``exposure_penalty`` times our soldier's weight;
* partial carving (terrain depth reduced, lane still blocked) earns
  ``partial_effect_weight`` times the removed fraction (0.1 by default),
  which is the multi-shot "digging" value; it can never outrank a real
  opening.

Both directions see the same segment, so an opened corridor is symmetric.
With the default unit weights and ``exposure_penalty=0.75`` a symmetric
corridor nets ``+0.25``; raise the penalty above ``our_lane_gain`` for the
conservative posture in the plan.  Discovery probabilities, complex-shot
simplification and turn order are not modelled yet, so the panel prints the
breakdown and the human decides.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

import numpy as np

from gwbot.sim import (
    ShotContext,
    ShotTarget,
    Trajectory,
    obstacle_mask,
    simulate,
)
from gwbot.sim.terrain import (
    apply_crater,
    crater_removed_px,
    plane_to_capture,
)

from .families import POLY_COEFF_BOUND, Family, Genome, repair
from .ga import GAConfig, GeneticSolver
from .legality import genome_problems, trajectory_problems
from .objective import Evaluation
from .pool import CandidatePool

# Key of the current shooter in "our soldier" pairs.  Friendly soldiers that
# are present in ``ShotContext.targets`` use their target index instead.
OUR_SHOOTER_KEY = -1

_LANE_SAMPLE_PX = 0.5


@dataclass(frozen=True)
class TerrainConfig:
    """Sampling, search and value settings for terrain shots."""

    time_budget_s: float = 2.0
    generations: int = 30
    population_size: int = 50
    top_k: int = 3
    seed: int = 0
    samples_per_obstacle: int = 8
    spread_rad: float = math.radians(75.0)
    max_targets: int = 6
    target_tolerance_px: float = 2.0
    exact_reserve_s: float = 0.25
    exact_candidates: int = 8
    shape_tolerance: float = 1.0
    max_expression_chars: int = 240
    allow_friendly: bool = False
    crater_radius_px: int = 12
    our_lane_gain: float = 1.0
    exposure_penalty: float = 0.75
    partial_effect_weight: float = 0.1

    def validate(self) -> None:
        if self.time_budget_s <= 0:
            raise ValueError("time_budget_s must be positive")
        if self.generations < 1 or self.population_size < 2:
            raise ValueError("generations and population_size are too small")
        if self.top_k < 1:
            raise ValueError("top_k must be at least 1")
        if self.samples_per_obstacle < 1 or self.max_targets < 1:
            raise ValueError("samples_per_obstacle and max_targets must be positive")
        if not 0.0 < self.spread_rad < math.pi:
            raise ValueError("spread_rad must be in (0, pi)")
        if self.target_tolerance_px < 0:
            raise ValueError("target_tolerance_px must be non-negative")
        if self.exact_reserve_s < 0 or self.exact_candidates < 1:
            raise ValueError("invalid exact-check settings")
        if self.shape_tolerance < 0:
            raise ValueError("shape_tolerance must be non-negative")
        if self.crater_radius_px < 0:
            raise ValueError("crater_radius_px must be non-negative")
        if self.our_lane_gain < 0 or self.exposure_penalty < 0:
            raise ValueError("lane weights must be non-negative")
        if not 0.0 <= self.partial_effect_weight <= 1.0:
            raise ValueError("partial_effect_weight must be in [0, 1]")


@dataclass(frozen=True)
class TerrainTarget:
    """One sampled point on the edge of a terrain disc, in capture pixels."""

    obstacle_index: int
    point_px: tuple[float, float]
    priority: float = 0.0
    # Enemy indices whose straight lane from one of our soldiers this disc
    # blocks.  Used for ranking and for aiming the samples.
    blocking: tuple[int, ...] = ()


@dataclass(frozen=True)
class TerrainValue:
    """Counterfactual value of one crater, in the lane proxy above."""

    value: float
    our_effect: float
    exposure_effect: float
    opened_our: tuple[tuple[int, int], ...] = ()
    opened_exposure: tuple[tuple[int, int], ...] = ()
    removed_px: int = 0

    @classmethod
    def zero(cls) -> "TerrainValue":
        return cls(0.0, 0.0, 0.0)


@dataclass
class TerrainCandidate:
    genome: Genome
    evaluation: Evaluation
    trajectory: Trajectory
    target: TerrainTarget
    target_distance_px: float
    expression: str
    value: TerrainValue
    problems: tuple[str, ...] = ()

    @property
    def legal(self) -> bool:
        return not self.problems


@dataclass(frozen=True)
class TerrainRunStats:
    target: TerrainTarget
    generations: int
    evaluations: int
    elapsed_s: float
    stop_reason: str


@dataclass
class TerrainSolution:
    candidates: list[TerrainCandidate] = field(default_factory=list)
    targets: list[TerrainTarget] = field(default_factory=list)
    runs: list[TerrainRunStats] = field(default_factory=list)
    elapsed_s: float = 0.0
    evaluations: int = 0
    generations: int = 0
    exact_checked: int = 0
    stop_reason: str = "generations"

    @property
    def best(self) -> TerrainCandidate | None:
        return self.candidates[0] if self.candidates else None


# --- geometry -------------------------------------------------------------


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


def _disc_entry_t(
    start: tuple[float, float],
    end: tuple[float, float],
    center: tuple[float, float],
    radius: float,
) -> float | None:
    """Parameter in [0, 1] where the segment first enters the disc."""
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    a = dx * dx + dy * dy
    if a < 1e-12:
        return None
    fx = start[0] - center[0]
    fy = start[1] - center[1]
    b = 2.0 * (fx * dx + fy * dy)
    c = fx * fx + fy * fy - radius * radius
    discriminant = b * b - 4.0 * a * c
    if discriminant < 0.0:
        return None
    root = math.sqrt(discriminant)
    t = (-b - root) / (2.0 * a)
    if t < 0.0:
        # The segment starts inside this disc.  The game never tests the
        # start point, so treat the disc as reached at once.
        t = 0.0
    if t > 1.0 + 1e-9:
        return None
    return max(0.0, min(1.0, t))


def _first_disc_on_segment(
    start: tuple[float, float],
    end: tuple[float, float],
    discs: list[tuple[float, float, float]],
) -> int | None:
    """Index of the first disc the segment enters, or ``None``."""
    best_t = math.inf
    best_index: int | None = None
    for index, (cx, cy, radius) in enumerate(discs):
        t = _disc_entry_t(start, end, (cx, cy), radius)
        if t is not None and t < best_t - 1e-12:
            best_t = t
            best_index = index
    return best_index


def _segment_disc_near_point(
    start: tuple[float, float],
    end: tuple[float, float],
    center: tuple[float, float],
    radius: float,
) -> tuple[float, float] | None:
    t = _disc_entry_t(start, end, center, radius)
    if t is None:
        return None
    return (
        start[0] + t * (end[0] - start[0]),
        start[1] + t * (end[1] - start[1]),
    )


def _first_hit_on_ray(
    start: tuple[float, float],
    point: tuple[float, float],
    discs: list[tuple[float, float, float]],
) -> int | None:
    return _first_disc_on_segment(start, point, discs)


def _spread_angles(bases: list[float], spread: float) -> list[float]:
    """Exact base angles first, then ever-wider offsets around each."""
    offsets = (0.0, -0.5 * spread, 0.5 * spread, -spread, spread)
    angles: list[float] = []
    for base in bases:
        for offset in offsets:
            angles.append(base + offset)
    return angles


def _solid_fraction(
    context: ShotContext,
    start: tuple[float, float],
    end: tuple[float, float],
    mask: np.ndarray | None,
) -> float:
    """Fraction of the segment that lands on solid terrain (0 when no mask)."""
    if mask is None:
        return 0.0
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return 0.0
    count = max(2, int(math.ceil(length / _LANE_SAMPLE_PX)) + 1)
    ts = np.linspace(0.0, 1.0, count)
    px = start[0] + ts * dx
    py = start[1] + ts * dy
    ix = np.trunc(px - context.plane_left).astype(np.int64)
    iy = np.trunc(py - context.plane_top).astype(np.int64)
    height, width = mask.shape
    inside = (ix >= 0) & (ix < width) & (iy >= 0) & (iy < height)
    if not inside.any():
        return 0.0
    solid = mask[iy[inside], ix[inside]] > 0
    return float(np.count_nonzero(solid)) / float(count)


# --- straight-line lane probes -------------------------------------------


@dataclass(frozen=True)
class _Soldier:
    key: int
    x: float
    y: float
    weight: float
    radius_px: float


def _our_soldiers(context: ShotContext) -> tuple[_Soldier, ...]:
    shooter = _Soldier(
        key=OUR_SHOOTER_KEY,
        x=context.shooter_px[0],
        y=context.shooter_px[1],
        weight=1.0,
        radius_px=context.rules.soldier_radius_px,
    )
    allies = tuple(
        _Soldier(
            key=index,
            x=target.x,
            y=target.y,
            weight=target.weight,
            radius_px=target.radius_px,
        )
        for index, target in enumerate(context.targets)
        if target.friendly
    )
    return (shooter, *allies)


def _enemies(context: ShotContext) -> list[tuple[int, ShotTarget]]:
    return [
        (index, target)
        for index, target in enumerate(context.targets)
        if not target.friendly
    ]


def _straight_genome(
    start: tuple[float, float],
    facing: int,
    target: tuple[float, float],
    context: ShotContext,
) -> Genome | None:
    rules = context.rules
    dx = facing * (target[0] - start[0]) / rules.px_per_unit
    dy = (start[1] - target[1]) / rules.px_per_unit
    if dx <= 0.5:
        return None
    slope = dy / dx
    if not math.isfinite(slope):
        return None
    return Genome(Family.POLY, (float(slope),), 1)


def _lane_hits(
    context: ShotContext,
    start: tuple[float, float],
    facing: int,
    target: tuple[float, float],
    entries: list[tuple[tuple[str, int], ShotTarget]],
    mask: np.ndarray | None,
) -> set[tuple[str, int]] | None:
    """Keys of the soldiers a straight shot from ``start`` passes through.

    ``None`` means the target is behind the shooter and the straight lane does
    not exist.
    """
    genome = _straight_genome(start, facing, target, context)
    if genome is None:
        return None
    lane_context = ShotContext(
        shooter_px=start,
        origin_px=context.origin_px,
        facing=facing,
        targets=tuple(target for _key, target in entries),
        obstacles=context.obstacles,
        rules=context.rules,
    )
    trajectory = simulate(
        genome.evaluate,
        lane_context,
        exact=True,
        mask=mask,
        scalar=genome.evaluate_scalar,
    )
    return {entries[hit.target][0] for hit in trajectory.hits}


def _our_lane_open(
    context: ShotContext,
    ours: tuple[_Soldier, ...],
    soldier: _Soldier,
    enemy_index: int,
    mask: np.ndarray | None,
) -> bool:
    """Can this soldier reach the enemy with a straight shot, without friend fire?"""
    entries: list[tuple[tuple[str, int], ShotTarget]] = []
    for index, target in enumerate(context.targets):
        if index == soldier.key:
            continue
        kind = "enemy" if not target.friendly else "our"
        entries.append(((kind, index), target))
    if soldier.key != OUR_SHOOTER_KEY:
        # The current shooter is not part of ShotContext.targets; add it as a
        # friendly obstacle for lanes seen from an ally.
        entries.append(
            (
                ("our", OUR_SHOOTER_KEY),
                ShotTarget(
                    x=context.shooter_px[0],
                    y=context.shooter_px[1],
                    radius_px=context.rules.soldier_radius_px,
                    friendly=True,
                ),
            )
        )
    enemy = context.targets[enemy_index]
    hits = _lane_hits(
        context,
        (soldier.x, soldier.y),
        context.facing,
        (enemy.x, enemy.y),
        entries,
        mask,
    )
    if hits is None:
        return False
    return ("enemy", enemy_index) in hits and not any(
        kind == "our" for kind, _index in hits
    )


def _exposure_lane_open(
    context: ShotContext,
    ours: tuple[_Soldier, ...],
    soldier: _Soldier,
    enemy_index: int,
    mask: np.ndarray | None,
) -> bool:
    """Can this enemy hit this soldier with a straight shot?"""
    enemy = context.targets[enemy_index]
    entries = [
        (
            ("our", other.key),
            ShotTarget(
                x=other.x,
                y=other.y,
                radius_px=other.radius_px,
                friendly=False,
            ),
        )
        for other in ours
    ]
    hits = _lane_hits(
        context,
        (enemy.x, enemy.y),
        -context.facing,
        (soldier.x, soldier.y),
        entries,
        mask,
    )
    if hits is None:
        return False
    return ("our", soldier.key) in hits


class LaneBaseline:
    """Straight-line lane states on a given terrain mask.

    ``our[(u, i)]`` is the lane from our soldier ``u`` (key
    :data:`OUR_SHOOTER_KEY` for the current shooter, otherwise the target
    index) to enemy ``i``.  ``exposure`` uses the same keys but records
    whether enemy ``i`` can hit ``u``.  The solid fraction is
    direction-independent and stored in both tuples.
    """

    def __init__(
        self,
        context: ShotContext,
        mask: np.ndarray | None = None,
    ) -> None:
        self.context = context
        self.mask = obstacle_mask(context) if mask is None else mask
        self.ours = _our_soldiers(context)
        self.enemies = _enemies(context)
        self.our: dict[tuple[int, int], tuple[bool, float]] = {}
        self.exposure: dict[tuple[int, int], tuple[bool, float]] = {}
        for soldier in self.ours:
            for enemy_index, _enemy in self.enemies:
                our_open, exposure_open, solid = self._compute(
                    soldier, enemy_index, self.mask
                )
                self.our[(soldier.key, enemy_index)] = (our_open, solid)
                self.exposure[(soldier.key, enemy_index)] = (
                    exposure_open,
                    solid,
                )

    def _compute(
        self,
        soldier: _Soldier,
        enemy_index: int,
        mask: np.ndarray | None,
    ) -> tuple[bool, bool, float]:
        """Lane state on ``mask`` without touching the stored baseline."""
        enemy = self.context.targets[enemy_index]
        solid = _solid_fraction(
            self.context,
            (soldier.x, soldier.y),
            (enemy.x, enemy.y),
            mask,
        )
        our_open = _our_lane_open(
            self.context, self.ours, soldier, enemy_index, mask
        )
        exposure_open = _exposure_lane_open(
            self.context, self.ours, soldier, enemy_index, mask
        )
        return our_open, exposure_open, solid

    def recompute(
        self,
        keys: list[tuple[int, int]],
        mask: np.ndarray | None,
    ) -> dict[tuple[int, int], tuple[bool, bool, float]]:
        """Recompute the selected pairs on ``mask`` (a crater's post mask)."""
        soldiers = {soldier.key: soldier for soldier in self.ours}
        return {
            key: self._compute(soldiers[key[0]], key[1], mask) for key in keys
        }

    def pairs_near(
        self,
        point: tuple[float, float],
        reach_px: float,
    ) -> list[tuple[int, int]]:
        """Pairs whose straight segment passes within ``reach_px`` of ``point``."""
        soldiers = {soldier.key: soldier for soldier in self.ours}
        affected: list[tuple[int, int]] = []
        for key in self.our:
            soldier = soldiers[key[0]]
            enemy = self.context.targets[key[1]]
            distance = _distance_point_segment(
                point[0],
                point[1],
                soldier.x,
                soldier.y,
                enemy.x,
                enemy.y,
            )
            if distance <= reach_px:
                affected.append(key)
        return affected


def terrain_value(
    context: ShotContext,
    crater_px: tuple[int, int],
    config: TerrainConfig | None = None,
    *,
    baseline: LaneBaseline | None = None,
    mask: np.ndarray | None = None,
) -> TerrainValue:
    """Counterfactual lane value of a crater (plane-bitmap coordinates)."""
    cfg = config or TerrainConfig()
    pre_mask = obstacle_mask(context) if mask is None else mask
    if pre_mask is None:
        return TerrainValue.zero()
    base = baseline if baseline is not None else LaneBaseline(context, pre_mask)
    post_mask = apply_crater(pre_mask, crater_px, cfg.crater_radius_px)
    crater_capture = plane_to_capture(context, crater_px)
    reach = (
        cfg.crater_radius_px + context.rules.obstacle_margin_px + 1.0
    )
    affected = base.pairs_near(crater_capture, reach)
    after = base.recompute(affected, post_mask) if affected else {}

    weights_enemy = {index: target.weight for index, target in base.enemies}
    weights_our = {soldier.key: soldier.weight for soldier in base.ours}

    opened_our: list[tuple[int, int]] = []
    opened_exposure: list[tuple[int, int]] = []
    our_effect = 0.0
    exposure_effect = 0.0

    for key, (open_before, solid_before) in base.our.items():
        if solid_before <= 0.0:
            continue
        open_after, solid_after = (
            (after[key][0], after[key][2])
            if key in after
            else (open_before, solid_before)
        )
        if open_after and not open_before:
            effect = 1.0
            opened_our.append(key)
        else:
            effect = cfg.partial_effect_weight * max(
                0.0, (solid_before - solid_after) / solid_before
            )
        if effect > 0.0:
            our_effect += weights_enemy[key[1]] * effect

    for key, (open_before, solid_before) in base.exposure.items():
        if solid_before <= 0.0:
            continue
        open_after, solid_after = (
            (after[key][1], after[key][2])
            if key in after
            else (open_before, solid_before)
        )
        if open_after and not open_before:
            effect = 1.0
            opened_exposure.append(key)
        else:
            effect = cfg.partial_effect_weight * max(
                0.0, (solid_before - solid_after) / solid_before
            )
        if effect > 0.0:
            exposure_effect += weights_our[key[0]] * effect

    return TerrainValue(
        value=cfg.our_lane_gain * our_effect
        - cfg.exposure_penalty * exposure_effect,
        our_effect=our_effect,
        exposure_effect=exposure_effect,
        opened_our=tuple(opened_our),
        opened_exposure=tuple(opened_exposure),
        removed_px=crater_removed_px(pre_mask, crater_px, cfg.crater_radius_px),
    )


# --- target sampling ------------------------------------------------------


def terrain_targets(
    context: ShotContext,
    config: TerrainConfig | None = None,
) -> list[TerrainTarget]:
    """Deterministic short list of shooter-facing terrain edge points."""
    cfg = config or TerrainConfig()
    cfg.validate()
    if not context.obstacles:
        return []
    mask = obstacle_mask(context)
    if mask is None:
        return []
    rules = context.rules
    discs = [
        (obstacle.x, obstacle.y, obstacle.r + rules.obstacle_margin_px)
        for obstacle in context.obstacles
    ]
    ours = _our_soldiers(context)
    enemies = _enemies(context)
    if not enemies:
        return []

    shooter = context.shooter_px
    blocking: list[set[int]] = [set() for _ in discs]
    shooter_blocking: list[set[int]] = [set() for _ in discs]
    for soldier in ours:
        for enemy_index, enemy in enemies:
            first = _first_hit_on_ray(
                (soldier.x, soldier.y), (enemy.x, enemy.y), discs
            )
            if first is None:
                continue
            blocking[first].add(enemy_index)
            if soldier.key == OUR_SHOOTER_KEY:
                shooter_blocking[first].add(enemy_index)

    height, width = mask.shape
    plane_left = context.plane_left
    plane_top = context.plane_top
    samples: list[
        tuple[float, float, int, tuple[float, float], tuple[int, ...]]
    ] = []
    for index, (cx, cy, radius) in enumerate(discs):
        if radius <= 0.0:
            continue
        bases = [math.atan2(shooter[1] - cy, shooter[0] - cx)]
        for enemy_index in sorted(shooter_blocking[index]):
            enemy = context.targets[enemy_index]
            lane_point = _segment_disc_near_point(
                shooter, (enemy.x, enemy.y), (cx, cy), radius
            )
            if lane_point is not None:
                bases.append(math.atan2(lane_point[1] - cy, lane_point[0] - cx))

        priority = sum(context.targets[i].weight for i in blocking[index])
        blocking_tuple = tuple(sorted(blocking[index]))
        seen_angles: list[float] = []
        accepted = 0
        for angle in _spread_angles(bases, cfg.spread_rad):
            duplicate = any(
                abs(math.atan2(math.sin(angle - other), math.cos(angle - other)))
                < 1e-3
                for other in seen_angles
            )
            if duplicate:
                continue
            seen_angles.append(angle)
            px = cx + radius * math.cos(angle)
            py = cy + radius * math.sin(angle)
            if context.facing * (px - shooter[0]) <= 0.5:
                continue
            if not (0.0 <= px - plane_left < width and 0.0 <= py - plane_top < height):
                continue
            if _first_hit_on_ray(shooter, (px, py), discs) != index:
                continue
            # A previous crater can remove this face while the stale disc
            # stays in the list; require solid terrain near the sample.
            ix = int(px - plane_left)
            iy = int(py - plane_top)
            if not mask[max(0, iy - 1) : iy + 2, max(0, ix - 1) : ix + 2].any():
                continue
            if any(
                math.hypot(px - other[0], py - other[1]) < 0.75
                for _pr, _di, _oi, other, _bl in samples
            ):
                continue
            distance = math.hypot(px - shooter[0], py - shooter[1])
            samples.append(
                (priority, distance, index, (px, py), blocking_tuple)
            )
            accepted += 1
            if accepted >= cfg.samples_per_obstacle:
                break

    samples.sort(key=lambda row: (-row[0], row[1], row[2], row[3]))
    return [
        TerrainTarget(
            obstacle_index=index,
            point_px=point,
            priority=priority,
            blocking=blocking_tuple,
        )
        for priority, _distance, index, point, blocking_tuple in samples[
            : cfg.max_targets
        ]
    ]


def terrain_seeds(
    context: ShotContext,
    target: TerrainTarget,
) -> list[Genome]:
    """Straight and shallow-curve genomes that pass through the edge point."""
    rules = context.rules
    dx = (
        context.facing
        * (target.point_px[0] - context.shooter_px[0])
        / rules.px_per_unit
    )
    dy = (context.shooter_px[1] - target.point_px[1]) / rules.px_per_unit
    if dx <= 1e-3:
        return []
    seeds: list[Genome] = []
    slope = dy / dx
    if math.isfinite(slope) and abs(slope) <= POLY_COEFF_BOUND:
        seeds.append(Genome(Family.POLY, (float(slope),), 1))
    for curvature in (0.02, -0.02, 0.05, -0.05, 0.1, -0.1):
        linear = (dy - curvature * dx * dx) / dx
        if math.isfinite(linear) and abs(linear) <= POLY_COEFF_BOUND:
            seeds.append(repair(Genome(Family.POLY, (linear, curvature), 2)))
    for frequency in (0.2, 0.4, 0.8):
        for phase in (0.0, 0.35, -0.35):
            denominator = math.sin(frequency * dx + phase) - math.sin(phase)
            if abs(denominator) < 1e-4:
                continue
            amplitude = dy / denominator
            if math.isfinite(amplitude) and abs(amplitude) <= 20.0:
                seeds.append(
                    repair(Genome(Family.SIN, (amplitude, frequency, phase)))
                )
    unique: dict[str, Genome] = {}
    for genome in seeds:
        unique.setdefault(genome.expression(), genome)
    return list(unique.values())


# --- search and verification ---------------------------------------------


def _score_trajectory(
    context: ShotContext,
    genome: Genome,
    trajectory: Trajectory,
    target: TerrainTarget,
    config: TerrainConfig,
) -> Evaluation:
    distance = math.inf
    if trajectory.crater_px is not None:
        crater = plane_to_capture(context, trajectory.crater_px)
        distance = math.hypot(
            crater[0] - target.point_px[0], crater[1] - target.point_px[1]
        )

    enemy_hits: list[int] = []
    friendly_hits = 0
    for hit in trajectory.hits:
        if context.targets[hit.target].friendly:
            friendly_hits += 1
        else:
            enemy_hits.append(hit.target)

    if trajectory.stop_reason == "obstacle" and distance <= config.target_tolerance_px:
        score = 500.0 - distance
    elif trajectory.stop_reason == "obstacle":
        score = 150.0 - (distance if math.isfinite(distance) else 0.0)
    elif trajectory.stop_reason == "bounds":
        score = -150.0 - 0.5 * (distance if math.isfinite(distance) else 0.0)
    else:
        score = -500.0
    score -= 500.0 * friendly_hits
    score += 15.0 * len(enemy_hits)
    score -= 0.5 * genome.complexity

    return Evaluation(
        score=float(score),
        hit_set=tuple(enemy_hits),
        friendly_hits=friendly_hits,
        obstacle_hits=1 if trajectory.stop_reason == "obstacle" else 0,
        out_of_bounds=1.0 if trajectory.stop_reason == "bounds" else 0.0,
        finite=trajectory.stop_reason != "nan",
        complexity=genome.complexity,
        detail={
            "target_distance_px": float(distance),
            "stop_reason_code": {
                "obstacle": 0.0,
                "bounds": 1.0,
                "nan": 2.0,
                "max_steps": 3.0,
                "steep": 4.0,
            }.get(trajectory.stop_reason, 5.0),
            "steps": float(trajectory.steps),
        },
    )


class TerrainEvaluator:
    """Search fitness: how close does the crater land to the sampled edge?"""

    def __init__(
        self,
        context: ShotContext,
        target: TerrainTarget,
        config: TerrainConfig | None = None,
        *,
        exact: bool = False,
        mask: np.ndarray | None = None,
    ) -> None:
        self.context = context
        self.target = target
        self.config = config or TerrainConfig()
        self.exact = exact
        self._mask = obstacle_mask(context) if mask is None else mask

    def evaluate(self, genome: Genome) -> Evaluation:
        evaluation, _trajectory = self.evaluate_with_trajectory(genome)
        return evaluation

    def evaluate_with_trajectory(
        self, genome: Genome
    ) -> tuple[Evaluation, Trajectory]:
        trajectory = simulate(
            genome.evaluate,
            self.context,
            exact=self.exact,
            mask=self._mask,
            scalar=genome.evaluate_scalar,
        )
        return (
            _score_trajectory(
                self.context, genome, trajectory, self.target, self.config
            ),
            trajectory,
        )


def _nearest_target(
    context: ShotContext,
    targets: list[TerrainTarget],
    crater_px: tuple[int, int],
) -> tuple[TerrainTarget, float]:
    crater = plane_to_capture(context, crater_px)
    best = min(
        targets,
        key=lambda target: math.hypot(
            target.point_px[0] - crater[0], target.point_px[1] - crater[1]
        ),
    )
    distance = math.hypot(
        best.point_px[0] - crater[0], best.point_px[1] - crater[1]
    )
    return best, distance


def _verify_candidate(
    context: ShotContext,
    genome: Genome,
    targets: list[TerrainTarget],
    pre_mask: np.ndarray,
    baseline: LaneBaseline,
    config: TerrainConfig,
) -> TerrainCandidate | None:
    trajectory = simulate(
        genome.evaluate,
        context,
        exact=True,
        mask=pre_mask,
        scalar=genome.evaluate_scalar,
    )
    if trajectory.crater_px is None:
        return None
    target, distance = _nearest_target(context, targets, trajectory.crater_px)
    evaluation = _score_trajectory(context, genome, trajectory, target, config)

    problems: list[str] = []
    if trajectory.stop_reason != "obstacle":
        problems.append(
            f"shot stops on {trajectory.stop_reason} instead of terrain"
        )
    if distance > config.target_tolerance_px:
        problems.append(
            f"crater is {distance:.2f} px from the nearest terrain target"
        )
    problems.extend(
        genome_problems(
            genome, context, max_chars=config.max_expression_chars
        )
    )
    problems.extend(
        trajectory_problems(
            trajectory,
            friendly_hits=evaluation.friendly_hits,
            allow_friendly=config.allow_friendly,
        )
    )

    if trajectory.stop_reason == "obstacle":
        value = terrain_value(
            context,
            trajectory.crater_px,
            config,
            baseline=baseline,
            mask=pre_mask,
        )
    else:
        value = TerrainValue.zero()

    return TerrainCandidate(
        genome=genome,
        evaluation=evaluation,
        trajectory=trajectory,
        target=target,
        target_distance_px=distance,
        expression=genome.expression_at(context.shooter_facing_x),
        value=value,
        problems=tuple(problems),
    )


def _combine_stop_reason(runs: list[TerrainRunStats]) -> str:
    if not runs:
        return "no_targets"
    reasons = {run.stop_reason for run in runs}
    if "time_budget" in reasons:
        return "time_budget"
    if "max_evaluations" in reasons:
        return "max_evaluations"
    if reasons == {"generations"}:
        return "generations"
    return ",".join(sorted(reasons))


def solve_terrain_shots(
    context: ShotContext,
    config: TerrainConfig | None = None,
) -> TerrainSolution:
    """Search, verify and return terrain-remodelling candidates.

    The result is deliberately separate from :func:`solve_shots`: a terrain
    candidate is not a kill recommendation, and the caller should print the
    two lists apart and let the human choose.
    """
    cfg = config or TerrainConfig()
    cfg.validate()
    start = time.perf_counter()

    targets = terrain_targets(context, cfg)
    if not targets:
        reason = "no_obstacles" if not context.obstacles else "no_targets"
        return TerrainSolution(
            targets=[],
            elapsed_s=time.perf_counter() - start,
            stop_reason=reason,
        )
    pre_mask = obstacle_mask(context)
    if pre_mask is None:
        return TerrainSolution(
            targets=targets,
            elapsed_s=time.perf_counter() - start,
            stop_reason="no_obstacles",
        )

    baseline = LaneBaseline(context, pre_mask)
    budget = cfg.time_budget_s
    reserve = min(cfg.exact_reserve_s, 0.4 * budget)
    search_budget = max(0.02, budget - reserve)
    slice_s = max(0.001, search_budget / len(targets))

    pool = CandidatePool(shape_tolerance=cfg.shape_tolerance)
    runs: list[TerrainRunStats] = []
    for index, target in enumerate(targets):
        evaluator = TerrainEvaluator(
            context, target, cfg, exact=False, mask=pre_mask
        )
        seeds = terrain_seeds(context, target)
        ga_config = GAConfig(
            population_size=cfg.population_size,
            generations=cfg.generations,
            time_budget_s=slice_s,
            top_k=cfg.top_k,
            shape_tolerance=cfg.shape_tolerance,
            seed=cfg.seed + 1009 * index,
        )
        result = GeneticSolver(
            evaluator, config=ga_config, seeds=seeds
        ).run()
        pool.extend(
            result.top, subset=(target.obstacle_index,), source="terrain"
        )
        runs.append(
            TerrainRunStats(
                target=target,
                generations=result.generations,
                evaluations=result.evaluations,
                elapsed_s=result.elapsed_s,
                stop_reason=result.stop_reason,
            )
        )

    verified: list[TerrainCandidate] = []
    for pooled in pool.top(cfg.exact_candidates):
        candidate = _verify_candidate(
            context, pooled.genome, targets, pre_mask, baseline, cfg
        )
        if candidate is not None:
            verified.append(candidate)

    elapsed = time.perf_counter() - start
    legal = [candidate for candidate in verified if candidate.legal]
    if not legal:
        return TerrainSolution(
            candidates=[],
            targets=targets,
            runs=runs,
            elapsed_s=elapsed,
            evaluations=sum(run.evaluations for run in runs),
            generations=sum(run.generations for run in runs),
            exact_checked=len(verified),
            stop_reason="no_legal_candidate" if verified else "empty_pool",
        )

    legal.sort(
        key=lambda candidate: (
            -candidate.value.value,
            -len(candidate.value.opened_our),
            candidate.target_distance_px,
            candidate.expression,
        )
    )
    return TerrainSolution(
        candidates=legal[: cfg.top_k],
        targets=targets,
        runs=runs,
        elapsed_s=elapsed,
        evaluations=sum(run.evaluations for run in runs),
        generations=sum(run.generations for run in runs),
        exact_checked=len(verified),
        stop_reason=_combine_stop_reason(runs),
    )
