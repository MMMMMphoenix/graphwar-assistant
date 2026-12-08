"""Cheap algebraic seeds derived from the target positions.

The GA starts from a mix of seeds and random genomes.  Seeds do not have to be
perfect; they only need to put the population near plausible solutions so that
a two-second budget is not spent rediscovering the idea of a straight line.
All seeds pass through the shooter because the families are anchored at the
origin.
"""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np

from .families import (
    MAX_POLY_DEGREE,
    POLY_COEFF_BOUND,
    Family,
    Genome,
    repair,
)
from .objective import Target


def _ratio(numerator: float, denominator: float, limit: float) -> float | None:
    if abs(denominator) < 1e-4:
        return None
    value = numerator / denominator
    if not math.isfinite(value) or abs(value) > limit:
        return None
    return value


def algebraic_seeds(targets: Sequence[Target]) -> list[Genome]:
    """Build a handful of exact or near-exact candidates per enemy target."""
    seeds: list[Genome] = []
    for target in targets:
        if target.friendly:
            continue
        dx, dy = target.dx, target.dy

        slope = _ratio(dy, dx, 8.0)
        if slope is not None:
            seeds.append(repair(Genome(Family.POLY, (slope,), 1)))
        if abs(dx) > 1e-4:
            # Keep the curve exactly on the target while varying curvature:
            # c1 = (dy - c2 * dx^2) / dx.
            for curvature in (0.005, -0.005, 0.02, -0.02, 0.05, -0.05):
                linear = _ratio(dy - curvature * dx * dx, dx, 8.0)
                if linear is not None:
                    seeds.append(repair(Genome(Family.POLY, (linear, curvature), 2)))

        for frequency in (0.1, 0.2, 0.4, 0.8, 1.2):
            for phase in (0.0, 0.35, -0.35):
                denominator = math.sin(frequency * dx + phase) - math.sin(phase)
                amplitude = _ratio(dy, denominator, 20.0)
                if amplitude is not None:
                    seeds.append(repair(Genome(Family.SIN, (amplitude, frequency, phase))))

        for kink in (0.0, dx / 2.0, -dx / 2.0):
            denominator = abs(dx - kink) - abs(kink)
            amplitude = _ratio(dy, denominator, 20.0)
            if amplitude is not None:
                seeds.append(repair(Genome(Family.ABS, (amplitude, kink))))

        for growth in (0.1, -0.1, 0.25, -0.25):
            denominator = math.exp(growth * dx) - 1.0
            amplitude = _ratio(dy, denominator, 20.0)
            if amplitude is not None:
                seeds.append(repair(Genome(Family.EXP, (amplitude, growth, 0.0))))

    unique: dict[str, Genome] = {}
    for genome in seeds:
        unique.setdefault(genome.expression(), genome)
    return list(unique.values())


def poly_through(targets: Sequence[Target]) -> Genome | None:
    """A polynomial through every target in ``targets`` (anchored at 0).

    With k targets there are k unknown coefficients (x^1 .. x^k), so the
    Vandermonde system is square.  Two targets therefore give the exact
    ``a x + b x^2`` arc that passes through both; three give the cubic.  The
    seed is rejected when the system is singular (two targets at the same x)
    or a coefficient falls outside the family's bounds.
    """
    points = [
        target
        for target in targets
        if not target.friendly and abs(target.dx) > 1e-4
    ]
    points.sort(key=lambda target: target.dx)
    if len(points) < 2:
        return None
    points = points[:MAX_POLY_DEGREE]
    degree = len(points)
    matrix = np.asarray(
        [[target.dx**power for power in range(1, degree + 1)] for target in points],
        dtype=float,
    )
    values = np.asarray([target.dy for target in points], dtype=float)
    try:
        coefficients = np.linalg.solve(matrix, values)
    except np.linalg.LinAlgError:
        return None
    if not np.all(np.isfinite(coefficients)):
        return None
    if float(np.max(np.abs(coefficients))) > POLY_COEFF_BOUND:
        return None
    return repair(Genome(Family.POLY, tuple(float(c) for c in coefficients), degree))


def pair_arc_seeds(
    targets: Sequence[Target],
    *,
    max_pairs: int = 6,
) -> list[Genome]:
    """One-parameter cubic arcs passing exactly through pairs of close enemies.

    For any two forward enemies ``(x1, y1)`` and ``(x2, y2)``, sweeping the
    cubic coefficient ``c3`` and solving the 2x2 system for ``(c1, c2)`` gives
    a family of smooth curves that *all* pass dead-centre through both enemies
    while arching higher or lower to clear obstacles in between.  Pairs are
    prioritised by Euclidean proximity so nearby enemies are always tried first.
    """
    enemies = [
        target
        for target in targets
        if not target.friendly and target.dx > 0.5
    ]
    if len(enemies) < 2:
        return []

    pairs: list[tuple[float, Target, Target]] = []
    for i in range(len(enemies)):
        for j in range(i + 1, len(enemies)):
            a, b = enemies[i], enemies[j]
            if a.dx > b.dx:
                a, b = b, a
            if abs(b.dx - a.dx) < 0.25:
                continue
            dist = math.hypot(b.dx - a.dx, b.dy - a.dy)
            pairs.append((dist, a, b))
    pairs.sort(key=lambda item: item[0])

    seeds: list[Genome] = []
    c3_grid = (0.0, -0.001, 0.001, -0.003, 0.003, -0.007, 0.007, -0.015, 0.015)
    for _dist, e1, e2 in pairs[:max_pairs]:
        x1, y1 = e1.dx, e1.dy
        x2, y2 = e2.dx, e2.dy
        det = x1 * x2 * (x2 - x1)
        if abs(det) < 1e-6:
            continue
        x1_sq, x2_sq = x1 * x1, x2 * x2
        x1_cu, x2_cu = x1_sq * x1, x2_sq * x2
        for c3 in c3_grid:
            r1 = y1 - c3 * x1_cu
            r2 = y2 - c3 * x2_cu
            c1 = (r1 * x2_sq - r2 * x1_sq) / det
            c2 = (x1 * r2 - x2 * r1) / det
            if not (math.isfinite(c1) and math.isfinite(c2)):
                continue
            if abs(c1) > POLY_COEFF_BOUND or abs(c2) > POLY_COEFF_BOUND:
                continue
            if abs(c3) < 1e-12:
                seeds.append(repair(Genome(Family.POLY, (c1, c2), 2)))
            else:
                seeds.append(repair(Genome(Family.POLY, (c1, c2, c3), 3)))

    unique: dict[str, Genome] = {}
    for genome in seeds:
        unique.setdefault(genome.expression(), genome)
    return list(unique.values())


def subset_seeds(targets: Sequence[Target]) -> list[Genome]:
    """Seeds for a focused target subset: multi-target + simple arcs first."""
    seeds: list[Genome] = []
    through = poly_through(targets)
    if through is not None:
        seeds.append(through)
    seeds.extend(pair_arc_seeds(targets, max_pairs=3))
    seeds.extend(algebraic_seeds(targets))
    seeds.extend(ripple_seeds(targets))
    unique: dict[str, Genome] = {}
    for genome in seeds:
        unique.setdefault(genome.expression(), genome)
    return list(unique.values())


def terrain_clearance_seeds(
    targets: Sequence[Target], context
) -> list[Genome]:
    """Quadratic seeds that clear an obstacle on the straight line.

    For each enemy and each obstacle between the shooter and that enemy, fit
    ``y = c1*x + c2*x^2`` through the shooter (0,0), a point just above or
    below the obstacle, and the enemy.  These are short, human-readable
    curves; they give the GA a starting point when the direct line is blocked
    and a zero-hit line would otherwise look like the only legal candidate.
    """
    rules = context.rules
    ppu = rules.px_per_unit
    sx, sy = context.shooter_px
    facing = context.facing
    seeds: list[Genome] = []
    for target in targets:
        if target.friendly or target.dx <= 1.0:
            continue
        distance = target.dx
        for obstacle in context.obstacles:
            ox = facing * (obstacle.x - sx) / ppu
            oy = (sy - obstacle.y) / ppu
            radius = obstacle.r / ppu
            if not 0.5 < ox < distance - 0.5:
                continue
            line_y = target.dy * ox / distance
            if abs(line_y - oy) > radius + 0.25:
                continue
            for sign in (1.0, -1.0):
                # Multiple clearances matter: a curve that passes 1 unit above
                # the centre can still clip the disc on its way down.  The
                # exact pass in solve_shots keeps whichever one truly clears.
                for margin in (0.75, 1.5, 2.5, 4.0):
                    clear = oy + sign * (radius + margin)
                    if abs(clear) > 14.0:
                        continue
                    det = ox * distance * (distance - ox)
                    if abs(det) < 1e-6:
                        continue
                    c1 = (
                        clear * distance * distance
                        - ox * ox * target.dy
                    ) / det
                    c2 = (ox * target.dy - clear * distance) / det
                    seeds.append(
                        repair(Genome(Family.POLY, (c1, c2), 2))
                    )
                    # A cubic with two clearance waypoints clears the full
                    # width of a wide disc, where a single peak can still
                    # clip its shoulders.
                    x1 = ox - radius
                    x2 = ox + radius
                    if x1 > 0.4 and x2 < distance - 0.4:
                        matrix = np.array(
                            (
                                (x1, x1 * x1, x1 * x1 * x1),
                                (x2, x2 * x2, x2 * x2 * x2),
                                (
                                    distance,
                                    distance * distance,
                                    distance * distance * distance,
                                ),
                            ),
                            dtype=np.float64,
                        )
                        if abs(float(np.linalg.det(matrix))) > 1e-9:
                            c1c, c2c, c3c = np.linalg.solve(
                                matrix,
                                np.array((clear, clear, target.dy)),
                            )
                            seeds.append(
                                repair(
                                    Genome(
                                        Family.POLY,
                                        (float(c1c), float(c2c), float(c3c)),
                                        3,
                                    )
                                )
                            )
    unique: dict[str, Genome] = {}
    for genome in seeds:
        unique.setdefault(genome.expression(), genome)
    return list(unique.values())


def ripple_seeds(targets: Sequence[Target]) -> list[Genome]:
    """Trend-plus-ripple seeds: a broad arc with a small sine on top.

    Two shapes are generated.  The first keeps the trend anchored on one enemy
    and solves the linear coefficient so the *whole* curve, ripple included,
    passes through that enemy; the ripple then sweeps around it and can reach a
    second soldier at a neighbouring x.  The second fits a quadratic trend
    through two enemies exactly (with the ripple correction folded into the
    right-hand side), so a pair at different heights can be covered by a
    gently waving arc instead of a plain line or a single steep peak.
    """
    enemies = [
        target
        for target in targets
        if not target.friendly and target.dx > 1.0
    ]
    seeds: list[Genome] = []

    for target in enemies:
        dx, dy = target.dx, target.dy
        for curvature in (0.0, -0.02, 0.02):
            for amplitude in (0.6, 1.5):
                for frequency in (2.0, 4.0):
                    for phase in (0.0, math.pi / 2.0):
                        ripple = amplitude * (
                            math.sin(frequency * dx + phase) - math.sin(phase)
                        )
                        linear = _ratio(
                            dy - curvature * dx * dx - ripple, dx, 8.0
                        )
                        if linear is None:
                            continue
                        seeds.append(
                            repair(
                                Genome(
                                    Family.RIPPLE,
                                    (linear, curvature, amplitude, frequency, phase),
                                )
                            )
                        )

    forward = sorted(enemies, key=lambda target: target.dx)[:3]
    for first_index in range(len(forward)):
        for second_index in range(first_index + 1, len(forward)):
            first, second = forward[first_index], forward[second_index]
            for amplitude in (0.6, 1.5):
                for frequency in (2.0, 4.0):
                    for phase in (0.0, math.pi / 2.0):
                        right = np.array(
                            [
                                target.dy
                                - amplitude
                                * (
                                    math.sin(frequency * target.dx + phase)
                                    - math.sin(phase)
                                )
                                for target in (first, second)
                            ],
                            dtype=np.float64,
                        )
                        matrix = np.array(
                            [
                                [target.dx, target.dx * target.dx]
                                for target in (first, second)
                            ],
                            dtype=np.float64,
                        )
                        if abs(float(np.linalg.det(matrix))) < 1e-9:
                            continue
                        linear, curvature = np.linalg.solve(matrix, right)
                        if abs(float(linear)) > 8.0 or abs(float(curvature)) > 0.5:
                            continue
                        seeds.append(
                            repair(
                                Genome(
                                    Family.RIPPLE,
                                    (
                                        float(linear),
                                        float(curvature),
                                        amplitude,
                                        frequency,
                                        phase,
                                    ),
                                )
                            )
                        )

    unique: dict[str, Genome] = {}
    for genome in seeds:
        unique.setdefault(genome.expression(), genome)
    return list(unique.values())


def random_seed(rng: np.random.Generator, families: Sequence[Family]) -> Genome:
    family = families[int(rng.integers(0, len(families)))]
    from .families import random_genome

    return random_genome(family, rng)
