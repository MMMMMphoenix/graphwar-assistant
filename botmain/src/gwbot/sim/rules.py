"""Shot rules of the real Graphwar client (normal function mode).

These values were confirmed twice on 2026-10-27:

* read from the game's own Java source, which is vendored locally under
  ``references/oss/cheatclient/src/`` (GPL, read-only, never copied here), and
* checked against the static constants compiled into ``game/graphwar.jar``
  (``PLANE_LENGTH=770``, ``PLANE_HEIGHT=450``, ``PLANE_GAME_LENGTH=50``,
  ``SOLDIER_RADIUS=7``, ``STEP_SIZE=0.01`` and so on).

The implementation below is independent: only the numeric behaviour is
reproduced, no game code is copied.  The Java client remains the sole source of
truth; if a future build disagrees with these numbers, recalibrate.

Semantics that matter for the solver
------------------------------------
The expression variable ``x`` is the *world* x in the shooter's facing frame,
not a shooter-relative coordinate.  The plane centre is world ``(0, 0)``; the
facing frame mirrors x for TEAM2, so both teams fire towards increasing facing
x.  World y always grows upwards.  The pixel scale is the same on both axes:
``770 px = 50 units``, i.e. ``15.4 px/unit``.

The curve is ``y = f(x) + offset``, with the offset chosen so the curve passes
through the point where it leaves the soldier's circle.  An additive constant
in the typed expression is therefore cancelled completely: ``f(x)`` and
``f(x) + 5`` produce the same shot.  The solver's origin-anchored genomes are
consistent with this, but the expression typed into the game must be the
*facing-frame world* expression, not the shooter-relative one; see
``Genome.expression_at``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class ShotRules:
    """Constants of the game's normal function mode."""

    plane_width_px: int = 770
    plane_height_px: int = 450
    world_width: float = 50.0
    soldier_radius_px: float = 7.0
    step_size: float = 0.01
    max_steps: int = 20000
    max_step_distance_sq: float = 0.001
    min_x_step: float = 1e-5
    angle_error: float = math.pi / 360.0
    max_angle_loops: int = 100
    crater_radius_px: int = 12
    # The client rasterises obstacle discs with anti-aliasing and treats every
    # non-pure-white pixel as solid, so the collision edge sits slightly
    # outside the geometric circle.  This margin is a calibration knob.
    obstacle_margin_px: float = 0.5

    @property
    def px_per_unit(self) -> float:
        return self.plane_width_px / self.world_width

    @property
    def half_width_units(self) -> float:
        return self.world_width / 2.0

    @property
    def half_height_units(self) -> float:
        return self.plane_height_px / self.px_per_unit / 2.0

    @property
    def start_radius(self) -> float:
        """Distance from the soldier centre to the edge, in world units."""
        return self.soldier_radius_px / self.px_per_unit


DEFAULT_RULES = ShotRules()
