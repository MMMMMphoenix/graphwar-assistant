"""Automatic team and facing classification from soldier sprites + name tags.

In Graphwar, every Team 1 soldier is drawn facing right (dark beret on the
top-left, yellow face on the bottom-right) and every Team 2 soldier is drawn
horizontally mirrored facing left (dark beret on the top-right, yellow face
on the bottom-left).  This visual asymmetry is invariant to:

* multiple players/bots on the same team having different name-tag colours;
* occluded or clipped name tags;
* soldier index shifts after kills;
* spawn positions near the centre of the map.

Name-tag border colour grouping (``name_tags.py``) is fused as a secondary
signal to resolve any soldier whose sprite is partially obscured.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .name_tags import associate_tags, detect_name_tags, group_by_color


@dataclass(frozen=True)
class SoldierFacing:
    """Sprite-derived facing classification for one soldier."""

    index: int
    facing: int  # +1 = right (Team 1), -1 = left (Team 2), 0 = uncertain
    score: float  # yellow_dx - dark_dx (positive -> facing right)
    confidence: float  # [0, 1]


@dataclass(frozen=True)
class AutoTeamResult:
    """Automatic team partition and shooter facing for one live frame."""

    allies: frozenset[int]
    enemies: frozenset[int]
    shooter_facing: int  # +1 or -1
    facings: dict[int, SoldierFacing]
    tag_group: frozenset[int]
    tag_colors: dict[int, tuple[int, int, int]]
    uncertain: bool
    mode: str  # "auto_sprite", "auto_sprite+extra", "auto_tags", ...


def classify_soldier_facing(
    frame: np.ndarray,
    px: float,
    py: float,
    *,
    index: int = 0,
    window_radius: int = 10,
    min_score: float = 1.2,
) -> SoldierFacing:
    """Classify one soldier's facing (+1 right / -1 left / 0 uncertain).

    Locates the yellow face pixels inside a small window around ``(px, py)``,
    then compares the horizontal centroid of the yellow face against the
    horizontal centroid of the dark beret pixels in the upper half of the
    soldier disc.  On real Graphwar frames this produces scores around +6 for
    Team 1 (facing right) and -6 for Team 2 (facing left).
    """
    height, width = frame.shape[:2]
    cx = int(round(px))
    cy = int(round(py))
    x0 = max(0, cx - window_radius)
    x1 = min(width, cx + window_radius + 1)
    y0 = max(0, cy - window_radius)
    y1 = min(height, cy + window_radius + 1)
    if x1 - x0 < 5 or y1 - y0 < 5:
        return SoldierFacing(index=index, facing=0, score=0.0, confidence=0.0)

    patch = frame[y0:y1, x0:x1]
    ph, pw = patch.shape[:2]
    yy, xx = np.mgrid[0:ph, 0:pw]
    dx = xx - (px - x0)
    dy = yy - (py - y0)
    in_disc = (dx * dx + dy * dy) <= (8.5 * 8.5)

    b = patch[:, :, 0].astype(np.int16)
    g = patch[:, :, 1].astype(np.int16)
    r = patch[:, :, 2].astype(np.int16)

    yellow = in_disc & (r > 150) & (g > 130) & (b < 115) & ((r - b) > 55)
    if int(yellow.sum()) < 4:
        return SoldierFacing(index=index, facing=0, score=0.0, confidence=0.0)

    # Anchor dark-cap search around the yellow face so a small detection
    # offset (e.g. the -4.76 px y bias before ring correction) still captures
    # the beret cleanly without grabbing nearby black terrain.
    ycx = float(xx[yellow].mean())
    ycy = float(yy[yellow].mean())
    rel_x = xx - ycx
    rel_y = yy - ycy
    near_face = (rel_x * rel_x + rel_y * rel_y) <= (9.0 * 9.0)
    dark = (
        in_disc
        & near_face
        & (r < 100)
        & (g < 100)
        & (b < 100)
        & (dy <= 1.5)
    )
    if int(dark.sum()) < 3:
        # Fallback: relax dy constraint if the centre was shifted down.
        dark = in_disc & near_face & (r < 100) & (g < 100) & (b < 100)
    if int(dark.sum()) < 3:
        return SoldierFacing(index=index, facing=0, score=0.0, confidence=0.0)

    ydx = float(dx[yellow].mean())
    ddx = float(dx[dark].mean())
    score = ydx - ddx
    confidence = min(1.0, abs(score) / 5.0)
    if score >= min_score:
        facing = 1
    elif score <= -min_score:
        facing = -1
    else:
        facing = 0
    return SoldierFacing(
        index=index, facing=facing, score=score, confidence=confidence
    )


def detect_soldier_facings(
    frame: np.ndarray,
    soldiers,
) -> dict[int, SoldierFacing]:
    """Classify sprite facing for every detected soldier."""
    return {
        int(soldier.index): classify_soldier_facing(
            frame,
            float(soldier.px),
            float(soldier.py),
            index=int(soldier.index),
        )
        for soldier in soldiers
    }


def auto_group_team(
    frame: np.ndarray,
    plot_rect: tuple[int, int, int, int],
    soldiers,
    shooter_index: int,
    *,
    extra_allies: set[int] | tuple[int, ...] = (),
    tag_colors: dict[int, tuple[int, int, int]] | None = None,
    team_split_px: float = 385.0,
) -> AutoTeamResult:
    """Automatically partition all soldiers into allies and enemies.

    Uses soldier sprite facing as the primary team signal (same facing == same
    team), fused with name-tag border colours for same-player confirmation and
    uncertain-sprite fallback.  Never requires manual teammate input for
    standard Graphwar matches.
    """
    if tag_colors is None:
        tag_colors = associate_tags(
            soldiers, detect_name_tags(frame, plot_rect)
        )
    tag_group_raw = group_by_color(tag_colors, shooter_index)
    tag_group = frozenset(tag_group_raw or ())

    facings = detect_soldier_facings(frame, soldiers)
    shooter = next(
        (s for s in soldiers if int(s.index) == shooter_index), None
    )
    shooter_info = facings.get(shooter_index)
    shooter_facing = shooter_info.facing if shooter_info is not None else 0

    # If the shooter's own sprite is obscured, infer from same-color teammates.
    if shooter_facing == 0 and tag_group:
        votes = [
            facings[idx].facing
            for idx in tag_group
            if idx in facings and facings[idx].facing != 0
        ]
        if votes:
            shooter_facing = 1 if sum(votes) >= 0 else -1

    # Last-resort facing fallback: spawn half.
    if shooter_facing == 0:
        sx = float(shooter.px) if shooter is not None else 0.0
        shooter_facing = 1 if sx < team_split_px else -1

    allies: set[int] = set(int(i) for i in extra_allies)
    allies.discard(shooter_index)
    # Same-color name-tag group is always same player -> ally.
    for idx in tag_group:
        if idx != shooter_index:
            allies.add(idx)

    confident_count = 0
    for soldier in soldiers:
        idx = int(soldier.index)
        if idx == shooter_index:
            continue
        info = facings.get(idx)
        if info is not None and info.facing != 0:
            confident_count += 1
            if info.facing == shooter_facing:
                allies.add(idx)

    enemies = frozenset(
        int(s.index)
        for s in soldiers
        if int(s.index) != shooter_index and int(s.index) not in allies
    )
    uncertain = (
        shooter_info is None or shooter_info.facing == 0
    ) and len(soldiers) > 1 and confident_count < max(1, len(soldiers) - 1)
    mode = "auto_sprite+extra" if extra_allies else "auto_sprite"
    return AutoTeamResult(
        allies=frozenset(allies),
        enemies=enemies,
        shooter_facing=shooter_facing,
        facings=facings,
        tag_group=tag_group,
        tag_colors=dict(tag_colors),
        uncertain=uncertain,
        mode=mode,
    )
