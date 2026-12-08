"""Advance the field state after one shot (blueprint engine).

The game's terrain after an explosion can no longer be described by the
perceived discs: the crater is an arbitrary hole.  :func:`advance` turns a
fired :class:`~gwbot.sim.Trajectory` into the next
:class:`~gwbot.sim.ShotContext`:

* the crater is carved into an authoritative plane-bitmap mask
  (``terrain_mask``), which every later simulation uses instead of the disc
  list;
* every soldier the curve passed within 7 px of is removed from ``targets``
  (the client kills teammates as readily as enemies).

The disc list is kept unchanged as the *pre-shot* perception.  It is metadata
for terrain-target sampling, not a collision source: collision checks read
the mask.  Terrain-target sampling already skips points the crater removed,
but its first-hit ordering still uses the pre-shot discs, so treat terrain
candidates after a crater as approximate.

This module models the field, not the turn clock: ownership, the turn timer
and whether the same soldier shoots again are caller concerns.  In live play
a fresh screenshot is still better than advancing state by hand, because the
client may have changed anything else since the last capture.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from .context import ShotContext
from .terrain import apply_crater
from .trajectory import Trajectory, obstacle_mask


@dataclass(frozen=True)
class ShotOutcome:
    """Result of advancing one shot.

    ``killed`` and ``friendly_killed`` index the *input* context's targets,
    which stay meaningful for reporting even though the advanced context has
    a shorter target tuple.
    """

    context: ShotContext
    killed: tuple[int, ...]
    friendly_killed: tuple[int, ...]


def advance(
    context: ShotContext,
    trajectory: Trajectory,
    *,
    mask: np.ndarray | None = None,
) -> ShotOutcome:
    """Carve the crater and remove hit soldiers.

    ``mask`` overrides the pre-shot terrain (useful when the caller already
    holds the bitmap).  The input context and mask are never modified.
    """
    pre_mask = obstacle_mask(context) if mask is None else mask
    if trajectory.crater_px is not None:
        post_mask = apply_crater(
            pre_mask,
            trajectory.crater_px,
            context.rules.crater_radius_px,
        )
    elif context.terrain_mask is not None or mask is not None:
        post_mask = pre_mask
    else:
        # No crater and no authoritative mask: keep deriving terrain from
        # the disc list on every future call instead of freezing it.
        post_mask = None

    killed = tuple(sorted({hit.target for hit in trajectory.hits}))
    hit_set = set(killed)
    survivors = tuple(
        target
        for index, target in enumerate(context.targets)
        if index not in hit_set
    )
    friendly_killed = tuple(
        index for index in killed if context.targets[index].friendly
    )
    advanced = replace(
        context,
        targets=survivors,
        terrain_mask=post_mask,
    )
    return ShotOutcome(
        context=advanced,
        killed=killed,
        friendly_killed=friendly_killed,
    )
