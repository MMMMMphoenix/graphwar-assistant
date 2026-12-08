"""Name-tag box detection and per-player colour grouping.

Graphwar draws a white name box with a random player colour as its border.
All soldiers belonging to one player share that colour, even when their names
are identical and their spawn positions are random.  Grouping by this colour
is therefore a much safer "same operator" signal than left/right position or
a stale index list.

The detector is deliberately conservative: it only returns boxes whose
interior is white and whose border is saturated, then associates each box to
the nearest soldier vertically below/above it.  If anything is ambiguous the
caller should fall back to the manual team list.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class NameTag:
    x: int
    y: int
    width: int
    height: int
    color: tuple[int, int, int]  # BGR

    @property
    def cx(self) -> float:
        return self.x + self.width / 2.0

    @property
    def cy(self) -> float:
        return self.y + self.height / 2.0


def _merge_boxes(
    boxes: list[tuple[int, int, int, int]]
) -> list[tuple[int, int, int, int]]:
    """Merge white fragments of one tag split by its black text."""
    boxes = sorted(boxes, key=lambda box: (box[1], box[0]))
    merged: list[list[int]] = []
    for x, y, width, height in boxes:
        placed = False
        for group in merged:
            gx, gy, gw, gh = group
            overlap = min(y + height, gy + gh) - max(y, gy)
            gap = max(x, gx) - min(x + width, gx + gw)
            if overlap >= 0.5 * min(height, gh) and gap <= 5:
                nx = min(x, gx)
                ny = min(y, gy)
                group[0] = nx
                group[1] = ny
                group[2] = max(x + width, gx + gw) - nx
                group[3] = max(y + height, gy + gh) - ny
                placed = True
                break
        if not placed:
            merged.append([x, y, width, height])
    return [(g[0], g[1], g[2], g[3]) for g in merged]


def detect_name_tags(
    frame: np.ndarray, plot_rect: tuple[int, int, int, int]
) -> list[NameTag]:
    """Return conservative white name boxes with a saturated border."""
    height, width = frame.shape[:2]
    x0, y0, x1, y1 = plot_rect
    x0 = max(0, min(int(x0), width))
    x1 = max(0, min(int(x1), width))
    y0 = max(0, min(int(y0), height))
    y1 = max(0, min(int(y1), height))
    if x1 <= x0 or y1 <= y0:
        return []

    b, g, r = cv2.split(frame)
    minimum = np.minimum(np.minimum(b, g), r)
    maximum = np.maximum(np.maximum(b, g), r)
    white = ((minimum >= 235)).astype(np.uint8)
    # The tag background is translucent: white over open space, light grey
    # over a black obstacle.  The grey mask is only accepted when the box is
    # surrounded by dark terrain, which keeps open-space antialiasing out.
    gray = (
        (minimum >= 120)
        & (maximum <= 228)
        & ((maximum.astype(np.int16) - minimum) <= 25)
    ).astype(np.uint8)
    fragments: list[tuple[int, int, int, int]] = []
    for mask, require_dark in ((white, False), (gray, True)):
        region = np.zeros_like(mask)
        region[y0:y1, x0:x1] = mask[y0:y1, x0:x1]
        count, _labels, stats, _centroids = (
            cv2.connectedComponentsWithStats(region, connectivity=8)
        )
        for index in range(1, count):
            x, y, w, h, area = stats[index]
            if not (8 <= h <= 26 and 10 <= w <= 170 and area >= 35):
                continue
            if require_dark:
                pad = 4
                xa = max(0, x - pad)
                ya = max(0, y - pad)
                xb = min(width, x + w + pad)
                yb = min(height, y + h + pad)
                ring = frame[ya:yb, xa:xb]
                if ring.size == 0:
                    continue
                dark = (ring.max(axis=2) < 80).mean()
                if dark < 0.2:
                    continue
            fragments.append((int(x), int(y), int(w), int(h)))

    tags: list[NameTag] = []
    for x, y, w, h in _merge_boxes(fragments):
        if not (8 <= h <= 28 and 12 <= w <= 180):
            continue
        pad = 3
        xa = max(0, x - pad)
        ya = max(0, y - pad)
        xb = min(width, x + w + pad)
        yb = min(height, y + h + pad)
        crop = frame[ya:yb, xa:xb]
        if crop.size == 0:
            continue
        maximum = crop.max(axis=2).astype(np.int16)
        minimum = crop.min(axis=2).astype(np.int16)
        # A player colour is random and can be low-saturation grey.  Sample a
        # ring just outside the white/grey interior, not the interior itself;
        # this still excludes white background and black terrain/text.
        ring = np.ones(crop.shape[:2], dtype=bool)
        ring[pad : pad + h, pad : pad + w] = False
        border = ring & (minimum < 225) & (maximum > 40)
        if int(border.sum()) < 8:
            continue
        colors = crop[border]
        color = np.median(colors, axis=0)
        tags.append(
            NameTag(
                x=int(x),
                y=int(y),
                width=int(w),
                height=int(h),
                color=(
                    int(color[0]),
                    int(color[1]),
                    int(color[2]),
                ),
            )
        )
    return tags


def associate_tags(
    soldiers,
    tags: list[NameTag],
    *,
    max_dx: float = 35.0,
    min_dy: float = 6.0,
    max_dy: float = 42.0,
) -> dict[int, tuple[int, int, int]]:
    """Map soldier index to the colour of its nearest name box.

    Tags can be above the soldier normally, or below it when the soldier is at
    the top edge, so only the absolute vertical distance is limited.
    """
    assigned: dict[int, tuple[int, int, int]] = {}
    used: set[int] = set()
    candidates: list[tuple[float, int, tuple[int, int, int]]] = []
    for tag in tags:
        for soldier in soldiers:
            dx = abs(soldier.px - tag.cx)
            dy = abs(soldier.py - tag.cy)
            if dx > max_dx or not min_dy <= dy <= max_dy:
                continue
            candidates.append((dx + 0.7 * dy, soldier.index, tag.color))
    candidates.sort(key=lambda item: item[0])
    for _score, index, color in candidates:
        if index in assigned:
            continue
        assigned[index] = color
        used.add(index)
    return assigned


def color_distance(
    first: tuple[int, int, int], second: tuple[int, int, int]
) -> float:
    return float(
        np.sqrt(
            (first[0] - second[0]) ** 2
            + (first[1] - second[1]) ** 2
            + (first[2] - second[2]) ** 2
        )
    )


def group_by_color(
    colors: dict[int, tuple[int, int, int]],
    shooter_index: int,
    tolerance: float = 30.0,
) -> set[int] | None:
    """All soldiers whose tag colour matches the shooter's, or None."""
    shooter_color = colors.get(shooter_index)
    if shooter_color is None:
        return None
    return {
        index
        for index, color in colors.items()
        if color_distance(shooter_color, color) <= tolerance
    }
