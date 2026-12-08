"""Extract authoritative 450x770 terrain bitmap directly from a game frame.

Instead of rasterising fitted circles (which lose craters after explosions),
this module extracts the actual black terrain pixels from the screenshot's
plotting plane while removing the coordinate axes, plot border, soldier
sprites, active red ring, and name-tag boxes.
"""

from __future__ import annotations

import cv2
import numpy as np

from gwbot.sim import DEFAULT_RULES

from .name_tags import detect_name_tags


def extract_terrain_mask(
    frame: np.ndarray,
    plot_rect: tuple[int, int, int, int],
    soldiers=(),
    *,
    origin_px: tuple[float, float] | None = None,
    rules=DEFAULT_RULES,
    dark_threshold: int = 60,
    soldier_clear_radius: int = 10,
    safety_dilate_px: int = 2,
) -> np.ndarray:
    """Return a ``(plane_height_px, plane_width_px)`` uint8 terrain mask.

    Values are ``1`` for solid terrain and ``0`` for open space, aligned to
    ``origin_px`` exactly the way ``gwbot.sim.terrain`` expects.

    Safety rules to prevent live obstacle clipping:
    * Only white-background name tags (in open air) are cleared; grey
      translucent name tags sitting *over* a black obstacle are kept solid so
      a tag never carves a phantom tunnel through terrain.
    * After stripping 1 px crosshair lines with a 3x3 opening, obstacles are
      conservatively dilated by ``safety_dilate_px`` (default 2 px) to absorb
      anti-aliasing, sub-pixel perception jitter, and ring-centre error.
    """
    plane_w = int(rules.plane_width_px)
    plane_h = int(rules.plane_height_px)
    x0, y0, x1, y1 = (int(v) for v in plot_rect)
    if origin_px is None:
        ox = (x0 + x1) / 2.0
        oy = (y0 + y1) / 2.0
    else:
        ox, oy = float(origin_px[0]), float(origin_px[1])

    plane_left = int(round(ox - plane_w / 2.0))
    plane_top = int(round(oy - plane_h / 2.0))

    fh, fw = frame.shape[:2]
    mask = np.zeros((plane_h, plane_w), dtype=np.uint8)

    # Copy overlapping region between the frame and the canonical 770x450 plane.
    src_x0 = max(0, plane_left)
    src_y0 = max(0, plane_top)
    src_x1 = min(fw, plane_left + plane_w)
    src_y1 = min(fh, plane_top + plane_h)
    if src_x1 <= src_x0 or src_y1 <= src_y0:
        return mask

    crop = frame[src_y0:src_y1, src_x0:src_x1]
    # Pure black obstacles have low B, G, R and low channel spread.
    maximum = crop.max(axis=2)
    minimum = crop.min(axis=2)
    dark = (maximum <= dark_threshold) & ((maximum - minimum) <= 28)

    dst_x0 = src_x0 - plane_left
    dst_y0 = src_y0 - plane_top
    mask[dst_y0 : dst_y0 + dark.shape[0], dst_x0 : dst_x0 + dark.shape[1]] = (
        dark.astype(np.uint8)
    )

    # Clear 2 px plot border so the black frame outline is not treated as terrain.
    mask[:2, :] = 0
    mask[-2:, :] = 0
    mask[:, :2] = 0
    mask[:, -2:] = 0

    # Clear soldiers (beret/eyes are dark) and ONLY open-air (white-interior)
    # name tags.  If a tag sits over a black obstacle (translucent grey box),
    # its interior pixels are grey (not white) — leave that terrain solid!
    for tag in detect_name_tags(frame, plot_rect):
        tx0 = max(0, int(tag.x) - 1 - plane_left)
        ty0 = max(0, int(tag.y) - 1 - plane_top)
        tx1 = min(plane_w, int(tag.x + tag.width) + 2 - plane_left)
        ty1 = min(plane_h, int(tag.y + tag.height) + 2 - plane_top)
        if tx1 <= tx0 or ty1 <= ty0:
            continue
        # Check whether the tag's surrounding 4 px border is mostly dark terrain.
        fx0 = max(0, int(tag.x) - 4)
        fy0 = max(0, int(tag.y) - 4)
        fx1 = min(fw, int(tag.x + tag.width) + 4)
        fy1 = min(fh, int(tag.y + tag.height) + 4)
        ring_crop = frame[fy0:fy1, fx0:fx1]
        if ring_crop.size > 0 and float((ring_crop.max(axis=2) < 80).mean()) >= 0.15:
            # Tag overlaps black terrain: mark the translucent box as solid terrain
            # rather than carving a hole through the obstacle!
            mask[ty0:ty1, tx0:tx1] = 1
        else:
            mask[ty0:ty1, tx0:tx1] = 0

    for soldier in soldiers:
        sx = int(round(float(soldier.px) - plane_left))
        sy = int(round(float(soldier.py) - plane_top))
        cv2.circle(mask, (sx, sy), soldier_clear_radius, 0, thickness=-1)

    # Morphological opening with a 3x3 ellipse removes the 1 px coordinate
    # crosshair lines and anti-aliased text fragments while keeping real
    # terrain blobs and craters intact.
    kernel_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    opened = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel_open)

    # Conservative dilation restores the 1 px lost to opening plus a safety
    # buffer against real-game anti-aliased obstacle edges and perception jitter.
    if safety_dilate_px > 0:
        d = 2 * int(safety_dilate_px) + 1
        kernel_dilate = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d))
        opened = cv2.dilate(opened, kernel_dilate)
        # Re-clear soldier centres so a soldier near terrain is never swallowed.
        for soldier in soldiers:
            sx = int(round(float(soldier.px) - plane_left))
            sy = int(round(float(soldier.py) - plane_top))
            cv2.circle(opened, (sx, sy), max(6, soldier_clear_radius - 2), 0, thickness=-1)

    return (opened > 0).astype(np.uint8)
