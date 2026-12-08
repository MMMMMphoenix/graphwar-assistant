"""Name-tag colour grouping used by the live overlay."""

from __future__ import annotations

from types import SimpleNamespace

import cv2
import numpy as np

from gwbot.perception.name_tags import (
    associate_tags,
    detect_name_tags,
    group_by_color,
)


def test_detect_tags_over_white_and_black_background() -> None:
    frame = np.full((120, 240, 3), 255, dtype=np.uint8)
    # A dark obstacle behind the second tag makes its interior translucent
    # grey rather than pure white.
    frame[50:120, 0:120] = 0

    # White tag over open space.
    cv2.rectangle(frame, (150, 20), (190, 34), (180, 80, 180), 1)
    # Grey tag over the black obstacle, same player colour.
    cv2.rectangle(frame, (40, 60), (80, 74), (160, 160, 160), -1)
    cv2.rectangle(frame, (40, 60), (80, 74), (180, 80, 180), 1)

    tags = detect_name_tags(frame, (0, 0, 240, 120))
    assert len(tags) >= 2

    soldiers = [
        SimpleNamespace(index=0, px=170.0, py=55.0),
        SimpleNamespace(index=1, px=60.0, py=95.0),
    ]
    colors = associate_tags(soldiers, tags)
    assert 0 in colors and 1 in colors
    assert group_by_color(colors, 0) == {0, 1}
    assert group_by_color(colors, 1) == {0, 1}


def test_group_by_color_keeps_different_players_apart() -> None:
    colors = {
        0: (30, 30, 220),   # red-ish
        1: (30, 30, 220),   # same player
        2: (220, 30, 30),   # blue-ish
    }
    assert group_by_color(colors, 0) == {0, 1}
    assert group_by_color(colors, 2) == {2}
    assert group_by_color(colors, 99) is None
