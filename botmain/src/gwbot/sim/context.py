"""Geometry and inputs for one shot.

All positions are capture pixels (the coordinate system of
``window_capture.grab_client_bgr``).  ``origin_px`` is the black coordinate
cross, i.e. world ``(0, 0)`` and the centre of the 770x450 plane.  The cross is
fixed; it does not follow the shooter.  Do not use the centre of the perceived
plot rectangle: the detector's rectangle is biased by a few pixels, while the
cross is exact.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .rules import DEFAULT_RULES, ShotRules


@dataclass(frozen=True)
class ShotTarget:
    """A soldier as seen on screen, in capture pixels."""

    x: float
    y: float
    radius_px: float = 7.0
    friendly: bool = False
    weight: float = 1.0


@dataclass(frozen=True)
class ShotObstacle:
    """A terrain disc as seen on screen, in capture pixels."""

    x: float
    y: float
    r: float


@dataclass(frozen=True)
class ShotContext:
    shooter_px: tuple[float, float]
    origin_px: tuple[float, float]
    facing: int  # +1: TEAM1 shoots right; -1: TEAM2 shoots left
    targets: tuple[ShotTarget, ...] = ()
    obstacles: tuple[ShotObstacle, ...] = ()
    rules: ShotRules = field(default=DEFAULT_RULES)
    # Authoritative 450x770 plane-bitmap terrain, e.g. after an explosion.
    # When set, ``obstacle_mask`` returns it instead of rasterising
    # ``obstacles``; the disc list is then pre-shot metadata only.  Not part
    # of equality or hashing.  Do not mutate it in place.
    terrain_mask: np.ndarray | None = field(
        default=None, compare=False, repr=False
    )

    def __post_init__(self) -> None:
        if self.facing not in (-1, 1):
            raise ValueError(f"facing must be +1 or -1, got {self.facing!r}")
        if self.terrain_mask is not None:
            shape = (
                self.rules.plane_height_px,
                self.rules.plane_width_px,
            )
            if self.terrain_mask.shape != shape:
                raise ValueError(
                    "terrain_mask must have shape "
                    f"{shape}, got {self.terrain_mask.shape}"
                )

    @property
    def plane_left(self) -> float:
        return self.origin_px[0] - self.rules.plane_width_px / 2.0

    @property
    def plane_top(self) -> float:
        return self.origin_px[1] - self.rules.plane_height_px / 2.0

    @property
    def shooter_facing_x(self) -> float:
        """Shooter x in world units, measured in the firing direction."""
        return (
            self.facing
            * (self.shooter_px[0] - self.origin_px[0])
            / self.rules.px_per_unit
        )

    def facing_x(self, px: float) -> float:
        """Capture x -> world facing-frame x, in world units."""
        return self.facing * (px - self.origin_px[0]) / self.rules.px_per_unit

    def world_y(self, py: float) -> float:
        """Capture y -> world y, in world units (positive up)."""
        return (self.origin_px[1] - py) / self.rules.px_per_unit
