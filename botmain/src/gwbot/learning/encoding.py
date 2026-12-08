"""Shooter-relative state encoding ``relative-32x32-v1`` (plan 5.13).

The encoder is shared by data generation, training and inference.  A state is
described in the shooter's *facing frame*: ``dx`` grows in the firing
direction and ``dy`` grows upwards, both in world units.  TEAM2 mirrors ``dx``
just like the game does, so the same geometry has the same encoding on either
side of the map.

What goes into :data:`INPUT_DIM`:

* 8 target slots x 6 features: ``dx``, ``dy``, alive, team, occluded,
  distance to the nearest terrain surface.  Slots are ordered by ``dx`` with
  forward targets first (ascending ``dx``), then unreachable targets behind the
  shooter (ascending distance); padding is zero and
  :attr:`StateFeatures.target_mask` records which slots are real.
* 32 x 32 terrain occupancy over the forward drawing area: ``dx`` from the
  shooter (0) to the far plane edge, ``dy`` over the full canvas height
  relative to the shooter.  Row 0 is the top of the canvas.  The plan's
  "32x32 centred on the shooter" is implemented as a forward window because
  shots never travel backwards; a centred window would miss reachable map area
  for shooters near their own edge.
* 10 global features: real turn / 20, alive enemies / 8, alive friends / 8,
  target count / 8, function mode, time budget / 5 s, shooter world x / 25,
  shooter world y / 15, obstacle count / 32 and the facing sign.

The plan mentions an additional distance-to-nearest-terrain-edge grid channel;
it is deliberately left out of this version so the vector stays at 1082
values.  Adding it would double the grid and must bump :data:`GRID_VERSION`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from gwbot.sim import (
    DEFAULT_RULES,
    ShotContext,
    ShotObstacle,
    ShotTarget,
)

GRID_VERSION = "relative-32x32-v1"
ORIGIN_PX = (400.0, 240.0)
GRID_SIZE = 32
MAX_TARGETS = 8
TARGET_FEATURES = 6
GLOBAL_FEATURES = 10
INPUT_DIM = MAX_TARGETS * TARGET_FEATURES + GRID_SIZE * GRID_SIZE + GLOBAL_FEATURES

TARGET_FEATURE_NAMES = (
    "dx",
    "dy",
    "alive",
    "team",
    "occluded",
    "nearest_terrain",
)
GLOBAL_FEATURE_NAMES = (
    "turn",
    "alive_enemies",
    "alive_friends",
    "target_count",
    "function_mode",
    "time_budget",
    "shooter_x",
    "shooter_y",
    "obstacle_count",
    "facing",
)

# Canvas extents from plan 9.8, in world units.  They are slightly rounder than
# the exact plane (+-25 x +-14.61) and are the normalisation constants written
# into the model card.
CANVAS = {"xmin": -25.0, "xmax": 25.0, "ymin": -15.0, "ymax": 15.0}
_XSPAN = CANVAS["xmax"] - CANVAS["xmin"]
_YSPAN = CANVAS["ymax"] - CANVAS["ymin"]
_GRID_SUBSAMPLES = 4
_DISTANCE_SCALE = 25.0

FUNCTION_MODES = {"normal": 1.0, "differential": 0.0}


@dataclass(frozen=True)
class StateFeatures:
    """Encoded state and the mask the training loss needs."""

    targets: np.ndarray  # (8, 6) float32
    target_mask: np.ndarray  # (8,) bool
    grid: np.ndarray  # (32, 32) float32
    globals: np.ndarray  # (10,) float32

    def __post_init__(self) -> None:
        expected = (
            (MAX_TARGETS, TARGET_FEATURES),
            (MAX_TARGETS,),
            (GRID_SIZE, GRID_SIZE),
            (GLOBAL_FEATURES,),
        )
        for name, value, shape in zip(
            ("targets", "target_mask", "grid", "globals"),
            (self.targets, self.target_mask, self.grid, self.globals),
            expected,
        ):
            if value.shape != shape:
                raise ValueError(f"{name} must have shape {shape}, got {value.shape}")

    @property
    def vector(self) -> np.ndarray:
        """Flat model input, shape ``(INPUT_DIM,)``."""
        return np.concatenate(
            (
                self.targets.reshape(-1),
                self.grid.reshape(-1),
                self.globals,
            )
        ).astype(np.float32, copy=False)


@dataclass(frozen=True)
class RelativeTarget:
    dx: float
    dy: float
    friendly: bool
    alive: bool
    occluded: bool
    nearest_obstacle: float  # world units to the nearest disc surface, clipped


@dataclass(frozen=True)
class RelativeObstacle:
    dx: float
    dy: float
    r: float


def _shooter_world(context: ShotContext) -> tuple[float, float]:
    """Shooter position in the facing world frame (the game's ``x`` frame)."""
    x = context.facing * (
        context.shooter_px[0] - context.origin_px[0]
    ) / context.rules.px_per_unit
    y = (context.origin_px[1] - context.shooter_px[1]) / context.rules.px_per_unit
    return x, y


def _relative(context: ShotContext, px: float, py: float) -> tuple[float, float]:
    sx, sy = context.shooter_px
    ppu = context.rules.px_per_unit
    return (
        context.facing * (px - sx) / ppu,
        (sy - py) / ppu,
    )


def _segment_point_distance(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> float:
    abx = bx - ax
    aby = by - ay
    length_sq = abx * abx + aby * aby
    if length_sq < 1e-12:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * abx + (py - ay) * aby) / length_sq
    t = min(1.0, max(0.0, t))
    return math.hypot(px - (ax + t * abx), py - (ay + t * aby))


def _occluded(
    dx: float,
    dy: float,
    obstacles: tuple[RelativeObstacle, ...],
) -> bool:
    return any(
        _segment_point_distance(o.dx, o.dy, 0.0, 0.0, dx, dy) <= o.r + 1e-9
        for o in obstacles
    )


def _nearest_obstacle(
    dx: float,
    dy: float,
    obstacles: tuple[RelativeObstacle, ...],
) -> float:
    if not obstacles:
        return _DISTANCE_SCALE
    distance = min(
        max(0.0, math.hypot(dx - o.dx, dy - o.dy) - o.r) for o in obstacles
    )
    return min(distance, _DISTANCE_SCALE)


def relative_state(
    context: ShotContext,
) -> tuple[tuple[float, float], tuple[RelativeTarget, ...], tuple[RelativeObstacle, ...]]:
    """World shooter plus relative targets and obstacles for one context."""
    shooter = _shooter_world(context)
    obstacles = tuple(
        RelativeObstacle(
            dx=_relative(context, obstacle.x, obstacle.y)[0],
            dy=_relative(context, obstacle.x, obstacle.y)[1],
            r=obstacle.r / context.rules.px_per_unit,
        )
        for obstacle in context.obstacles
    )
    targets = tuple(
        RelativeTarget(
            dx=_relative(context, target.x, target.y)[0],
            dy=_relative(context, target.x, target.y)[1],
            friendly=target.friendly,
            alive=True,
            occluded=_occluded(
                _relative(context, target.x, target.y)[0],
                _relative(context, target.x, target.y)[1],
                obstacles,
            ),
            nearest_obstacle=_nearest_obstacle(
                _relative(context, target.x, target.y)[0],
                _relative(context, target.x, target.y)[1],
                obstacles,
            ),
        )
        for target in context.targets
    )
    return shooter, targets, obstacles


def occupancy_grid(
    obstacles: tuple[RelativeObstacle, ...],
    *,
    ahead: float,
    y_min: float,
    y_max: float,
) -> np.ndarray:
    """32x32 terrain occupancy over a shooter-relative forward window.

    ``ahead`` is the distance from the shooter to the far plane edge along the
    firing direction; the window spans ``[0, ahead]`` horizontally and
    ``[y_min, y_max]`` vertically.  4x4 subsamples per cell reduce the
    dependence on where a small disc happens to fall inside a cell.
    """
    if ahead <= 0.0 or y_max <= y_min:
        return np.zeros((GRID_SIZE, GRID_SIZE), dtype=np.float32)
    count = GRID_SIZE * _GRID_SUBSAMPLES
    u = (np.arange(count, dtype=float) + 0.5) / count
    xs = u * ahead
    ys = y_max - u * (y_max - y_min)
    xx, yy = np.meshgrid(xs, ys)
    occupied = np.zeros(xx.shape, dtype=bool)
    for obstacle in obstacles:
        occupied |= (
            (xx - obstacle.dx) ** 2 + (yy - obstacle.dy) ** 2
            <= obstacle.r * obstacle.r
        )
    return (
        occupied.reshape(
            GRID_SIZE, _GRID_SUBSAMPLES, GRID_SIZE, _GRID_SUBSAMPLES
        )
        .any(axis=(1, 3))
        .astype(np.float32)
    )


def _order_key(target: RelativeTarget) -> tuple[int, float, float]:
    """Forward targets first, nearest first; behind-the-shooter targets last.

    A shot only advances in the firing direction, so a target with ``dx <= 0``
    cannot be reached this turn.  With more than eight soldiers (team-size
    OOD) the last slot should go to a reachable soldier, not a teammate
    standing behind the shooter.
    """
    if target.dx > 0.0:
        return (0, target.dx, target.dy)
    return (1, -target.dx, target.dy)


def _target_matrix(
    targets: tuple[RelativeTarget, ...],
) -> tuple[np.ndarray, np.ndarray]:
    ordered = sorted(targets, key=_order_key)
    matrix = np.zeros((MAX_TARGETS, TARGET_FEATURES), dtype=np.float32)
    mask = np.zeros(MAX_TARGETS, dtype=bool)
    for slot, target in enumerate(ordered[:MAX_TARGETS]):
        matrix[slot] = (
            target.dx / _XSPAN,
            target.dy / _YSPAN,
            1.0 if target.alive else 0.0,
            0.0 if target.friendly else 1.0,
            1.0 if target.occluded else 0.0,
            target.nearest_obstacle / _DISTANCE_SCALE,
        )
        mask[slot] = True
    return matrix, mask


def _global_vector(
    *,
    shooter: tuple[float, float],
    targets: tuple[RelativeTarget, ...],
    obstacle_count: int,
    turn: int,
    time_budget_s: float,
    function_mode: str,
    facing: int,
) -> np.ndarray:
    if function_mode not in FUNCTION_MODES:
        raise ValueError(
            f"unknown function_mode {function_mode!r}; expected {sorted(FUNCTION_MODES)}"
        )
    alive = [target for target in targets if target.alive]
    enemies = sum(1 for target in alive if not target.friendly)
    friends = len(alive) - enemies
    return np.asarray(
        (
            turn / 20.0,
            enemies / MAX_TARGETS,
            friends / MAX_TARGETS,
            len(targets) / MAX_TARGETS,
            FUNCTION_MODES[function_mode],
            time_budget_s / 5.0,
            shooter[0] / _DISTANCE_SCALE,
            shooter[1] / CANVAS["ymax"],
            obstacle_count / 32.0,
            float(facing),
        ),
        dtype=np.float32,
    )


def _assemble(
    shooter: tuple[float, float],
    targets: tuple[RelativeTarget, ...],
    obstacles: tuple[RelativeObstacle, ...],
    *,
    turn: int,
    time_budget_s: float,
    function_mode: str,
    facing: int,
) -> StateFeatures:
    ahead = CANVAS["xmax"] - shooter[0]
    y_min = CANVAS["ymin"] - shooter[1]
    y_max = CANVAS["ymax"] - shooter[1]
    matrix, mask = _target_matrix(targets)
    grid = occupancy_grid(obstacles, ahead=ahead, y_min=y_min, y_max=y_max)
    globals_ = _global_vector(
        shooter=shooter,
        targets=targets,
        obstacle_count=len(obstacles),
        turn=turn,
        time_budget_s=time_budget_s,
        function_mode=function_mode,
        facing=facing,
    )
    return StateFeatures(
        targets=matrix,
        target_mask=mask,
        grid=grid,
        globals=globals_,
    )


def encode_context(
    context: ShotContext,
    *,
    turn: int = 0,
    time_budget_s: float = 1.0,
    function_mode: str = "normal",
) -> StateFeatures:
    """Encode a simulator/perception context."""

    shooter, targets, obstacles = relative_state(context)
    return _assemble(
        shooter,
        targets,
        obstacles,
        turn=turn,
        time_budget_s=time_budget_s,
        function_mode=function_mode,
        facing=context.facing,
    )


def encode_record(record: dict) -> StateFeatures:
    """Encode one JSONL record from the dataset (and later perception logs).

    The record stores targets and obstacles in the same shooter-relative
    frame, so only the grid and globals need rebuilding.  ``occluded`` comes
    from the record: a perception source may know more than the disc list.
    """
    if record.get("grid_version") != GRID_VERSION:
        raise ValueError(
            f"record grid_version {record.get('grid_version')!r} != {GRID_VERSION!r}"
        )
    shooter = (
        float(record["shooter"]["x"]),
        float(record["shooter"]["y"]),
    )
    obstacles = tuple(
        RelativeObstacle(
            dx=float(item["dx"]),
            dy=float(item["dy"]),
            r=float(item["r"]),
        )
        for item in record["obstacles"]
    )
    targets = tuple(
        RelativeTarget(
            dx=float(item["dx"]),
            dy=float(item["dy"]),
            friendly=int(item["team"]) == 0,
            alive=bool(item.get("alive", True)),
            occluded=bool(item.get("occluded", False)),
            nearest_obstacle=_nearest_obstacle(
                float(item["dx"]), float(item["dy"]), obstacles
            ),
        )
        for item in record["targets"]
    )
    return _assemble(
        shooter,
        targets,
        obstacles,
        turn=int(record.get("turn", 0)),
        time_budget_s=float(record.get("time_budget_s", 1.0)),
        function_mode=str(record.get("function_mode", "normal")),
        facing=int(record.get("facing", 1)),
    )


def context_from_record(
    record: dict,
    *,
    origin_px: tuple[float, float] = ORIGIN_PX,
    rules=DEFAULT_RULES,
) -> ShotContext:
    """Rebuild the simulator context from a JSONL record.

    The record stores the shooter in facing-world coordinates, so the pixel
    position is ``origin + facing * x * px_per_unit``.  Targets and obstacles
    are relative to the shooter in the facing frame.  Values in a record are
    rounded to six decimals; labels are verified against *this* reconstruction
    at generation time so the stored text replays the same way later.
    """
    facing = int(record.get("facing", 1))
    ppu = rules.px_per_unit
    shooter_x = float(record["shooter"]["x"])
    shooter_y = float(record["shooter"]["y"])
    sx = origin_px[0] + facing * shooter_x * ppu
    sy = origin_px[1] - shooter_y * ppu

    targets = tuple(
        ShotTarget(
            x=sx + facing * float(item["dx"]) * ppu,
            y=sy - float(item["dy"]) * ppu,
            radius_px=rules.soldier_radius_px,
            friendly=int(item["team"]) == 0,
        )
        for item in record["targets"]
    )
    obstacles = tuple(
        ShotObstacle(
            x=sx + facing * float(item["dx"]) * ppu,
            y=sy - float(item["dy"]) * ppu,
            r=float(item["r"]) * ppu,
        )
        for item in record["obstacles"]
    )
    return ShotContext(
        shooter_px=(sx, sy),
        origin_px=origin_px,
        facing=facing,
        targets=targets,
        obstacles=obstacles,
        rules=rules,
    )
