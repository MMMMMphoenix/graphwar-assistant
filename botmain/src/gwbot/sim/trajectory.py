"""Trajectory of one shot in normal function mode.

The game walks the graph forward from the soldier's edge in fixed x steps of
``0.01`` world units.  A step whose Euclidean length exceeds
``sqrt(0.001)`` is halved repeatedly; when the x step would fall below
``1e-5`` the shot ends.  At every sample it checks (a) every alive soldier
except the shooter, then (b) the terrain bitmap and the plane border.  The
first terrain or border contact ends the path.  Every shot then explodes at
its last valid sample and carves a radius-12 crater; the explosion removes
terrain only and does no splash damage.  Soldiers die only when the curve
itself passes within 7 px of them, possibly several and possibly teammates.

``simulate`` has two modes:

``exact=True``
    Replays the loop above one step at a time, including the halving.  Use it
    for the final candidates and for calibration tests.

``exact=False`` (default)
    Evaluates the whole base grid (0.01 steps) in one vectorised call.  This is
    identical to the exact path whenever no step needs halving (slope below
    about 3).  In steeper stretches the game inserts extra samples; the fast
    path skips them, reports ``steep=True``, and may miss a soldier or a thin
    terrain edge.  The GA uses this mode; finalists are re-checked exactly.

The curve argument is the *shooter-relative* function ``F(t)`` with
``F(0) == 0`` (the genome representation).  This is a parameterisation, not
the game's coordinate system: the game evaluates the typed expression at the
world x (mirrored for TEAM2), starts at the soldier's edge and vertically
anchors the curve there, so an additive constant is cancelled.  The text to
type is therefore ``F(x - x_shooter_facing)``, produced by
``Genome.expression_at``; both forms trace the same shot.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

import cv2
import numpy as np

from .context import ShotContext
from .rules import ShotRules

ScalarCurve = Callable[[float], float]
VectorCurve = Callable[[np.ndarray], np.ndarray]


@dataclass(frozen=True)
class TrajectoryHit:
    target: int
    step: int


@dataclass(frozen=True)
class Trajectory:
    """Sampled path in capture pixels plus the game's outcome.

    ``points`` always starts at the point where the shot leaves the soldier's
    circle.  For terrain/border contacts the last point is the contact sample;
    for steep/NaN/max-step endings it is the last valid sample.
    ``stop_index`` indexes ``points`` (``-1`` only for an empty path).
    """

    points: np.ndarray  # (n, 2), capture pixels
    start_angle: float
    stop_index: int
    stop_reason: str  # obstacle | bounds | steep | nan | max_steps
    hits: tuple[TrajectoryHit, ...]
    crater_px: tuple[int, int] | None
    steep: bool
    steps: int

    @property
    def stopped_by_obstacle(self) -> bool:
        return self.stop_reason == "obstacle"

    @property
    def endpoint_px(self) -> tuple[float, float]:
        point = self.points[-1]
        return float(point[0]), float(point[1])


def obstacle_mask(context: ShotContext) -> np.ndarray | None:
    """The terrain bitmap for this shot in the game's plane geometry.

    If ``context.terrain_mask`` is set it is authoritative and returned as is
    (do not mutate it); otherwise the perceived discs are rasterised.  The
    mask has the game's 450x770 plane geometry.  Returns ``None`` when there
    is no terrain, which lets the caller skip mask lookups.
    """
    if context.terrain_mask is not None:
        return context.terrain_mask
    if not context.obstacles:
        return None
    rules = context.rules
    mask = np.zeros((rules.plane_height_px, rules.plane_width_px), dtype=np.uint8)
    for obstacle in context.obstacles:
        cx = obstacle.x - context.plane_left
        cy = obstacle.y - context.plane_top
        radius = obstacle.r + rules.obstacle_margin_px
        cv2.circle(
            mask,
            (int(round(cx)), int(round(cy))),
            int(math.ceil(radius)),
            1,
            thickness=-1,
        )
    return mask


def clearance_map(context: ShotContext) -> np.ndarray | None:
    """Euclidean distance (in px) from each plane pixel to the nearest obstacle."""
    mask = obstacle_mask(context)
    if mask is None or not np.any(mask):
        return None
    free = (mask == 0).astype(np.uint8)
    return cv2.distanceTransform(free, cv2.DIST_L2, 3)


def min_obstacle_clearance_px(
    trajectory: Trajectory,
    context: ShotContext,
    dist_map: np.ndarray | None = None,
) -> float:
    """Minimum distance (in px) from ``trajectory`` points to any obstacle.

    Returns ``99.0`` when there are no obstacles.  Ignores the final 2 samples
    if the trajectory stopped on an obstacle *after* already hitting targets
    (we only care about clearance up to the last enemy hit).
    """
    if dist_map is None:
        dist_map = clearance_map(context)
    if dist_map is None or len(trajectory.points) == 0:
        return 99.0
    end = len(trajectory.points)
    if trajectory.hits:
        last_hit = max(int(hit.step) for hit in trajectory.hits)
        end = min(end, max(1, last_hit + 1))
    pts = trajectory.points[:end]
    # Subsample every 4th point for speed (<0.05 ms per trajectory).
    pts = pts[::4] if len(pts) > 8 else pts
    ix = np.clip(
        np.trunc(pts[:, 0] - context.plane_left).astype(np.int64),
        0,
        context.rules.plane_width_px - 1,
    )
    iy = np.clip(
        np.trunc(pts[:, 1] - context.plane_top).astype(np.int64),
        0,
        context.rules.plane_height_px - 1,
    )
    return float(np.min(dist_map[iy, ix]))


def min_border_clearance_px(
    trajectory: Trajectory,
    context: ShotContext,
) -> float:
    """Minimum vertical distance (in px) from ``trajectory`` to top/bottom borders.

    Only considers samples up to the last hit (or full path if no hits),
    because leaving the screen *after* killing all intended targets is harmless,
    whereas skimming within a few pixels of the top/bottom border *before*
    reaching a target causes real-game border crashes under small perception jitter.
    """
    if len(trajectory.points) == 0:
        return 0.0
    end = len(trajectory.points)
    if trajectory.hits:
        last_hit = max(int(hit.step) for hit in trajectory.hits)
        end = min(end, max(1, last_hit + 1))
    pts = trajectory.points[:end]
    pts = pts[::4] if len(pts) > 8 else pts
    top_margin = pts[:, 1] - context.plane_top
    bottom_margin = (context.plane_top + context.rules.plane_height_px) - pts[:, 1]
    return float(min(float(np.min(top_margin)), float(np.min(bottom_margin))))


def trajectory_safety_tier(
    trajectory: Trajectory,
    context: ShotContext,
    dist_map: np.ndarray | None = None,
) -> tuple[int, int]:
    """Return ``(safety_tier, steep_risk)`` for ranking equal-kill shots.

    ``safety_tier`` in ``0..4`` (higher is safer) accounts for:
    * obstacle clearance (px);
    * top/bottom canvas border clearance (px), penalised by steep-angle
      sensitivity ``2.0 * max(0, |tan(start_angle)| - 1)`` because a 2 px
      shooter-centre offset shifts steep shots vertically by ``2 * |tan(theta)|``.

    ``steep_risk`` is ``1`` when ``|start_angle| > 58 deg`` and ``0`` otherwise.
    """
    obs_clear = min_obstacle_clearance_px(trajectory, context, dist_map)
    border_clear = min_border_clearance_px(trajectory, context)
    angle_abs = abs(float(trajectory.start_angle))
    slope = abs(math.tan(min(angle_abs, 1.48)))
    angle_shift_px = 2.0 * max(0.0, slope - 1.0)
    eff_border = max(0.0, border_clear - angle_shift_px)
    eff_obs = max(0.0, obs_clear - 0.5 * angle_shift_px)
    # Full tier 4 requires >= 12 px effective obstacle clearance AND >= 21.6 px
    # effective border clearance (so slow curves skimming 6-10 px from the edge
    # are strongly demoted behind safe arcs).
    combined = min(eff_obs, eff_border / 1.8)
    tier = int(max(0.0, min(12.0, combined)) // 3.0)
    steep_risk = 1 if angle_abs > math.radians(58.0) else 0
    return tier, steep_risk


def _make_scalar(curve: VectorCurve, scalar: ScalarCurve | None) -> ScalarCurve:
    if scalar is not None:
        return scalar

    def evaluate(x: float) -> float:
        return float(np.asarray(curve(np.asarray([x], dtype=float)))[0])

    return evaluate


def _start_angle(
    curve: VectorCurve,
    scalar: ScalarCurve,
    rules: ShotRules,
) -> float:
    """Fixed point of the tangent at the soldier's edge (game behaviour)."""
    angle = 0.0
    radius = rules.start_radius
    for _ in range(rules.max_angle_loops):
        x = radius * math.cos(angle)
        slope = (scalar(x + rules.step_size) - scalar(x)) / rules.step_size
        if not math.isfinite(slope):
            return float("nan")
        new_angle = math.atan(slope)
        error = abs(new_angle - angle)
        angle = new_angle
        if error <= rules.angle_error:
            break
    return angle


def _stop_from_mask(
    ix: np.ndarray,
    iy: np.ndarray,
    mask: np.ndarray | None,
    rules: ShotRules,
) -> tuple[np.ndarray, np.ndarray]:
    """Return (stop, by_obstacle) flags for each sample."""
    inside = (
        (ix >= 0)
        & (ix < rules.plane_width_px)
        & (iy >= 0)
        & (iy < rules.plane_height_px)
    )
    obstacle = np.zeros(ix.shape, dtype=bool)
    if mask is not None:
        obstacle[inside] = mask[iy[inside], ix[inside]] > 0
    return (~inside) | obstacle, obstacle


def _distance_to_targets(
    points: np.ndarray,
    targets,
    start: int,
) -> tuple[TrajectoryHit, ...]:
    hits: list[TrajectoryHit] = []
    if len(points) <= start:
        return ()
    tail = points[start:]
    for index, target in enumerate(targets):
        dx = tail[:, 0] - target.x
        dy = tail[:, 1] - target.y
        close = np.nonzero(dx * dx + dy * dy < target.radius_px * target.radius_px)[0]
        if close.size:
            hits.append(TrajectoryHit(index, int(close[0]) + start))
    return tuple(hits)


def _start_state(
    start_angle: float,
    rules: ShotRules,
) -> tuple[float, float]:
    if math.isfinite(start_angle):
        return (
            rules.start_radius * math.cos(start_angle),
            rules.start_radius * math.sin(start_angle),
        )
    return 0.0, 0.0


def _simulate_fast(
    curve: VectorCurve,
    scalar: ScalarCurve,
    context: ShotContext,
    mask: np.ndarray | None,
    start_angle: float,
) -> tuple[np.ndarray, int, str, bool]:
    rules = context.rules
    ppu = rules.px_per_unit
    step = rules.step_size
    sx, sy = context.shooter_px
    t0, y0 = _start_state(start_angle, rules)
    base = scalar(t0)

    max_t = rules.half_width_units - context.shooter_facing_x - t0
    count = int(math.ceil(max(0.0, max_t) / step)) + 3
    count = max(3, min(count, rules.max_steps))

    # Evaluate in chunks so curves that collide early (typical in GA search)
    # exit without computing thousands of wasted far-field samples.
    chunk_size = 1024
    if count <= chunk_size:
        chunks = ((0, count),)
    else:
        chunks = tuple(
            (offset, min(offset + chunk_size, count))
            for offset in range(0, count, chunk_size)
        )

    px_parts: list[np.ndarray] = []
    py_parts: list[np.ndarray] = []
    steep = False
    prev_y_last: float | None = None
    reason = "max_steps"
    total_len = 0

    for start_idx, end_idx in chunks:
        t = t0 + step * np.arange(start_idx, end_idx, dtype=float)
        with np.errstate(invalid="ignore", over="ignore"):
            y_rel = np.asarray(curve(t), dtype=float) - base + y0
        finite = np.isfinite(y_rel)

        if start_idx == 0 and not finite[0]:
            return (
                np.asarray([[sx + context.facing * ppu * t0, sy - ppu * y0]]),
                0,
                "nan",
                False,
            )

        first_bad = int(np.argmax(~finite)) if not finite.all() else len(t)
        if first_bad == 0:
            reason = "nan"
            break
        usable = first_bad
        y_use = y_rel[:usable]
        t_use = t[:usable]

        px = sx + context.facing * ppu * t_use
        py = sy - ppu * y_use

        ix = np.trunc(px - context.plane_left).astype(np.int64)
        iy = np.trunc(py - context.plane_top).astype(np.int64)
        stop, by_obstacle = _stop_from_mask(ix, iy, mask, rules)
        if start_idx == 0:
            stop[0] = False  # the game never tests the start point

        if not steep:
            if prev_y_last is not None:
                dy0 = float(y_use[0]) - prev_y_last
                if dy0 * dy0 + step * step > rules.max_step_distance_sq:
                    steep = True
            if not steep and usable > 1:
                dy = np.diff(y_use)
                if bool(np.any(dy * dy + step * step > rules.max_step_distance_sq)):
                    steep = True

        stops = np.nonzero(stop)[0]
        if stops.size:
            stop_local = int(stops[0])
            px_parts.append(px[: stop_local + 1])
            py_parts.append(py[: stop_local + 1])
            total_len += stop_local + 1
            reason = "obstacle" if bool(by_obstacle[stop_local]) else "bounds"
            break

        px_parts.append(px)
        py_parts.append(py)
        total_len += usable
        prev_y_last = float(y_use[-1])

        if first_bad < len(t):
            reason = "nan"
            break

    px_all = px_parts[0] if len(px_parts) == 1 else np.concatenate(px_parts)
    py_all = py_parts[0] if len(py_parts) == 1 else np.concatenate(py_parts)
    points = np.column_stack((px_all, py_all))
    stop_index = total_len - 1
    return points, stop_index, reason, steep


def _simulate_exact(
    scalar: ScalarCurve,
    context: ShotContext,
    mask: np.ndarray | None,
    start_angle: float,
) -> tuple[np.ndarray, int, str, bool]:
    rules = context.rules
    ppu = rules.px_per_unit
    step = rules.step_size
    sx, sy = context.shooter_px
    t0, y0 = _start_state(start_angle, rules)
    base = scalar(t0)

    t = t0
    y = y0
    points: list[tuple[float, float]] = [
        (sx + context.facing * ppu * t, sy - ppu * y)
    ]

    def evaluate(x: float) -> float:
        return scalar(x) - base + y0

    halved = False
    for _ in range(1, rules.max_steps + 1):
        temp_step = step
        next_t = t + temp_step
        next_y = evaluate(next_t)
        while (next_t - t) ** 2 + (next_y - y) ** 2 > rules.max_step_distance_sq:
            if next_t - t > rules.min_x_step:
                temp_step /= 2.0
                next_t = t + temp_step
                next_y = evaluate(next_t)
                halved = True
            else:
                return np.asarray(points), len(points) - 1, "steep", True

        t, y = next_t, next_y
        px = sx + context.facing * ppu * t
        py = sy - ppu * y
        if not (math.isfinite(px) and math.isfinite(py)):
            return np.asarray(points), len(points) - 1, "nan", halved

        points.append((px, py))

        ix = int(px - context.plane_left)
        iy = int(py - context.plane_top)
        if not (0 <= ix < rules.plane_width_px and 0 <= iy < rules.plane_height_px):
            return np.asarray(points), len(points) - 1, "bounds", halved
        if mask is not None and mask[iy, ix] > 0:
            return np.asarray(points), len(points) - 1, "obstacle", halved

    return np.asarray(points), len(points) - 1, "max_steps", halved


def simulate(
    curve: VectorCurve,
    context: ShotContext,
    *,
    exact: bool = False,
    mask: np.ndarray | None = None,
    scalar: ScalarCurve | None = None,
) -> Trajectory:
    """Run one shot.

    ``curve`` must accept a numpy array of relative x and return relative y.
    ``scalar`` is an optional scalar version used by the start-angle search and
    by ``exact=True``; without it a one-element numpy call is made per step.
    ``mask`` may be precomputed with :func:`obstacle_mask`.
    """
    scalar_curve = _make_scalar(curve, scalar)
    if mask is None:
        mask = obstacle_mask(context)
    start_angle = _start_angle(curve, scalar_curve, context.rules)

    if exact:
        points, stop_index, reason, steep = _simulate_exact(
            scalar_curve, context, mask, start_angle
        )
    else:
        points, stop_index, reason, steep = _simulate_fast(
            curve, scalar_curve, context, mask, start_angle
        )

    hits = _distance_to_targets(points, context.targets, start=1)
    # Every shot ends with an explosion, including one that flies off the
    # border, so it always leaves a crater at the last valid sample.  For an
    # obstacle/border stop the colliding sample is not a resting point; the
    # game uses the sample before it.  The explosion removes terrain only: it
    # does no splash damage to soldiers.
    crater = None
    if len(points) >= 2:
        last = points[-2] if reason in ("obstacle", "bounds") else points[-1]
        crater = (int(last[0] - context.plane_left), int(last[1] - context.plane_top))

    return Trajectory(
        points=points,
        start_angle=start_angle,
        stop_index=stop_index,
        stop_reason=reason,
        hits=hits,
        crater_px=crater,
        steep=steep,
        steps=len(points),
    )
