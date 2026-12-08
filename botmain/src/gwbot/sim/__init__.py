"""Calibrated shot model of the real Graphwar client."""

from .context import ShotContext, ShotObstacle, ShotTarget
from .engine import ShotOutcome, advance
from .rules import DEFAULT_RULES, ShotRules
from .terrain import (
    apply_crater,
    capture_to_plane,
    crater_disc,
    crater_removed_px,
    plane_to_capture,
)
from .trajectory import (
    Trajectory,
    TrajectoryHit,
    obstacle_mask,
    simulate,
)

__all__ = [
    "DEFAULT_RULES",
    "ShotContext",
    "ShotObstacle",
    "ShotOutcome",
    "ShotRules",
    "ShotTarget",
    "Trajectory",
    "TrajectoryHit",
    "advance",
    "apply_crater",
    "capture_to_plane",
    "crater_disc",
    "crater_removed_px",
    "obstacle_mask",
    "plane_to_capture",
    "simulate",
]
