"""Crater application on the game's terrain bitmap (plan 5.7).

The client's explosion only removes terrain: it fills a disc of
``EXPLOSION_RADIUS`` (12 px) at the last sample before the collision and does
no splash damage to soldiers.  These helpers work on the same 450x770 plane
bitmap used by :func:`gwbot.sim.trajectory.obstacle_mask`.  Crater
coordinates are plane-bitmap coordinates, i.e. what
:attr:`gwbot.sim.Trajectory.crater_px` returns, *not* capture pixels.

``apply_crater`` never modifies its input, so a caller can keep the pre-shot
mask and compare.  The client draws the hole with ``fillOval``; a filled
OpenCV disc is the same shape to within one pixel on the boundary, which is
below the current terrain calibration error (``obstacle_margin_px``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .context import ShotContext

CraterPoint = tuple[int, int]


def crater_disc(
    shape: tuple[int, int],
    crater_px: CraterPoint,
    radius_px: int = 12,
) -> np.ndarray:
    """A uint8 0/1 disc in plane-bitmap coordinates."""
    if radius_px < 0:
        raise ValueError("radius_px must be non-negative")
    disc = np.zeros(shape, dtype=np.uint8)
    cv2.circle(
        disc,
        (int(round(crater_px[0])), int(round(crater_px[1]))),
        int(radius_px),
        1,
        thickness=-1,
    )
    return disc


def apply_crater(
    mask: np.ndarray | None,
    crater_px: CraterPoint,
    radius_px: int = 12,
) -> np.ndarray | None:
    """Return a copy of ``mask`` with a filled circular hole.

    ``None`` stands for "no terrain" and is returned unchanged.
    """
    if mask is None:
        return None
    post = mask.copy()
    cv2.circle(
        post,
        (int(round(crater_px[0])), int(round(crater_px[1]))),
        int(radius_px),
        0,
        thickness=-1,
    )
    return post


def crater_removed_px(
    mask: np.ndarray | None,
    crater_px: CraterPoint,
    radius_px: int = 12,
) -> int:
    """Number of solid pixels the crater removes from ``mask``."""
    if mask is None:
        return 0
    disc = crater_disc(mask.shape, crater_px, radius_px)
    return int(np.count_nonzero((mask > 0) & (disc > 0)))


def plane_to_capture(
    context: "ShotContext", point_px: tuple[float, float]
) -> tuple[float, float]:
    """Plane-bitmap coordinates -> capture pixels."""
    return (
        point_px[0] + context.plane_left,
        point_px[1] + context.plane_top,
    )


def capture_to_plane(
    context: "ShotContext", point_px: tuple[float, float]
) -> tuple[int, int]:
    """Capture pixels -> plane-bitmap coordinates (rounded like the client)."""
    return (
        int(round(point_px[0] - context.plane_left)),
        int(round(point_px[1] - context.plane_top)),
    )
