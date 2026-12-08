"""Cheap target-point repairs for near-miss GA candidates.

The GA often produces a curve that is close to the enemy but not within the
7 px hit radius, especially after a terrain detour or a coarse coefficient
step.  Re-fitting the family amplitude (or the linear coefficient for a
polynomial) so the curve passes exactly through the nearest unhit enemy is a
cheap way to turn those near misses into exact hits.  Every repair still goes
through ``repair`` and the caller's exact simulator; nothing is trusted
without verification.
"""

from __future__ import annotations

import math

from .families import Family, Genome, bounds, repair
from .objective import Target


def target_repairs(
    genome: Genome,
    targets: tuple[Target, ...],
    *,
    max_targets: int = 2,
) -> list[Genome]:
    """Return family-compatible genomes that pass through each target.

    Only the nearest few forward enemies are used; a repair that hits an
    enemy still has to survive the exact simulation and legality checks in
    ``solve_shots``.
    """
    enemies = [
        target
        for target in targets
        if not target.friendly and target.dx > 0.5
    ]
    # Prefer enemies the curve already comes closest to vertically, so a near
    # miss on a farther enemy is repaired instead of only snapping to the two
    # closest x-coordinates.
    def _miss_key(target: Target) -> tuple[float, float]:
        try:
            y_val = float(genome.evaluate_scalar(target.dx))
            if not math.isfinite(y_val):
                return (1e9, target.dx)
            return (abs(y_val - target.dy), target.dx)
        except Exception:  # noqa: BLE001
            return (1e9, target.dx)

    enemies.sort(key=_miss_key)
    repairs: list[Genome] = []
    seen: set[str] = set()
    for target in enemies[: max(0, max_targets)]:
        distance = target.dx
        dy = target.dy
        family = genome.family
        params = list(genome.params)

        if family is Family.POLY:
            degree = genome.degree or len(params)
            if degree < 1:
                continue
            params = params[:degree]
            params.extend([0.0] * (degree - len(params)))
            known = sum(
                params[index] * distance ** (index + 1)
                for index in range(1, degree)
            )
            params[0] = (dy - known) / distance
            if all(abs(value) < 1e-9 for value in params):
                # A perfectly flat line to a target at the same height is
                # legal; repair() otherwise replaces an all-zero genome.
                params[0] = 1e-6
            candidate = repair(
                Genome(Family.POLY, tuple(params), degree)
            )
        elif family is Family.SIN:
            if len(params) < 3:
                continue
            a, b, c = params[:3]
            denominator = math.sin(b * distance + c) - math.sin(c)
            if abs(denominator) < 1e-6:
                continue
            candidate = repair(
                Genome(Family.SIN, (dy / denominator, b, c))
            )
        elif family is Family.ABS:
            if len(params) < 2:
                continue
            _a, b = params[:2]
            denominator = abs(distance - b) - abs(b)
            if abs(denominator) < 1e-6:
                continue
            candidate = repair(Genome(Family.ABS, (dy / denominator, b)))
        elif family is Family.RIPPLE:
            if len(params) < 5:
                continue
            _c1, c2, amplitude, frequency, phase = params[:5]
            ripple = amplitude * (
                math.sin(frequency * distance + phase) - math.sin(phase)
            )
            c1 = (dy - c2 * distance * distance - ripple) / distance
            candidate = repair(
                Genome(
                    Family.RIPPLE,
                    (c1, c2, amplitude, frequency, phase),
                )
            )
        else:
            if len(params) < 3:
                continue
            _a, b, c = params[:3]
            denominator = math.exp(
                float(max(-50.0, min(50.0, b * (distance - c))))
            ) - math.exp(float(max(-50.0, min(50.0, -b * c))))
            if abs(denominator) < 1e-6:
                continue
            candidate = repair(
                Genome(Family.EXP, (dy / denominator, b, c))
            )

        key = candidate.expression()
        if key not in seen:
            seen.add(key)
            repairs.append(candidate)
    return repairs


def _param_steps(genome: Genome, index: int, span: float) -> tuple[float, ...]:
    """Return adaptive step sizes so high-degree coefficients get pixel-level control."""
    if genome.family is Family.POLY and index >= 1:
        # At a typical target distance dx ~ 15 units, c_k * dx^(k+1) amplifies
        # perturbations by 15^(k+1).  Scale steps down accordingly so we can
        # nudge a near-miss curve by 1-3 pixels instead of leaping off-screen.
        scale = 15.0 ** (index + 1)
        base_steps = (1.5 / scale, 0.4 / scale, 0.1 / scale, 0.025 / scale)
        return tuple(s for s in base_steps if s > 1e-12)
    if genome.family is Family.RIPPLE and index == 1:
        scale = 15.0 ** 2
        return (1.5 / scale, 0.4 / scale, 0.1 / scale, 0.025 / scale)
    return tuple(span * f for f in (0.015, 0.004, 0.001, 0.00025))


def coordinate_refine(
    evaluator,
    genome: Genome,
    *,
    rounds: int = 4,
) -> Genome:
    """Adaptive coordinate search around one genome using the fast evaluator.

    Only accepts a trial when the evaluator score strictly improves, and every
    returned genome still goes through the caller's exact verification.  Uses
    degree-aware step sizes so near-miss curves can be nudged by sub-pixel
    amounts onto the target without overshooting.
    """
    current = repair(genome)
    current_score = evaluator.evaluate(current).score
    for _round in range(max(0, rounds)):
        improved = False
        for index, (low, high) in enumerate(bounds(current)):
            span = high - low
            if span <= 0:
                continue
            accepted = False
            for step in _param_steps(current, index, span):
                for direction in (-1.0, 1.0):
                    params = list(current.params)
                    params[index] = min(
                        high, max(low, params[index] + direction * step)
                    )
                    trial = repair(
                        Genome(current.family, tuple(params), current.degree)
                    )
                    if trial.key() == current.key():
                        continue
                    evaluation = evaluator.evaluate(trial)
                    if evaluation.score > current_score + 1e-9:
                        current = trial
                        current_score = evaluation.score
                        improved = True
                        accepted = True
                        break
                if accepted:
                    break
        if not improved:
            break
    return current
