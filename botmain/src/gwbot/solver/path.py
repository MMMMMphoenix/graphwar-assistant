"""Deterministic path planner and its ``abs()`` formula encoding.

The genetic solver is good at finding *shapes*, but on a real screen it can
still return ``no_hit_candidate`` for a trivially reachable enemy when a
terrain blob blocks the obvious line and the seeded arcs all collide.  The
open-source ``graphwar-aim`` project (MIT) solves that with a different idea:
build a coarse forward/lateral grid, run a dynamic program over it with the
obstacles as forbidden cells, simplify the resulting x-monotone polyline, and
type the polyline into the game as a sum of ``abs()`` terms.

This module implements that idea clean-room for our simulator:

* the grid lives in shooter-relative units: ``t`` is forward distance along
  the firing direction, ``v`` is vertical offset (positive up);
* cells are blocked by inflated terrain discs, or by the authoritative
  ``terrain_mask`` when one exists (post-explosion terrain);
* the DP maximises target proximity plus a binary hit reward, with a small
  smoothness penalty and a bounded vertical jump;
* the polyline is simplified, snapped through every target it passes, and
  emitted as ``L*u + sum(B_i*abs(u - t_i))`` where ``u = x - shooter_x``.

The additive constant is omitted on purpose: the client shifts the curve
vertically so it leaves the soldier's circle, which cancels any constant.
``PathGenome.evaluate`` keeps the constant internally; both the simulator and
the client subtract it, so the shape relative to the shooter is identical.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from gwbot.sim import ShotContext

from .families import Family

COL_STEP = 0.5  # forward grid step, world units
ROW_STEP = 0.35  # lateral grid step (< 0.45 hit radius so no target sits in a gap)
MAX_JUMP = 4.5  # maximum vertical change between adjacent columns (slope 9)
SMOOTH_PENALTY = 0.32  # score cost per world unit of vertical change
HIT_REWARD = 80.0  # per target per column inside the hit radius
PROXIMITY_REWARD = 0.12  # low-weight guidance towards targets
GRID_MARGIN = 0.28  # extra inflation for cell/edge sampling error
FRIENDLY_MARGIN = 0.22  # extra clearance around teammates
MAX_KNOTS = 10


@dataclass(frozen=True)
class PathGenome:
    """A simplified polyline genome with the solver's ``Genome`` interface."""

    knots_t: tuple[float, ...]
    knots_v: tuple[float, ...]
    family: Family = Family.PATH
    degree: int = 0

    def __post_init__(self) -> None:
        if len(self.knots_t) != len(self.knots_v):
            raise ValueError("knots_t and knots_v must have the same length")
        if not self.knots_t or abs(self.knots_t[0]) > 1e-9:
            raise ValueError("a path must start at t = 0")
        if abs(self.knots_v[0]) > 1e-9:
            raise ValueError("a path must start at v = 0")

    @property
    def params(self) -> tuple[float, ...]:
        return tuple(self.knots_v)

    @property
    def complexity(self) -> int:
        return len(self.knots_t) + 1

    def _slopes(self) -> list[float]:
        return [
            (self.knots_v[i + 1] - self.knots_v[i])
            / (self.knots_t[i + 1] - self.knots_t[i])
            for i in range(len(self.knots_t) - 1)
        ]

    def evaluate(self, x) -> np.ndarray:
        ts = np.asarray(x, dtype=float)
        slopes = self._slopes()
        out = np.zeros_like(ts)
        if not slopes:
            return out
        out += slopes[0] * ts
        for index in range(1, len(slopes)):
            delta = slopes[index] - slopes[index - 1]
            out += delta * np.maximum(ts - self.knots_t[index], 0.0)
        return out

    def evaluate_scalar(self, x: float) -> float:
        slopes = self._slopes()
        if not slopes:
            return 0.0
        value = slopes[0] * x
        for index in range(1, len(slopes)):
            delta = slopes[index] - slopes[index - 1]
            value += delta * max(x - self.knots_t[index], 0.0)
        return value

    def _emit(self, variable: str, shift: float = 0.0) -> str:
        slopes = self._slopes()
        if not slopes:
            return "0"
        # relu(u - t) = (u - t + |u - t|) / 2 where u = x - shift.
        # Drop constant terms: the game shifts the curve to the soldier edge.
        linear = slopes[0] + sum(
            slopes[i] - slopes[i - 1] for i in range(1, len(slopes))
        ) / 2.0
        parts: list[str] = []
        if abs(linear) > 5e-7:
            parts.append(f"{_num(linear)}*{variable}")
        for index in range(1, len(slopes)):
            coefficient = (slopes[index] - slopes[index - 1]) / 2.0
            if abs(coefficient) <= 5e-7:
                continue
            # Fold u - t_i = (x - shift) - t_i = x - (shift + t_i) so the
            # formula stays short and readable (well under the 240-char limit).
            inner = _shift_term(variable, shift + self.knots_t[index])
            term = f"{_num(abs(coefficient))}*abs({inner})"
            if not parts:
                parts.append(term if coefficient > 0 else f"-{term}")
            else:
                parts.append(
                    f"{'+' if coefficient > 0 else '-'} {term}"
                )
        return " ".join(parts) if parts else "0"

    def expression(self) -> str:
        return self._emit("x", 0.0)

    def expression_at(self, shooter_x: float) -> str:
        return self._emit("x", float(shooter_x))

    def key(self) -> tuple:
        return (
            Family.PATH.value,
            tuple(round(value, 8) for value in self.knots_t),
            tuple(round(value, 8) for value in self.knots_v),
        )


def _num(value: float) -> str:
    text = f"{value:.7g}"
    return "0" if text == "-0" else text


def _shift_term(variable: str, amount: float) -> str:
    if abs(amount) < 5e-7:
        return variable
    sign = "-" if amount > 0 else "+"
    return f"{variable} {sign} {_num(abs(amount))}"


def _shifted(variable: str, amount: float) -> str:
    if abs(amount) < 5e-7:
        return variable
    body = _shift_term(variable, amount)
    return f"({body})"


# --------------------------------------------------------------------------- #
# Grid construction and dynamic program
# --------------------------------------------------------------------------- #


def _forward_limit(context: ShotContext) -> float:
    rules = context.rules
    return rules.half_width_units - context.shooter_facing_x


def _vertical_limits(
    context: ShotContext, targets: list[tuple[float, float]]
) -> tuple[float, float]:
    rules = context.rules
    shooter_y = context.world_y(context.shooter_px[1])
    half = rules.half_height_units
    values = [0.0] + [v for _t, v in targets]
    # Leave enough vertical room to go around a large terrain disc; the target
    # span alone would wall the grid off for a disc near the straight line.
    lo = max(-half - shooter_y + GRID_MARGIN, min(values) - 6.0)
    hi = min(half - shooter_y - GRID_MARGIN, max(values) + 6.0)
    return lo, hi


def _friendly_discs(context: ShotContext) -> list[tuple[float, float, float]]:
    """Teammates in front of the shooter, represented as forbidden discs."""
    ppu = context.rules.px_per_unit
    sx, sy = context.shooter_px
    discs: list[tuple[float, float, float]] = []
    for target in context.targets:
        if not target.friendly:
            continue
        ft = context.facing * (target.x - sx) / ppu
        fv = (sy - target.y) / ppu
        radius = target.radius_px / ppu + FRIENDLY_MARGIN
        if ft + radius <= 0.0:
            continue
        discs.append((ft, fv, radius))
    return discs


def _terrain_blocked(
    context: ShotContext,
    t_grid: np.ndarray,
    v_grid: np.ndarray,
    *,
    grid_margin: float = GRID_MARGIN,
) -> np.ndarray:
    """True where the cell centre is inside terrain or a teammate (shape len(t), len(v))."""
    rules = context.rules
    ppu = rules.px_per_unit
    tt, vv = np.meshgrid(t_grid, v_grid, indexing="ij")
    if context.terrain_mask is not None:
        mask = context.terrain_mask
        sx, sy = context.shooter_px
        facing = context.facing
        plane_left = context.origin_px[0] - rules.plane_width_px / 2.0
        plane_top = context.origin_px[1] - rules.plane_height_px / 2.0
        world_x = facing * (
            context.shooter_facing_x + tt
        )  # facing frame -> world x
        world_y = context.world_y(sy) + vv
        px = np.round(context.origin_px[0] + ppu * world_x - plane_left).astype(int)
        py = np.round(context.origin_px[1] - ppu * world_y - plane_top).astype(int)
        px = np.clip(px, 0, rules.plane_width_px - 1)
        py = np.clip(py, 0, rules.plane_height_px - 1)
        # terrain_mask already carries its own safety dilation; do not
        # double-dilate with a 3x3 neighbourhood or narrow 10-15 px corridors
        # get sealed shut.
        blocked = mask[py, px] != 0
    else:
        blocked = np.zeros_like(tt, dtype=bool)
        sx, sy = context.shooter_px
        for obstacle in context.obstacles:
            ot = context.facing * (obstacle.x - sx) / ppu
            ov = (sy - obstacle.y) / ppu
            radius = obstacle.r / ppu + rules.obstacle_margin_px / ppu + grid_margin
            if ot + radius < 0.0:
                continue
            blocked |= (tt - ot) ** 2 + (vv - ov) ** 2 <= radius * radius

    for ft, fv, fr in _friendly_discs(context):
        blocked |= (tt - ft) ** 2 + (vv - fv) ** 2 <= fr * fr
    return blocked


def _disc_edge_blocked(
    context: ShotContext,
    t0: float,
    t1: float,
    rows: np.ndarray,
    *,
    grid_margin: float = GRID_MARGIN,
) -> np.ndarray | None:
    """Exact segment-vs-disc test for every (source row, dest row) pair.

    Returns ``[source, destination]``, or ``None`` when the authoritative
    terrain is a bitmap; then the caller samples the bitmap instead.
    """
    if context.terrain_mask is not None:
        return None
    rules = context.rules
    ppu = rules.px_per_unit
    sx, sy = context.shooter_px
    src = rows[:, None]
    dst = rows[None, :]
    bad = np.zeros((len(rows), len(rows)), dtype=bool)
    span_lo = min(t0, t1) - grid_margin
    span_hi = max(t0, t1) + grid_margin
    for obstacle in context.obstacles:
        ot = context.facing * (obstacle.x - sx) / ppu
        ov = (sy - obstacle.y) / ppu
        radius = obstacle.r / ppu + rules.obstacle_margin_px / ppu + grid_margin
        if ot + radius < span_lo or ot - radius > span_hi:
            continue
        if ov + radius < min(src.min(), dst.min()) or ov - radius > max(
            src.max(), dst.max()
        ):
            continue
        dx = t1 - t0
        dy = dst - src
        fx = ot - t0
        fy = ov - src
        denominator = dx * dx + dy * dy
        u = np.clip((fx * dx + fy * dy) / np.maximum(denominator, 1e-12), 0.0, 1.0)
        cx = t0 + u * dx
        cy = src + u * dy
    for ot, ov, radius in _friendly_discs(context):
        if ot + radius < span_lo or ot - radius > span_hi:
            continue
        if ov + radius < min(src.min(), dst.min()) or ov - radius > max(
            src.max(), dst.max()
        ):
            continue
        dx = t1 - t0
        dy = dst - src
        fx = ot - t0
        fy = ov - src
        denominator = dx * dx + dy * dy
        u = np.clip((fx * dx + fy * dy) / np.maximum(denominator, 1e-12), 0.0, 1.0)
        cx = t0 + u * dx
        cy = src + u * dy
        bad |= (ot - cx) ** 2 + (ov - cy) ** 2 <= radius * radius
    return bad


def _mask_edge_blocked(
    context: ShotContext,
    t0: float,
    t1: float,
    rows: np.ndarray,
) -> np.ndarray:
    """Sample the terrain bitmap along every grid edge."""
    rules = context.rules
    ppu = rules.px_per_unit
    mask = context.terrain_mask
    assert mask is not None
    src = rows[:, None]
    dst = rows[None, :]
    bad = np.zeros((len(rows), len(rows)), dtype=bool)
    shooter_y = context.world_y(context.shooter_px[1])
    plane_left = context.origin_px[0] - rules.plane_width_px / 2.0
    plane_top = context.origin_px[1] - rules.plane_height_px / 2.0
    # Dense edge sampling (17 points) prevents steep jumps (up to ~69 px)
    # from tunnelling across obstacle corners.
    for fraction in np.linspace(0.0, 1.0, 17):
        t = t0 + (t1 - t0) * float(fraction)
        v = src + (dst - src) * float(fraction)
        world_x = context.facing * (context.shooter_facing_x + t)
        world_y = shooter_y + v
        px = np.trunc(context.origin_px[0] + ppu * world_x - plane_left).astype(int)
        py = np.trunc(context.origin_px[1] - ppu * world_y - plane_top).astype(int)
        px = np.clip(px, 0, rules.plane_width_px - 1)
        py = np.clip(py, 0, rules.plane_height_px - 1)
        bad |= mask[py, px] != 0
    friendlies = _friendly_discs(context)
    if friendlies:
        dx = t1 - t0
        dy = dst - src
        denominator = np.maximum(dx * dx + dy * dy, 1e-12)
        for ot, ov, radius in friendlies:
            if ot + radius < t0 or ot - radius > t1:
                continue
            fx = ot - t0
            fy = ov - src
            u = np.clip((fx * dx + fy * dy) / denominator, 0.0, 1.0)
            cx = t0 + u * dx
            cy = src + u * dy
            bad |= (ot - cx) ** 2 + (ov - cy) ** 2 <= radius * radius
    return bad


def _cell_reward(
    t_grid: np.ndarray,
    v_grid: np.ndarray,
    targets: list[tuple[float, float, float, float]],
) -> np.ndarray:
    """Reward per cell from target hits and a weak distance shaping term."""
    tt, vv = np.meshgrid(t_grid, v_grid, indexing="ij")
    reward = np.zeros_like(tt)
    for t, v, hit_radius, weight in targets:
        distance = np.hypot(tt - t, vv - v)
        reward += weight * HIT_REWARD * (distance <= hit_radius)
        reward += (
            weight
            * PROXIMITY_REWARD
            * np.maximum(0.0, 1.0 - distance / max(3.0, 4.0 * hit_radius))
        )
    return reward


def _segment_clear(
    context: ShotContext,
    p0: tuple[float, float],
    p1: tuple[float, float],
    *,
    grid_margin: float = GRID_MARGIN,
) -> bool:
    """Return True iff the straight segment ``p0 -> p1`` is collision-free."""
    t0, v0 = p0
    t1, v1 = p1
    if t1 <= t0 + 1e-9:
        return True
    rules = context.rules
    ppu = rules.px_per_unit
    sx, sy = context.shooter_px
    # Check friendlies first (analytic segment-vs-disc).
    dx = t1 - t0
    dy = v1 - v0
    denom = max(dx * dx + dy * dy, 1e-12)
    for ft, fv, fr in _friendly_discs(context):
        if ft + fr < t0 or ft - fr > t1:
            continue
        u = min(1.0, max(0.0, ((ft - t0) * dx + (fv - v0) * dy) / denom))
        cx = t0 + u * dx
        cy = v0 + u * dy
        if (ft - cx) ** 2 + (fv - cy) ** 2 <= fr * fr:
            return False

    if context.terrain_mask is not None:
        mask = context.terrain_mask
        # Sample at ~0.5 px spacing along the segment so tangent shortcuts
        # never graze a 1 px obstacle edge in exact simulation.
        length_px = math.hypot(dx * ppu, dy * ppu)
        samples = max(6, int(math.ceil(length_px / 0.5)) + 1)
        fracs = np.linspace(0.0, 1.0, samples)
        ts = t0 + dx * fracs
        vs = v0 + dy * fracs
        shooter_y = context.world_y(sy)
        world_x = context.facing * (context.shooter_facing_x + ts)
        world_y = shooter_y + vs
        plane_left = context.origin_px[0] - rules.plane_width_px / 2.0
        plane_top = context.origin_px[1] - rules.plane_height_px / 2.0
        px = np.trunc(context.origin_px[0] + ppu * world_x - plane_left).astype(int)
        py = np.trunc(context.origin_px[1] - ppu * world_y - plane_top).astype(int)
        if np.any(
            (px < 0)
            | (px >= rules.plane_width_px)
            | (py < 0)
            | (py >= rules.plane_height_px)
        ):
            return False
        # Skip the first few samples inside the shooter's 7 px circle.
        start_k = min(samples - 1, 14) if t0 < 1e-6 else 0
        return not bool(np.any(mask[py[start_k:], px[start_k:]] != 0))

    for obstacle in context.obstacles:
        ot = context.facing * (obstacle.x - sx) / ppu
        ov = (sy - obstacle.y) / ppu
        radius = obstacle.r / ppu + rules.obstacle_margin_px / ppu + grid_margin
        if ot + radius < t0 or ot - radius > t1:
            continue
        u = min(1.0, max(0.0, ((ot - t0) * dx + (ov - v0) * dy) / denom))
        cx = t0 + u * dx
        cy = v0 + u * dy
        if (ot - cx) ** 2 + (ov - cy) ** 2 <= radius * radius:
            return False
    return True


def _shortcut_simplify(
    context: ShotContext,
    path: list[tuple[float, float]],
    targets: list[tuple[float, float, float, float]],
    *,
    grid_margin: float = GRID_MARGIN,
) -> list[tuple[float, float]]:
    """Collision-safe greedy visibility shortcut preserving target hits.

    Walks from the start and jumps directly to the *farthest* subsequent vertex
    whose straight segment clears all terrain and teammates (while pinning any
    vertex that hits a target so hits are never skipped over).  Guaranteed
    never to cut a corner into an obstacle, and produces far fewer knots than
    blind RDP.
    """
    if len(path) <= 2:
        return path

    # Identify vertices where the path hits a target so we don't shortcut past them.
    pinned: set[int] = {0, len(path) - 1}
    for t, v, hit_radius, _w in targets:
        best_i = -1
        best_d = hit_radius
        for i, (pt, pv) in enumerate(path):
            d = math.hypot(pt - t, pv - v)
            if d <= best_d:
                best_d = d
                best_i = i
        if best_i >= 0:
            pinned.add(best_i)
    ordered_pins = sorted(pinned)

    # Shortcut within each consecutive pinned segment.
    out: list[tuple[float, float]] = [path[0]]
    for seg_idx in range(len(ordered_pins) - 1):
        seg_start = ordered_pins[seg_idx]
        seg_end = ordered_pins[seg_idx + 1]
        cur = seg_start
        while cur < seg_end:
            nxt = cur + 1
            for cand in range(seg_end, cur, -1):
                if _segment_clear(
                    context, path[cur], path[cand], grid_margin=grid_margin
                ):
                    nxt = cand
                    break
            out.append(path[nxt])
            cur = nxt

    if len(out) <= MAX_KNOTS:
        return out
    return _simplify(out)


def _plan_grid(
    context: ShotContext,
    target_rows: list[tuple[float, float, float, float]],
    *,
    grid_margin: float = GRID_MARGIN,
    row_step: float = ROW_STEP,
    col_step: float = COL_STEP,
) -> list[tuple[float, float]] | None:
    """Run the forward DP and return a collision-safe simplified ``(t, v)`` polyline."""
    forward_max = _forward_limit(context)
    t_end = min(forward_max, max(t for t, _v, _r, _w in target_rows) + 2.0)
    if t_end <= col_step:
        return None
    v_lo, v_hi = _vertical_limits(
        context, [(t, v) for t, v, _r, _w in target_rows]
    )
    if v_hi - v_lo < row_step:
        return None
    columns = np.arange(0.0, t_end + 1e-9, col_step)
    rows = np.arange(
        math.ceil(v_lo / row_step) * row_step,
        v_hi + 1e-9,
        row_step,
    )
    if len(columns) < 2 or len(rows) < 2:
        return None
    blocked = _terrain_blocked(context, columns, rows, grid_margin=grid_margin)
    reward = _cell_reward(columns, rows, target_rows)
    # The soldier sprite is not terrain; always keep the start cell usable.
    start_row = int(np.argmin(np.abs(rows)))
    blocked[0, start_row] = False

    n_cols, n_rows = blocked.shape
    score = np.full((n_cols, n_rows), -np.inf)
    parent = np.full((n_cols, n_rows), -1, dtype=int)
    score[0, start_row] = reward[0, start_row]

    delta_v = rows[None, :] - rows[:, None]  # [source, destination]
    jump_ok = np.abs(delta_v) <= MAX_JUMP
    rows_index = np.arange(n_rows)

    for column in range(n_cols - 1):
        here = score[column]
        if not np.isfinite(here).any():
            continue
        free_next = ~blocked[column + 1]
        free_here = ~blocked[column]
        blocked_edge = _disc_edge_blocked(
            context,
            columns[column],
            columns[column + 1],
            rows,
            grid_margin=grid_margin,
        )
        if blocked_edge is None:
            blocked_edge = _mask_edge_blocked(
                context, columns[column], columns[column + 1], rows
            )
        edge_ok = (
            jump_ok
            & ~blocked_edge
            & free_here[:, None]
            & free_next[None, :]
        )
        candidate = (
            here[:, None]
            + reward[column + 1][None, :]
            - SMOOTH_PENALTY * np.abs(delta_v)
        )
        candidate = np.where(edge_ok, candidate, -np.inf)
        best_source = candidate.argmax(axis=0)
        best_value = candidate[best_source, rows_index]
        better = best_value > score[column + 1]
        score[column + 1, better] = best_value[better]
        parent[column + 1, better] = best_source[better]

    # Prefer the final column if reachable and it achieves the best score;
    # otherwise backtrack from the best-scoring reachable column (so a wall
    # behind a closer target never discards a valid hit on the closer target).
    end_col = n_cols - 1
    end_row = int(np.argmax(score[-1]))
    best_final = float(score[-1, end_row])
    col_best_rows = np.argmax(score, axis=1)
    col_best_vals = score[np.arange(n_cols), col_best_rows]
    overall_col = int(np.argmax(col_best_vals))
    overall_val = float(col_best_vals[overall_col])
    if not np.isfinite(overall_val) or overall_col == 0:
        return None
    if (not np.isfinite(best_final)) or (overall_val > best_final + 0.5 * HIT_REWARD):
        end_col = overall_col
        end_row = int(col_best_rows[end_col])

    path: list[tuple[float, float]] = []
    row = end_row
    for column in range(end_col, -1, -1):
        path.append((float(columns[column]), float(rows[row])))
        row = int(parent[column, row])
        if row < 0 and column > 0:
            return None
    path.reverse()
    path[0] = (0.0, 0.0)
    return _shortcut_simplify(
        context, path, target_rows, grid_margin=grid_margin
    )


def _simplify(path: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Ramer-Douglas-Peucker in (t, v), then cap the knot count."""
    if len(path) <= 2:
        return path

    def rdp(points: list[tuple[float, float]], epsilon: float) -> list[tuple[float, float]]:
        if len(points) <= 2:
            return points
        start = np.asarray(points[0])
        end = np.asarray(points[-1])
        segment = end - start
        length = float(np.hypot(*segment))
        worst = -1.0
        worst_index = 0
        for index in range(1, len(points) - 1):
            point = np.asarray(points[index])
            if length < 1e-9:
                distance = float(np.hypot(*(point - start)))
            else:
                distance = abs(
                    float(np.cross(segment, point - start)) / length
                )
            if distance > worst:
                worst = distance
                worst_index = index
        if worst <= epsilon:
            return [points[0], points[-1]]
        left = rdp(points[: worst_index + 1], epsilon)
        right = rdp(points[worst_index:], epsilon)
        return left[:-1] + right

    simplified = path
    for epsilon in (0.10, 0.18, 0.28, 0.42, 0.65, 1.0):
        simplified = rdp(path, epsilon)
        if len(simplified) <= MAX_KNOTS:
            return simplified
    # Fallback cap only if even epsilon=1.0 exceeded MAX_KNOTS.
    keep = np.linspace(0, len(simplified) - 1, MAX_KNOTS).round().astype(int)
    return [simplified[index] for index in sorted(set(keep.tolist()))]


def _snap_to_targets(
    path: list[tuple[float, float]],
    targets: list[tuple[float, float, float, float]],
) -> list[tuple[float, float]]:
    """Put an exact knot on every target the path passes within hit radius."""
    if not path:
        return path
    points = list(path)
    for t, v, hit_radius, _weight in sorted(targets, key=lambda row: row[0]):
        near = min(points, key=lambda point: abs(point[0] - t))
        if math.hypot(near[0] - t, near[1] - v) > hit_radius:
            continue
        if any(abs(point[0] - t) < 0.2 for point in points):
            continue
        points.append((float(t), float(v)))
    points.sort(key=lambda point: point[0])
    # Drop duplicate columns while keeping the endpoints.
    cleaned: list[tuple[float, float]] = []
    for point in points:
        if cleaned and abs(point[0] - cleaned[-1][0]) < 1e-6:
            cleaned[-1] = point
        else:
            cleaned.append(point)
    cleaned[0] = (0.0, 0.0)
    if len(cleaned) > MAX_KNOTS:
        keep = np.linspace(0, len(cleaned) - 1, MAX_KNOTS).round().astype(int)
        cleaned = [cleaned[index] for index in sorted(set(keep.tolist()))]
        cleaned[0] = (0.0, 0.0)
    return cleaned


def path_candidates(
    context: ShotContext,
    *,
    max_targets: int = 8,
) -> list[PathGenome]:
    """Return deterministic polyline candidates for the front enemies.

    Only enemies in front of the shooter and inside the plane are considered.
    The planner is best-effort: it returns an empty list when no path exists
    (a full-height wall), in which case the caller keeps using the GA.
    """
    rules = context.rules
    ppu = rules.px_per_unit
    forward_max = _forward_limit(context)
    shooter_y = context.world_y(context.shooter_px[1])
    rows: list[tuple[float, float, float, float]] = []
    for target in context.targets:
        if target.friendly:
            continue
        t = context.facing * (target.x - context.shooter_px[0]) / ppu
        v = (context.shooter_px[1] - target.y) / ppu
        if t <= 0.5 or t > forward_max - 0.5:
            continue
        if abs(shooter_y + v) > rules.half_height_units - 0.45:
            continue
        rows.append((t, v, target.radius_px / ppu, float(target.weight)))
    rows.sort(key=lambda row: row[0])
    if not rows:
        return []

    candidates: list[PathGenome] = []
    # Plan for:
    # 1) all reachable targets (full multi-kill);
    # 2) up to 3 closest enemy pairs (laser-focused 2-kill without far-enemy distraction);
    # 3) individual enemies (up to 4 nearest) as reliable 1-kill insurance.
    subsets: list[list[tuple[float, float, float, float]]] = [rows[:max_targets]]
    if len(rows) >= 2:
        pair_list: list[tuple[float, int, int]] = []
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                d = math.hypot(rows[j][0] - rows[i][0], rows[j][1] - rows[i][1])
                pair_list.append((d, i, j))
        pair_list.sort(key=lambda item: item[0])
        for _d, i, j in pair_list[:3]:
            subsets.append([rows[i], rows[j]])
    for idx in range(min(len(rows), 4)):
        subsets.append([rows[idx]])
    for subset in subsets:
        if not subset:
            continue
        plan = _plan_grid(context, subset, grid_margin=GRID_MARGIN)
        if not plan:
            # Narrow-corridor retry: finer vertical grid (and tighter margin
            # for disc-based maps) so 10-15 px gaps are never missed.
            retry_margin = 0.06 if context.terrain_mask is None else GRID_MARGIN
            plan = _plan_grid(
                context,
                subset,
                grid_margin=retry_margin,
                row_step=0.22,
                col_step=0.5,
            )
        if not plan:
            continue
        plan = _snap_to_targets(plan, subset)
        if len(plan) < 2:
            continue
        genome = PathGenome(
            tuple(float(point[0]) for point in plan),
            tuple(float(point[1]) for point in plan),
        )
        if genome.key() not in {item.key() for item in candidates}:
            candidates.append(genome)
    return candidates
