"""Always-on-top, read-only recommendation panel for the live game.

The panel watches the Java client with ``PrintWindow``, finds the light-red
ring that marks the active soldier, and (on your turn) runs the same
perception -> ShotContext -> GA -> expression path as ``recommend.py``.  It
shows the top expressions and can copy or paste one into the formula field.
It never presses Fire and never injects into or reads memory from the game.

Usage (from ``botmain``)::

    py -3 scripts/overlay.py --team 1,2,3,4,6,7

``--team`` is the set of your soldier indices **including the current
shooter**.  The panel subtracts the shooter automatically, so the same list
keeps working when the turn passes to a teammate.  By default (auto-sides),
soldiers on the shooter's half of the map are treated as teammates; this is
robust to duplicate names and to index shifts after a death.  Fill ``--team``
only to override that, pass ``--no-auto-sides`` for unusual maps, or
``--solo`` for a one-soldier team.  If you do not know the indices, press
"士兵列表" to see the numbered table.

Even when a manual list is used, each candidate is audited against the
geometric half-map grouping.  A candidate that hits a same-half soldier is
marked "同侧", the row turns red, and pasting is refused unless the danger
override is ticked.  Results are invalidated if the red ring moves to another
shooter, which protects duplicate-name soldiers from a stale expression.
Every result/copy/paste is appended to ``debug/recommend/overlay_log.jsonl``.

Auto mode polls once per second, but only solves when the formula field and
Fire button look enabled (a heuristic: the field is white and the button is
yellow).  Turn detection is still approximate; use "立即刷新" if it misses a
turn.  Auto mode is intentionally conservative because the red ring can also
appear on a bot's turn.

The GA is the live generator.  The MLP is not connected to this panel yet.
Terrain-remodelling candidates are omitted here; use ``recommend.py`` for
those.  Only use this in a private room, offline, or against built-in bots.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import queue
import sys
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT / "src", ROOT / "scripts", ROOT / "tools"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import recommend as live  # noqa: E402
from gwbot.perception import state as perception  # noqa: E402
from gwbot.learning.infer import infer_context  # noqa: E402
from gwbot.learning.mlp import load_model  # noqa: E402
from gwbot.sim import simulate  # noqa: E402
from gwbot.perception.name_tags import (  # noqa: E402
    associate_tags,
    detect_name_tags,
    group_by_color,
)
from gwbot.perception.team_vision import auto_group_team  # noqa: E402
from gwbot.perception.terrain_mask import extract_terrain_mask  # noqa: E402
from gwbot.perception.state import Team  # noqa: E402
from gwbot.solver import (  # noqa: E402
    GameEvaluator,
    SolveConfig,
    TerrainConfig,
    compile_expression,
    path_candidates,
    solve_shots,
    solve_terrain_shots,
)
from gwbot.solver.legality import (  # noqa: E402
    genome_problems,
    trajectory_problems,
)

ORIGIN = live.ORIGIN
# Capture coordinates at the project's 1176x886 DPI-scaled client.  The game
# canvas is fixed at 770x450, so these UI offsets are stable on this machine.
FORMULA_BOX = (205, 486, 460, 503)
FIRE_BUTTON = (145, 520, 285, 552)
FORMULA_CLICK = (
    (FORMULA_BOX[0] + FORMULA_BOX[2]) // 2,
    (FORMULA_BOX[1] + FORMULA_BOX[3]) // 2,
)
POLL_MS = 900
TURN_ABSENT_RESET_S = 1.0
# GraphServer.generateSoldier: team 1 spawns at x in [7, 378], team 2 at
# [392, 763] (it adds 385 for team 2).  The split is therefore 385, not the
# world-origin cross at 400; using 400 misclassifies a team-2 soldier at
# x=392..399 as being alone on the left.
TEAM_SPLIT_PX = 385.0

BG = "#0f172a"
PANEL = "#1e293b"
CARD_BORDER = "#334155"
INPUT_BG = "#0b1220"
FG = "#f1f5f9"
MUTED = "#94a3b8"
ACCENT = "#38bdf8"
OK = "#22c55e"
WARN = "#f59e0b"
ERROR = "#f43f5e"


class TurnError(RuntimeError):
    """A live turn could not be read or solved."""


@dataclass(frozen=True)
class CandidateView:
    rank: int
    expression: str
    hits: tuple[int, ...]
    friendly: int
    angle: float
    family: str
    score: float
    side_friendly: tuple[int, ...] = ()
    trajectory: object | None = None
    source: str = "ga"


@dataclass(frozen=True)
class TerrainView:
    expression: str
    value: float
    opened: int
    removed_px: int
    obstacle: int


@dataclass
class TurnResult:
    shooter_index: int
    shooter_world_x: float
    facing: int
    allies: tuple[int, ...]
    candidates: list[CandidateView]
    soldier_table: str
    overlay: Path | None
    elapsed_s: float
    turn_key: tuple[int, int, int]
    mode: str = "manual"
    shooter_px: tuple[float, float] = (0.0, 0.0)
    ring_px: tuple[float, float] = (0.0, 0.0)
    side_allies: tuple[int, ...] = ()
    stop_reason: str = ""
    evaluations: int = 0
    exact_checked: int = 0
    seed: int = 0
    team_uncertain: bool = False
    deep: bool = False
    terrain: TerrainView | None = None
    detected: tuple[tuple[int, float, float], ...] = ()
    tag_group: tuple[int, ...] = ()
    tag_colors: tuple[tuple[int, tuple[int, int, int]], ...] = ()
    model: str = "ga"
    # Exact geometry used for this solve, for replaying failed turns offline.
    obstacle_px: tuple[tuple[float, float, float], ...] = ()
    target_px: tuple[tuple[float, float, int], ...] = ()
    plot_rect: tuple[int, int, int, int] | None = None


def toggle_soldier_in_team_text(team_text: str, index: int) -> str:
    """Toggle one soldier index in the comma-separated extra-ally input."""
    try:
        current = parse_team(team_text)
    except ValueError:
        current = set()
    if index in current:
        current.discard(index)
    else:
        current.add(index)
    return ",".join(str(i) for i in sorted(current))


def hit_test_preview_soldier(
    click_x: float,
    click_y: float,
    preview_size: tuple[int, int],
    plot_rect: tuple[int, int, int, int] | None,
    detected: tuple[tuple[int, float, float], ...],
    *,
    max_distance_px: float = 18.0,
) -> int | None:
    """Map a click on the embedded preview thumbnail to the nearest soldier idx."""
    if not detected or preview_size[0] <= 0 or preview_size[1] <= 0:
        return None
    x0, y0, x1, y1 = plot_rect or (15, 15, 785, 465)
    pw = max(1.0, float(x1 - x0))
    ph = max(1.0, float(y1 - y0))
    cap_x = x0 + (float(click_x) / float(preview_size[0])) * pw
    cap_y = y0 + (float(click_y) / float(preview_size[1])) * ph
    best_idx: int | None = None
    best_d2 = max_distance_px * max_distance_px
    for idx, sx, sy in detected:
        d2 = (sx - cap_x) ** 2 + (sy - cap_y) ** 2
        if d2 <= best_d2:
            best_d2 = d2
            best_idx = int(idx)
    return best_idx


def parse_team(text: str) -> set[int]:
    """Parse ``1, 2,3`` into ``{1,2,3}``; raise ValueError on bad input."""
    values: set[int] = set()
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            index = int(part)
        except ValueError as exc:
            raise ValueError(f"无效编号: {part}") from exc
        if index < 0:
            raise ValueError(f"编号不能为负: {part}")
        values.add(index)
    return values


def formula_click_point(
    plot_rect: tuple[int, int, int, int] | None = None,
) -> tuple[int, int]:
    """Return the formula input click point relative to ``plot_rect``."""
    if plot_rect is None:
        return FORMULA_CLICK
    left, _top, _right, bottom = plot_rect
    return (int(left) + 317, int(bottom) + 29)


def detect_active_ring(frame, plot_rect, soldiers):
    """Detect the active shooter red ring, falling back when occluded."""
    ring = live.find_active_ring(frame, plot_rect)
    if ring is None and soldiers:
        ring = find_active_ring_fallback(frame, plot_rect, soldiers)
    return ring


def fire_ready(
    frame: np.ndarray, plot_rect: tuple[int, int, int, int] | None = None
) -> bool:
    """Return True when the local player's controls look enabled.

    Checks the Fire button's bright orange-yellow text first (immune to long
    black formulas or blue selection highlights inside the formula box), and
    checks the 90th-percentile brightness of the formula field instead of its
    raw mean so typed/pasted formulas never trigger false negatives.
    """
    height, width = frame.shape[:2]
    if plot_rect is None:
        plot_rect = (15, 15, 784, 465)
    left, _top, _right, bottom = plot_rect
    bx0, by0 = left + 130, bottom + 55
    bx1, by1 = left + 270, bottom + 87
    if bx1 <= width and by1 <= height:
        button = frame[by0:by1, bx0:bx1]
        if button.size > 0:
            b, g, r = cv2.split(button)
            yellow = float(((r > 180) & (g > 140) & (b < 120)).mean())
            if yellow <= 0.012:
                return False
            fx0, fy0 = left + 190, bottom + 21
            fx1, fy1 = left + 445, bottom + 38
            if fx1 <= width and fy1 <= height:
                field = frame[fy0:fy1, fx0:fx1]
                if field.size > 0 and float(np.percentile(field, 90)) < 220.0:
                    return False
            return True
    return True


def find_active_ring_fallback(frame, plot_rect, soldiers):
    """Find the active ring even when terrain occludes part of it.

    ``recommend.find_active_ring`` requires one clean 18-24 px ring component.
    A black obstacle can split the ring, which made the overlay miss a live
    turn (the game still showed the red ring visually).  Count ring-coloured
    pixels in a 32x32 window around each soldier and use their centroid.
    """
    b, g, r = cv2.split(frame)
    red = (
        (r > 200)
        & (g >= 80)
        & (g <= 180)
        & (b >= 80)
        & (b <= 180)
        & (np.abs(g.astype(int) - b.astype(int)) <= 25)
        & ((r.astype(int) - g.astype(int)) >= 70)
    )
    x0, y0, x1, y1 = plot_rect
    red[: max(0, y0), :] = False
    red[max(0, y1) :, :] = False
    red[:, : max(0, x0)] = False
    red[:, max(0, x1) :] = False
    best = None
    height, width = red.shape[:2]
    for soldier in soldiers:
        cx = int(round(soldier.px))
        cy = int(round(soldier.py))
        left = max(0, cx - 16)
        right = min(width, cx + 17)
        top = max(0, cy - 16)
        bottom = min(height, cy + 17)
        if right <= left or bottom <= top:
            continue
        count = int(red[top:bottom, left:right].sum())
        if count < 18:
            continue
        ys, xs = np.nonzero(red[top:bottom, left:right])
        if xs.size == 0:
            continue
        ring_cx = left + float(xs.mean())
        ring_cy = top + float(ys.mean())
        dx = ring_cx - soldier.px
        dy = ring_cy - soldier.py
        if dx * dx + dy * dy > 12.0 * 12.0:
            continue
        if best is None or count > best[2]:
            best = (ring_cx, ring_cy, count)
    return best


def waiting_message(exc: Exception) -> str:
    text = str(exc)
    low = text.lower()
    if "no soldiers" in low:
        return "等待对局（大厅/菜单没有士兵）"
    if "not found" in low and "window" in low:
        return "等待游戏窗口（请先打开 Graphwar）"
    if "drawable client" in low:
        return "等待游戏窗口（窗口不可绘制或已最小化）"
    return f"等待对局：{text}"


def resolve_allies(
    team_indices: set[int],
    shooter_index: int,
    soldier_count: int,
    solo: bool,
) -> set[int]:
    """Resolve the manual team list into allies, with a friendly-fire guard.

    The UI has no team recognition, so an empty list in a multi-soldier frame
    is ambiguous.  Require either an explicit ``solo`` flag or at least one
    teammate other than the shooter before the GA is allowed to run.
    """
    if solo:
        return set()
    allies = set(team_indices)
    allies.discard(shooter_index)
    for index in allies:
        if not 0 <= index < soldier_count:
            raise TurnError(
                f"队友编号 {index} 超出范围（当前 {soldier_count} 个士兵）"
            )
    if soldier_count > 2 and not allies:
        raise TurnError(
            "画面里有多个士兵，但队友列表为空或只有射手；"
            "请把你自己所有士兵的 idx（含当前射手和同名士兵）"
            "填进编号框，或勾选 solo（确实无队友）"
        )
    return allies


def reindex_left_to_right(soldiers):
    """Give every soldier a stable visual index: 0 is leftmost on x.

    Perception now labels soldiers left-to-right itself, so this is a
    defensive no-op kept for callers that build soldier lists by hand.  It
    still re-indexes by screenshot x so the printed teammate table and the
    manual ``idx`` input match what the player sees.  Soldiers never move, so
    only deaths shift the numbering.
    """
    ordered = sorted(soldiers, key=lambda soldier: (soldier.px, soldier.py))
    for index, soldier in enumerate(ordered):
        soldier.index = index
    return ordered


def _vector_curve(function):
    """Wrap a scalar ``f(x)`` so ``simulate`` can evaluate a numpy array.

    ``compile_expression`` returns a scalar function, but ``gwbot.sim.simulate``
    asks for a vector curve (it samples many x at once in the fast path).  The
    earlier oscillation code passed the scalar straight in, which raised inside
    numpy and was swallowed by the candidate guard, so the experiment silently
    simulated nothing.  This adapter keeps both worlds working.
    """

    def curve(xs):
        array = np.asarray(xs, dtype=float)
        flat = array.reshape(-1)
        values = np.array(
            [function(float(value)) for value in flat], dtype=float
        )
        return values.reshape(array.shape)

    return curve


def oscillate_candidates(
    context,
    candidates: list[CandidateView],
    target_soldiers: list[int],
    audit_allies: set[int],
    *,
    max_extra: int = 3,
) -> list[CandidateView]:
    """Add a phase-aligned sine ripple to the best trends.

    The idea is "broad trend + small oscillation": the base curve carries the
    shot into the enemy group, and a small sine makes it sweep up and down so
    one arc can cross several soldiers at different heights.  The phase is not
    blind: for every candidate we put a peak or trough exactly on one enemy's
    forward x, and subtract the ripple value there, so the modified curve still
    passes through that enemy at its original height.  The ripple then only
    changes the path *between* enemies.

    Frequency comes from the enemy x span (1-3 full waves across the group),
    amplitude from a short ladder around one soldier radius.  Every variant is
    exact-simulated; a variant is kept only when it hits more enemies than the
    base candidate and hits no teammate.
    """
    enemies: list[tuple[float, float]] = []  # (world x, world y)
    facing_x0 = float(context.shooter_facing_x)
    for target in context.targets:
        if target.friendly:
            continue
        world_x = float(context.facing_x(target.x))
        if world_x - facing_x0 <= 0.5:
            continue
        enemies.append((world_x, float(context.world_y(target.y))))
    if len(enemies) < 2:
        return []

    ordered = sorted(enemies, key=lambda item: item[0])
    # Anchor on the nearest two enemies: a curve that already reaches one of
    # them keeps that hit exactly, and the ripple is spent on the others.
    anchors = ordered[:2]

    extras: list[CandidateView] = []
    seen: set[str] = set()
    for candidate in candidates[:2]:
        try:
            base = compile_expression(candidate.expression)
        except Exception:  # noqa: BLE001 - keep the original candidate
            continue
        base_hits = len(candidate.hits)
        for anchor_x, _anchor_y in anchors:
            for target_x, target_y in ordered:
                dx = target_x - anchor_x
                if abs(dx) < 0.4:
                    continue
                try:
                    base_target = float(base(target_x))
                except Exception:  # noqa: BLE001
                    continue
                needed = target_y - base_target
                if abs(needed) < 0.15 or abs(needed) > 2.2:
                    continue
                # Build sin(w*(x - x0) + phi) with a zero at the anchor.  Pick
                # the wave number so that, a quarter wave later, the sine is
                # exactly +/-1 at the target: the extra A then lands on the
                # target's height while leaving the anchor untouched.
                for half_waves in (0, 1):
                    frequency = (math.pi / 2.0 + 2.0 * math.pi * half_waves) / abs(dx)
                    if not 0.4 <= frequency <= 8.0:
                        continue
                    phase = -frequency * (anchor_x - facing_x0)
                    for sign in (1.0, -1.0):
                        # sin(w*dx) = sign(dx) * sign for this wave number.
                        direction = sign * (1.0 if dx > 0 else -1.0)
                        amplitude = needed / direction
                        if abs(amplitude) > 2.2:
                            continue
                        expression = (
                            f"({candidate.expression}) + {amplitude:.4f}*"
                            f"sin({frequency:.4f}*(x - ({facing_x0:.5f})) "
                            f"+ ({phase:.5f}))"
                        )
                        if expression in seen:
                            continue
                        seen.add(expression)
                        try:
                            function = compile_expression(expression)
                            curve = _vector_curve(function)
                            fast_trajectory = simulate(
                                curve, context, exact=False, scalar=function
                            )
                        except Exception:  # noqa: BLE001
                            continue
                        fast_enemy = [
                            hit
                            for hit in fast_trajectory.hits
                            if not context.targets[hit.target].friendly
                        ]
                        fast_friendly = [
                            hit
                            for hit in fast_trajectory.hits
                            if context.targets[hit.target].friendly
                        ]
                        if fast_friendly or len(fast_enemy) <= base_hits:
                            continue
                        trajectory = simulate(
                            curve, context, exact=True, scalar=function
                        )
                        hits = tuple(
                            target_soldiers[hit.target]
                            for hit in trajectory.hits
                            if not context.targets[hit.target].friendly
                        )
                        friendly = sum(
                            1
                            for hit in trajectory.hits
                            if context.targets[hit.target].friendly
                        )
                        if friendly or len(hits) <= base_hits:
                            continue
                        extras.append(
                            CandidateView(
                                rank=0,
                                expression=expression,
                                hits=hits,
                                friendly=0,
                                angle=float(
                                    np.degrees(trajectory.start_angle)
                                ),
                                family="ripple",
                                score=float(len(hits) * 10),
                                side_friendly=tuple(
                                    index
                                    for index in hits
                                    if index in audit_allies
                                ),
                                trajectory=trajectory,
                                source=f"{candidate.source}+ripple",
                            )
                        )
    extras.sort(key=lambda item: (-len(item.hits), item.angle))
    return extras[:max_extra]


def infer_side_allies(soldiers, shooter_index: int) -> set[int]:
    """All soldiers on the shooter's spawn half.

    Graphwar's server spawns team 1 in the left 385 px and team 2 in the right
    385 px (x += 385 for team 2), and soldiers never move.  Using the spawn
    split rather than the world-origin cross avoids misclassifying a team-2
    soldier near the center.  It is robust to duplicate names and index
    shifts; the caller can still use a manual list.
    """
    shooter = soldiers[shooter_index]
    shooter_left = shooter.px < TEAM_SPLIT_PX
    return {
        soldier.index
        for soldier in soldiers
        if soldier.index != shooter_index
        and (soldier.px < TEAM_SPLIT_PX) == shooter_left
    }


def infer_facing(soldiers, shooter_index: int, allies: set[int]) -> int:
    """Fire toward the side with more non-allies.

    Spawn positions are not a reliable team indicator, so the old
    ``x < 385`` rule can point a near-centre shooter the wrong way.  Once the
    user's teammates are known, the enemy majority is a much safer direction.
    """
    shooter = soldiers[shooter_index]
    enemies = [
        soldier
        for soldier in soldiers
        if soldier.index != shooter_index and soldier.index not in allies
    ]
    if not enemies:
        return 1 if shooter.px < TEAM_SPLIT_PX else -1
    left = sum(1 for soldier in enemies if soldier.px < shooter.px)
    right = len(enemies) - left
    if left == right:
        return 1 if shooter.px < TEAM_SPLIT_PX else -1
    return 1 if right > left else -1


def side_table(
    soldiers,
    active_index: int | None = None,
    tag_colors: dict[int, tuple[int, int, int]] | None = None,
) -> str:
    """Human-readable index/position/colour table; names are not used."""
    colors = tag_colors or {}
    lines = ["idx  px                world              位置  颜色"]
    for soldier in soldiers:
        wx = (soldier.px - ORIGIN[0]) / 15.4
        wy = (ORIGIN[1] - soldier.py) / 15.4
        side = "左" if soldier.px < ORIGIN[0] else "右"
        mark = "*" if soldier.index == active_index else " "
        color = colors.get(soldier.index)
        color_text = (
            f"#{color[2]:02x}{color[1]:02x}{color[0]:02x}"
            if color is not None
            else "-"
        )
        lines.append(
            f"{mark}{soldier.index:>2}  "
            f"({soldier.px:6.1f},{soldier.py:6.1f})  "
            f"({wx:7.2f},{wy:6.2f})  {side}    {color_text}"
        )
    lines.append(
        "同色名字牌属于同一操作者；左/右只是地图位置，不代表队伍。"
        "名字牌旁边没有编号圈的是漏检士兵。"
    )
    return "\n".join(lines)


def append_log(entry: dict) -> None:
    path = ROOT / "debug" / "recommend" / "overlay_log.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **entry,
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _nearest_soldier(soldiers, ring):
    distances = [
        (s.px - ring[0]) ** 2 + (s.py - ring[1]) ** 2 for s in soldiers
    ]
    index = int(np.argmin(distances))
    distance = float(np.sqrt(min(distances)))
    return index, distance


def analyse_capture(
    state,
    frame: np.ndarray,
    team_indices: set[int],
    budget_ms: int,
    top_k: int,
    solo: bool = False,
    auto_sides: bool = False,
    seed: int = 0,
    deep: bool = False,
    allow_side_hits: bool = False,
    tag_grouping: bool = True,
    facing_override: int = 0,
    model_mode: str = "ga",
    mlp_params: dict | None = None,
    mlp_config=None,
    mlp_ga_fallback: bool = True,
    ripple_boost: bool = True,
    pure_model: bool = False,
) -> TurnResult:
    """Run the live pipeline on one already-captured frame."""
    soldiers = reindex_left_to_right(list(state.soldiers))
    if not soldiers:
        raise TurnError("画面里没有识别到士兵")
    ring = detect_active_ring(frame, state.plot_rect, soldiers)
    if ring is None:
        raise TurnError("没有检测到当前回合的红圈（可能不是你的回合）")
    shooter_index, distance = _nearest_soldier(soldiers, ring)
    if distance > 15.0:
        raise TurnError("红圈附近没有士兵；请检查窗口或改用 recommend.py")

    shooter = soldiers[shooter_index]
    dx = ring[0] - shooter.px
    dy = ring[1] - shooter.py
    if abs(dx) <= 4.0 and abs(dy) <= 8.0:
        for soldier in soldiers:
            soldier.px += dx
            soldier.py += dy
            soldier.x += dx / 15.4
            soldier.y -= dy / 15.4

    side_allies = infer_side_allies(soldiers, shooter_index)
    # Name-tag colours identify one player's soldiers regardless of name,
    # position or the index reshuffle after a death.  This is the primary
    # same-operator signal; manual indices are extra allies/fallback.
    tag_colors = associate_tags(
        soldiers, detect_name_tags(frame, state.plot_rect)
    )
    tag_group = (
        group_by_color(tag_colors, shooter_index)
        if tag_grouping
        else None
    )
    sprite_team = (
        auto_group_team(
            frame,
            state.plot_rect,
            soldiers,
            shooter_index,
            extra_allies=set(team_indices),
            tag_colors=tag_colors,
            team_split_px=TEAM_SPLIT_PX,
        )
        if tag_grouping
        else None
    )
    sprite_confident = (
        sprite_team is not None
        and not sprite_team.uncertain
        and shooter_index in sprite_team.facings
        and sprite_team.facings[shooter_index].facing != 0
    )

    extra = set(team_indices)
    extra.discard(shooter_index)
    for index in extra:
        if not 0 <= index < len(soldiers):
            raise TurnError(
                f"额外队友 idx {index} 超出范围"
                f"（当前 {len(soldiers)} 个士兵）"
            )

    if solo:
        # Solo is explicit; guard against same-colour and same-half soldiers
        # that the user may have forgotten are theirs.
        guard = set(tag_group or ())
        if sprite_confident and sprite_team is not None:
            guard |= set(sprite_team.allies)
        guard.discard(shooter_index)
        if auto_sides:
            guard |= side_allies
        if guard and not allow_side_hits:
            badges = ",".join(str(i) for i in sorted(guard))
            raise TurnError(
                f"勾了 solo，但还检测到可能是你方士兵 {badges}；"
                "solo 会把他们当敌人。请取消 solo，"
                "或勾“忽略同侧警告（危险）”"
            )
        allies = set()
        mode = "solo"
    elif sprite_confident and sprite_team is not None:
        allies = set(sprite_team.allies) | extra
        allies.discard(shooter_index)
        mode = "auto+extra" if extra else "auto"
    elif tag_grouping and tag_group is not None:
        allies = (set(tag_group) | extra) - {shooter_index}
        mode = "tags+extra" if extra else "tags"
    elif auto_sides:
        allies = set(side_allies) | extra
        mode = "sides+extra" if extra else "sides"
    elif team_indices:
        allies = resolve_allies(
            team_indices, shooter_index, len(soldiers), solo=False
        )
        mode = "manual"
    else:
        raise TurnError(
            "没有分队信息：请填写队友 idx、勾选“自动识别队友”，"
            "或勾选 solo"
        )
    # Half-map audit only applies to the experimental side mode.
    audit_allies = side_allies if mode.startswith("sides") else set()
    team_uncertain = (
        mode == "sides" and not allies and len(soldiers) > 1
    ) or (
        mode.startswith("tags")
        and tag_group is not None
        and len(tag_group) <= 1
        and len(soldiers) > 1
    )

    for soldier in soldiers:
        if soldier.index == shooter_index:
            soldier.team = Team.SELF
        elif soldier.index in allies:
            soldier.team = Team.ALLY
        else:
            soldier.team = Team.ENEMY

    if facing_override in (-1, 1):
        facing = int(facing_override)
    elif sprite_confident and sprite_team is not None:
        facing = int(sprite_team.shooter_facing)
    else:
        facing = infer_facing(soldiers, shooter_index, allies)
    terrain_mask = extract_terrain_mask(
        frame,
        state.plot_rect,
        soldiers,
        origin_px=ORIGIN,
    )
    context = live.build_context(
        soldiers,
        state.obstacles,
        shooter_index=shooter_index,
        allies=allies,
        facing=facing,
        plot_rect=state.plot_rect,
        terrain_mask=terrain_mask,
    )
    target_soldiers = [
        soldier.index for soldier in soldiers if soldier.index != shooter_index
    ]
    candidates: list[CandidateView] = []
    if model_mode == "mlp":
        if mlp_params is None or mlp_config is None:
            raise TurnError("MLP 模型未加载；先确认 models/mlp_v1.npz 存在")
        started = time.perf_counter()
        recommendations = infer_context(
            context,
            mlp_params,
            mlp_config,
            top_k=max(int(top_k), 1),
            refine=True,
            ga_fallback=bool(mlp_ga_fallback) and not pure_model,
            time_budget_s=max(int(budget_ms), 1) / 1000.0,
            use_cascade=not pure_model,
        )
        solve_elapsed = time.perf_counter() - started
        stop_reason = "mlp_refined" if recommendations else "mlp_no_hit"
        evaluations = 0
        exact_checked = len(recommendations)
        for recommendation in recommendations:
            hits = tuple(
                target_soldiers[index] for index in recommendation.hits
            )
            candidates.append(
                CandidateView(
                    rank=recommendation.rank,
                    expression=recommendation.expression,
                    hits=hits,
                    friendly=recommendation.friendly,
                    angle=recommendation.angle,
                    family=recommendation.family,
                    score=recommendation.score,
                    side_friendly=tuple(
                        index for index in hits if index in audit_allies
                    ),
                    trajectory=recommendation.trajectory,
                    source=recommendation.source,
                )
            )
    else:
        solution = solve_shots(
            context,
            SolveConfig(
                time_budget_s=max(int(budget_ms), 1) / 1000.0,
                population_size=100 if deep else 60,
                generations=50 if deep else 30,
                max_evaluations=12000 if deep else 4000,
                target_repairs=3 if deep else 2,
                refine_candidates=3 if deep else 2,
                top_k=max(int(top_k), 1),
                exact_candidates=max(
                    24 if deep else 12, 2 * max(int(top_k), 1)
                ),
                seed=int(seed),
                use_path=not pure_model,
            ),
        )
        solve_elapsed = float(solution.elapsed_s)
        stop_reason = str(solution.stop_reason)
        evaluations = int(solution.evaluations)
        exact_checked = int(solution.exact_checked)
        for rank, candidate in enumerate(solution.candidates, start=1):
            evaluation = candidate.evaluation
            hits = tuple(target_soldiers[i] for i in evaluation.hit_set)
            candidates.append(
                CandidateView(
                    rank=rank,
                    expression=candidate.expression,
                    hits=hits,
                    friendly=evaluation.friendly_hits,
                    angle=float(
                        np.degrees(candidate.trajectory.start_angle)
                    ),
                    family=candidate.genome.family.value,
                    score=float(evaluation.score),
                    side_friendly=tuple(
                        index for index in hits if index in audit_allies
                    ),
                    trajectory=candidate.trajectory,
                )
            )

    # Adaptive narrow-corridor fallback: if the conservative 2 px safety
    # dilation sealed an ultra-tight gap and produced zero hits, retry the
    # deterministic visibility-shortcut path planner once with 1 px dilation.
    if not pure_model and not any(item.hits for item in candidates):
        tight_mask = extract_terrain_mask(
            frame,
            state.plot_rect,
            soldiers,
            origin_px=ORIGIN,
            safety_dilate_px=1,
        )
        tight_ctx = live.build_context(
            soldiers,
            state.obstacles,
            shooter_index=shooter_index,
            allies=allies,
            facing=facing,
            plot_rect=state.plot_rect,
            terrain_mask=tight_mask,
        )
        tight_exact = GameEvaluator(tight_ctx, exact=True)
        tight_found: list[CandidateView] = []
        for pg in path_candidates(tight_ctx):
            if genome_problems(pg, tight_ctx, max_chars=240):
                continue
            ev, tr = tight_exact.evaluate_with_trajectory(pg)
            if not ev.hit_set or ev.friendly_hits > 0:
                continue
            if trajectory_problems(tr, friendly_hits=ev.friendly_hits, allow_friendly=False):
                continue
            hits = tuple(target_soldiers[i] for i in ev.hit_set)
            tight_found.append(
                CandidateView(
                    rank=0,
                    expression=pg.expression_at(tight_ctx.shooter_facing_x),
                    hits=hits,
                    friendly=int(ev.friendly_hits),
                    angle=float(np.degrees(tr.start_angle)),
                    family=pg.family.value,
                    score=float(ev.score),
                    trajectory=tr,
                    side_friendly=tuple(
                        i for i in hits if i in audit_allies
                    ),
                    source="path-1px",
                )
            )
        if tight_found:
            tight_found.sort(key=lambda c: (-len(c.hits), c.friendly, len(c.expression)))
            candidates = [
                replace(c, rank=i) for i, c in enumerate(tight_found[:top_k], start=1)
            ]
            context = tight_ctx
            stop_reason = "tight_path"
            exact_checked += len(tight_found)

    # The MLP can return several proposals that all miss.  Keep the honest
    # list only when nothing hits; as soon as one candidate hits, drop the
    # guaranteed misses so the panel does not invite copying a bad shot.
    if model_mode == "mlp" and any(item.hits for item in candidates):
        candidates = [item for item in candidates if item.hits]
        candidates = [
            replace(item, rank=index)
            for index, item in enumerate(candidates, start=1)
        ]

    extras = (
        oscillate_candidates(
            context, candidates, target_soldiers, audit_allies
        )
        if ripple_boost
        else []
    )
    if extras:
        candidates.extend(extras)
        candidates.sort(
            key=lambda candidate: (
                -len(candidate.hits),
                candidate.friendly,
                candidate.expression,
            )
        )
        candidates = [
            replace(candidate, rank=index)
            for index, candidate in enumerate(candidates, start=1)
        ]
        exact_checked += len(extras)

    terrain: TerrainView | None = None
    if not any(candidate.hits for candidate in candidates):
        # A fully blocked kill channel - or an MLP whose proposals all miss -
        # is not the same as "the tool has no output": the terrain pass can
        # still recommend a crater shot to dig through.  Label it separately;
        # it is not a kill.
        try:
            terrain_solution = solve_terrain_shots(
                context,
                TerrainConfig(
                    time_budget_s=min(
                        1.5, max(int(budget_ms), 1) / 1000.0
                    ),
                    top_k=3,
                    seed=int(seed),
                ),
            )
        except Exception:  # noqa: BLE001 - terrain is a fallback
            terrain_solution = None
        if terrain_solution is not None and terrain_solution.candidates:
            top = terrain_solution.candidates[0]
            terrain = TerrainView(
                expression=top.expression,
                value=float(top.value.value),
                opened=len(top.value.opened_our),
                removed_px=int(top.value.removed_px),
                obstacle=int(top.target.obstacle_index),
            )

    # Persist the exact geometry of every solve, and the frame of a failed
    # one, so "GA found nothing" can be replayed offline instead of guessed.
    diagnostics = ROOT / "debug" / "recommend"
    try:
        diagnostics.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(diagnostics / "last_turn.png"), frame)
        if not candidates and terrain is None:
            cv2.imwrite(str(diagnostics / "failed_turn.png"), frame)
            payload = {
                "shooter_index": int(shooter_index),
                "shooter_px": [float(shooter.px), float(shooter.py)],
                "facing": int(facing),
                "allies": sorted(int(index) for index in allies),
                "mode": mode,
                "stop_reason": str(stop_reason),
                "model": model_mode,
                "detected": [
                    [int(s.index), round(float(s.px), 1), round(float(s.py), 1)]
                    for s in soldiers
                ],
                "targets_px": [
                    [
                        round(float(target.x), 1),
                        round(float(target.y), 1),
                        int(target.friendly),
                    ]
                    for target in context.targets
                ],
                "obstacles_px": [
                    [
                        round(float(obstacle.x), 1),
                        round(float(obstacle.y), 1),
                        round(float(obstacle.r), 1),
                    ]
                    for obstacle in context.obstacles
                ],
            }
            (diagnostics / "failed_state.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
    except Exception:  # noqa: BLE001 - diagnostics must never break a turn
        pass

    overlay: Path | None = None
    if candidates:
        overlay = ROOT / "debug" / "recommend" / "overlay_ui.png"
        live.draw_overlay(
            frame,
            soldiers,
            shooter_index,
            allies,
            ring,
            [
                candidate.trajectory
                for candidate in candidates
                if candidate.trajectory is not None
            ],
            overlay,
        )

    return TurnResult(
        shooter_index=shooter_index,
        shooter_world_x=float(context.shooter_facing_x),
        facing=facing,
        allies=tuple(sorted(allies)),
        candidates=candidates,
        soldier_table=live.soldier_table(soldiers),
        overlay=overlay,
        elapsed_s=float(solve_elapsed),
        turn_key=(
            shooter_index,
            int(round(ring[0] / 6.0)),
            int(round(ring[1] / 6.0)),
        ),
        mode=mode,
        shooter_px=(float(shooter.px), float(shooter.py)),
        ring_px=(float(ring[0]), float(ring[1])),
        side_allies=tuple(sorted(side_allies)),
        stop_reason=str(stop_reason),
        evaluations=int(evaluations),
        exact_checked=int(exact_checked),
        seed=int(seed),
        team_uncertain=bool(team_uncertain),
        deep=bool(deep),
        terrain=terrain,
        detected=tuple(
            (int(s.index), round(float(s.px), 1), round(float(s.py), 1))
            for s in soldiers
        ),
        tag_group=tuple(sorted(tag_group or ())),
        tag_colors=tuple(sorted(tag_colors.items())),
        model=model_mode,
        obstacle_px=tuple(
            (round(float(obstacle.x), 1), round(float(obstacle.y), 1),
             round(float(obstacle.r), 1))
            for obstacle in context.obstacles
        ),
        target_px=tuple(
            (round(float(target.x), 1), round(float(target.y), 1),
             1 if target.friendly else 0)
            for target in context.targets
        ),
        plot_rect=tuple(int(v) for v in state.plot_rect),
    )


def analyse_live(
    window: str,
    team_indices: set[int],
    budget_ms: int,
    top_k: int,
    solo: bool = False,
    auto_sides: bool = False,
    seed: int = 0,
    deep: bool = False,
    allow_side_hits: bool = False,
    tag_grouping: bool = True,
    facing_override: int = 0,
    model_mode: str = "ga",
    mlp_params: dict | None = None,
    mlp_config=None,
    mlp_ga_fallback: bool = True,
    ripple_boost: bool = True,
    pure_model: bool = False,
) -> TurnResult:
    try:
        state, frame = perception.capture_state(window)
    except ValueError as exc:
        raise TurnError(str(exc)) from exc
    return analyse_capture(
        state,
        frame,
        team_indices,
        budget_ms,
        top_k,
        solo=solo,
        auto_sides=auto_sides,
        seed=seed,
        deep=deep,
        allow_side_hits=allow_side_hits,
        tag_grouping=tag_grouping,
        facing_override=facing_override,
        model_mode=model_mode,
        mlp_params=mlp_params,
        mlp_config=mlp_config,
        mlp_ga_fallback=mlp_ga_fallback,
        ripple_boost=ripple_boost,
        pure_model=pure_model,
    )


class OverlayApp:
    def __init__(
        self,
        window: str,
        team_text: str,
        budget_ms: int,
        top_k: int,
        auto: bool,
        solo: bool = False,
        auto_sides: bool = False,
        seed: int = 0,
        facing: int = 0,
        model_mode: str = "ga",
        mlp_ga_fallback: bool = True,
    ) -> None:
        self.window = window
        self.team_text = team_text
        self.budget_ms = int(budget_ms)
        self.top_k = int(top_k)
        self.auto_on = bool(auto)
        self.solo_on = bool(solo)
        self.auto_sides_on = bool(auto_sides) and not self.solo_on
        self.live_seed = int(seed)
        self.allow_side_hits = False
        self.deep_on = False
        self.tag_grouping_on = True
        self.facing_value = int(facing) if int(facing) in (-1, 1) else 0
        self.model_mode = model_mode if model_mode in ("ga", "mlp") else "ga"
        self.mlp_ga_fallback = bool(mlp_ga_fallback)
        self.ripple_boost_on = True
        self.pure_model_on = False
        self.only_my_turn_on = False
        self.mlp_params = None
        self.mlp_config = None
        self.mlp_load_error = ""
        try:
            self.mlp_params, mlp_card = load_model(
                ROOT / "models" / "mlp_v1.npz"
            )
            self.mlp_config = mlp_card.config
        except Exception as exc:  # noqa: BLE001 - GA still works
            self.mlp_load_error = str(exc)
        self.stop = False
        self.busy = False
        self.lock = threading.Lock()
        # Plain (non-Tk) settings are the only values the auto thread reads.
        self.settings_lock = threading.Lock()
        self.settings_valid = True
        self.team_indices = parse_team(team_text)
        self.live_budget_ms = max(300, int(budget_ms))
        self.live_top_k = max(1, min(10, int(top_k)))
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self._last_key: tuple[int, int, int] | None = None
        self.candidates: list[CandidateView] = []
        self.terrain: TerrainView | None = None
        self.last_result: TurnResult | None = None
        self._last_status: tuple[str, str] | None = None
        self._placed_on_game = False

        self.root = tk.Tk()
        self.root.title("Graphwar 助手 · 只读")
        self.root.configure(bg=BG)
        self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._build_ui()
        self._place_window()
        self._set_status("等待游戏窗口…", "waiting")
        self.root.after(120, self._poll)
        threading.Thread(target=self._auto_loop, daemon=True).start()

    @property
    def last_key(self) -> tuple[int, int, int] | None:
        with self.settings_lock:
            return self._last_key

    @last_key.setter
    def last_key(self, value: tuple[int, int, int] | None) -> None:
        with self.settings_lock:
            self._last_key = value

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Treeview",
            background=PANEL,
            fieldbackground=PANEL,
            foreground=FG,
            rowheight=28,
            borderwidth=0,
            bordercolor=PANEL,
            font=("Consolas", 9),
        )
        style.configure(
            "Treeview.Heading",
            background="#162032",
            foreground=MUTED,
            relief="flat",
            borderwidth=0,
            font=("Microsoft YaHei UI", 8, "bold"),
        )
        style.map(
            "Treeview",
            background=[("selected", "#0369a1")],
            foreground=[("selected", "#ffffff")],
        )
        style.configure(
            "TCombobox",
            fieldbackground=INPUT_BG,
            background=PANEL,
            foreground=FG,
            arrowcolor=ACCENT,
            borderwidth=0,
        )
        style.configure("TCheckbutton", background=PANEL, foreground=FG)

        def _flat_btn(
            parent,
            text: str,
            command,
            *,
            bg: str = "#26354d",
            fg: str = FG,
            active_bg: str = "#334155",
            font=("Microsoft YaHei UI", 9),
            padx: int = 10,
            pady: int = 5,
        ) -> tk.Button:
            return tk.Button(
                parent,
                text=text,
                command=command,
                bg=bg,
                fg=fg,
                activebackground=active_bg,
                activeforeground="#ffffff",
                relief="flat",
                bd=0,
                highlightthickness=0,
                cursor="hand2",
                font=font,
                padx=padx,
                pady=pady,
            )

        def _card(parent, pad: int = 10) -> tk.Frame:
            return tk.Frame(
                parent,
                bg=PANEL,
                padx=pad,
                pady=pad,
                highlightthickness=1,
                highlightbackground=CARD_BORDER,
            )

        shell = tk.Frame(self.root, bg=BG)
        shell.pack(fill="both", expand=True)
        canvas = tk.Canvas(
            shell, bg=BG, highlightthickness=0, bd=0, takefocus=0
        )
        scrollbar = ttk.Scrollbar(
            shell, orient="vertical", command=canvas.yview
        )
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        outer = tk.Frame(canvas, bg=BG, padx=12, pady=12)
        window_id = canvas.create_window((0, 0), window=outer, anchor="nw")
        outer.bind(
            "<Configure>",
            lambda _event: canvas.configure(
                scrollregion=canvas.bbox("all")
            ),
        )
        self._canvas_window = window_id
        self._wrap_labels: list[tk.Widget] = []
        canvas.bind("<Configure>", self._on_canvas_configure)
        self._scroll_canvas = canvas
        self.root.bind_all("<MouseWheel>", self._on_mousewheel)

        # ---- 1. Top Header & Quick Controls ----
        header = tk.Frame(outer, bg=BG)
        header.pack(fill="x", pady=(0, 8))
        title_col = tk.Frame(header, bg=BG)
        title_col.pack(side="left")
        tk.Label(
            title_col,
            text="Graphwar Bot",
            bg=BG,
            fg=FG,
            font=("Microsoft YaHei UI", 14, "bold"),
        ).pack(side="left")
        tk.Label(
            title_col,
            text=" 自动分队 ",
            bg="#0c4a6e",
            fg=ACCENT,
            font=("Microsoft YaHei UI", 8, "bold"),
            padx=4,
            pady=1,
        ).pack(side="left", padx=(8, 0))

        quick = tk.Frame(header, bg=BG)
        quick.pack(side="right")
        self.model_var = tk.StringVar(
            value="MLP" if self.model_mode == "mlp" else "GA"
        )
        model_box = ttk.Combobox(
            quick,
            textvariable=self.model_var,
            values=("GA", "MLP"),
            state="readonly",
            width=5,
        )
        model_box.pack(side="left", padx=(0, 6))
        model_box.bind(
            "<<ComboboxSelected>>", lambda _e: self._model_changed()
        )
        self.auto_var = tk.BooleanVar(value=self.auto_on)
        tk.Checkbutton(
            quick,
            text="自动",
            variable=self.auto_var,
            command=self._auto_changed,
            bg=BG,
            fg=FG,
            selectcolor=PANEL,
            activebackground=BG,
            activeforeground=FG,
            font=("Microsoft YaHei UI", 9),
        ).pack(side="left", padx=(0, 6))
        _flat_btn(
            quick,
            "刷新",
            self.refresh,
            bg="#0284c7",
            fg="#ffffff",
            active_bg="#0369a1",
            font=("Microsoft YaHei UI", 9, "bold"),
            padx=10,
            pady=3,
        ).pack(side="left")

        # Status banner with colored left accent stripe
        status_wrap = tk.Frame(
            outer,
            bg=PANEL,
            highlightthickness=1,
            highlightbackground=CARD_BORDER,
        )
        status_wrap.pack(fill="x", pady=(0, 8))
        self._status_stripe = tk.Frame(status_wrap, bg=ACCENT, width=4)
        self._status_stripe.pack(side="left", fill="y")
        self.status_var = tk.StringVar(value="")
        self.status_label = tk.Label(
            status_wrap,
            textvariable=self.status_var,
            bg=PANEL,
            fg=FG,
            anchor="w",
            justify="left",
            wraplength=440,
            padx=10,
            pady=7,
            font=("Microsoft YaHei UI", 9),
        )
        self.status_label.pack(side="left", fill="x", expand=True)
        self._wrap_labels.append(self.status_label)

        # ---- 2. Hero Live Preview Card ----
        self._preview_size = (440, 256)
        self._preview_photo = None
        preview_card = _card(outer, pad=8)
        preview_card.pack(fill="x", pady=(0, 8))
        preview_head = tk.Frame(preview_card, bg=PANEL)
        preview_head.pack(fill="x", pady=(0, 5))
        tk.Label(
            preview_head,
            text="实时弹道预览",
            bg=PANEL,
            fg=FG,
            font=("Microsoft YaHei UI", 9, "bold"),
        ).pack(side="left")
        tk.Label(
            preview_head,
            text="左键点击士兵可切换友军/敌军",
            bg=PANEL,
            fg=MUTED,
            font=("Microsoft YaHei UI", 8),
        ).pack(side="right")
        self.preview_label = tk.Label(
            preview_card,
            text="等待进入回合自动生成弹道预览…",
            bg=INPUT_BG,
            fg=MUTED,
            width=54,
            height=9,
            cursor="hand2",
            font=("Microsoft YaHei UI", 9),
        )
        self.preview_label.pack(fill="x")
        self.preview_label.bind("<Button-1>", self._on_preview_click)

        # ---- 3. Candidate Recommendations & Primary Actions ----
        cand_card = _card(outer, pad=8)
        cand_card.pack(fill="both", expand=True, pady=(0, 8))
        columns = (
            "rank",
            "expression",
            "hits",
            "friendly",
            "side",
            "angle",
            "family",
            "source",
        )
        self.tree = ttk.Treeview(
            cand_card,
            columns=columns,
            show="headings",
            height=4,
            selectmode="browse",
        )
        headings = {
            "rank": "#",
            "expression": "推荐公式",
            "hits": "命中",
            "friendly": "友伤",
            "side": "同侧",
            "angle": "仰角",
            "family": "类型",
            "source": "来源",
        }
        widths = {
            "rank": 26,
            "expression": 175,
            "hits": 52,
            "friendly": 38,
            "side": 34,
            "angle": 48,
            "family": 42,
            "source": 48,
        }
        for column in columns:
            self.tree.heading(column, text=headings[column])
            self.tree.column(
                column,
                width=widths[column],
                minwidth=26 if column != "expression" else 110,
                anchor="center" if column != "expression" else "w",
                stretch=column == "expression",
            )
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._selection_changed)
        self.tree.bind("<Double-1>", lambda _e: self.paste_first())
        self.tree.tag_configure(
            "danger", background="#4c1d24", foreground="#fecdd3"
        )
        self.tree.tag_configure(
            "miss", background="#1a2234", foreground="#64748b"
        )

        self.detail_var = tk.StringVar(value="等待第一轮推荐…")
        detail_label = tk.Label(
            cand_card,
            textvariable=self.detail_var,
            bg=INPUT_BG,
            fg=ACCENT,
            anchor="w",
            justify="left",
            wraplength=440,
            padx=8,
            pady=6,
            font=("Consolas", 9),
        )
        detail_label.pack(fill="x", pady=(6, 8))
        self._wrap_labels.append(detail_label)

        primary_bar = tk.Frame(cand_card, bg=PANEL)
        primary_bar.pack(fill="x")
        _flat_btn(
            primary_bar,
            "▶ 粘贴选中到游戏",
            self.paste_first,
            bg="#16a34a",
            fg="#ffffff",
            active_bg="#15803d",
            font=("Microsoft YaHei UI", 10, "bold"),
            padx=14,
            pady=7,
        ).pack(side="left", fill="x", expand=True)
        _flat_btn(
            primary_bar,
            "复制公式",
            self.copy_selected,
            bg="#26354d",
            fg=FG,
            padx=10,
            pady=7,
        ).pack(side="left", padx=(6, 0))
        _flat_btn(
            primary_bar,
            "换种子",
            self.bump_seed,
            bg="#26354d",
            fg=FG,
            padx=10,
            pady=7,
        ).pack(side="left", padx=(6, 0))
        _flat_btn(
            primary_bar,
            "大图",
            self.open_overlay,
            bg="#26354d",
            fg=MUTED,
            padx=8,
            pady=7,
        ).pack(side="left", padx=(6, 0))

        # ---- 4. Collapsible Advanced Settings Drawer (closed by default) ----
        self._adv_open = False
        adv_toggle_row = tk.Frame(outer, bg=BG)
        adv_toggle_row.pack(fill="x")
        self._adv_btn = _flat_btn(
            adv_toggle_row,
            "▸ 高级设置（额外队友 / 预算 / 方向 / 破墙 / 调试）",
            self._toggle_advanced,
            bg=BG,
            fg=MUTED,
            active_bg=PANEL,
            font=("Microsoft YaHei UI", 8),
            padx=2,
            pady=4,
        )
        self._adv_btn.pack(side="left")

        self._adv_frame = _card(outer, pad=10)

        settings = tk.Frame(self._adv_frame, bg=PANEL)
        settings.pack(fill="x")

        tk.Label(
            settings,
            text="额外队友(可选)",
            bg=PANEL,
            fg=FG,
            font=("Microsoft YaHei UI", 9),
        ).grid(row=0, column=0, sticky="w")
        self.team_var = tk.StringVar(value=self.team_text)
        self.team_entry = tk.Entry(
            settings,
            textvariable=self.team_var,
            width=20,
            bg=INPUT_BG,
            fg=FG,
            insertbackground=FG,
            relief="flat",
        )
        self.team_entry.grid(row=0, column=1, sticky="w", padx=(6, 8))
        self.team_entry.bind("<KeyRelease>", lambda _e: self._settings_changed())

        tk.Label(
            settings,
            text="方向",
            bg=PANEL,
            fg=MUTED,
            font=("Microsoft YaHei UI", 9),
        ).grid(row=0, column=2, sticky="e", padx=(4, 4))
        self.facing_var = tk.StringVar(
            value={0: "自动", 1: "向右", -1: "向左"}[self.facing_value]
        )
        facing_box = ttk.Combobox(
            settings,
            textvariable=self.facing_var,
            values=("自动", "向左", "向右"),
            state="readonly",
            width=6,
        )
        facing_box.grid(row=0, column=3, sticky="w")
        facing_box.bind("<<ComboboxSelected>>", lambda _e: self._facing_changed())

        tk.Label(
            settings,
            text="预算 ms",
            bg=PANEL,
            fg=MUTED,
            font=("Microsoft YaHei UI", 9),
        ).grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.budget_var = tk.IntVar(value=self.budget_ms)
        budget = tk.Spinbox(
            settings,
            from_=300,
            to=10000,
            increment=500,
            textvariable=self.budget_var,
            width=7,
            command=self._settings_changed,
            bg=INPUT_BG,
            fg=FG,
            insertbackground=FG,
            relief="flat",
        )
        budget.grid(row=1, column=1, sticky="w", padx=(6, 8), pady=(6, 0))
        budget.bind("<KeyRelease>", lambda _e: self._settings_changed())

        tk.Label(
            settings,
            text="候选数",
            bg=PANEL,
            fg=MUTED,
            font=("Microsoft YaHei UI", 9),
        ).grid(row=1, column=2, sticky="e", padx=(4, 4), pady=(6, 0))
        self.top_var = tk.IntVar(value=self.top_k)
        top = tk.Spinbox(
            settings,
            from_=1,
            to=10,
            textvariable=self.top_var,
            width=4,
            command=self._settings_changed,
            bg=INPUT_BG,
            fg=FG,
            insertbackground=FG,
            relief="flat",
        )
        top.grid(row=1, column=3, sticky="w", pady=(6, 0))
        top.bind("<KeyRelease>", lambda _e: self._settings_changed())

        checks = tk.Frame(self._adv_frame, bg=PANEL)
        checks.pack(fill="x", pady=(8, 0))
        self.tag_grouping_var = tk.BooleanVar(value=self.tag_grouping_on)
        tk.Checkbutton(
            checks,
            text="自动识别队友",
            variable=self.tag_grouping_var,
            command=self._tag_grouping_changed,
            bg=PANEL,
            fg=FG,
            selectcolor=INPUT_BG,
            activebackground=PANEL,
            activeforeground=FG,
            font=("Microsoft YaHei UI", 9),
        ).grid(row=0, column=0, sticky="w")
        self.deep_var = tk.BooleanVar(value=self.deep_on)
        tk.Checkbutton(
            checks,
            text="深度模式",
            variable=self.deep_var,
            command=self._deep_changed,
            bg=PANEL,
            fg=FG,
            selectcolor=INPUT_BG,
            activebackground=PANEL,
            activeforeground=FG,
            font=("Microsoft YaHei UI", 9),
        ).grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.ripple_var = tk.BooleanVar(value=self.ripple_boost_on)
        tk.Checkbutton(
            checks,
            text="震荡增强",
            variable=self.ripple_var,
            command=self._ripple_changed,
            bg=PANEL,
            fg=FG,
            selectcolor=INPUT_BG,
            activebackground=PANEL,
            activeforeground=FG,
            font=("Microsoft YaHei UI", 9),
        ).grid(row=0, column=2, sticky="w", padx=(8, 0))
        self.fallback_var = tk.BooleanVar(value=self.mlp_ga_fallback)
        tk.Checkbutton(
            checks,
            text="MLP失败兜底GA",
            variable=self.fallback_var,
            command=self._fallback_changed,
            bg=PANEL,
            fg=FG,
            selectcolor=INPUT_BG,
            activebackground=PANEL,
            activeforeground=FG,
            font=("Microsoft YaHei UI", 9),
        ).grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.solo_var = tk.BooleanVar(value=self.solo_on)
        tk.Checkbutton(
            checks,
            text="solo",
            variable=self.solo_var,
            command=self._solo_changed,
            bg=PANEL,
            fg=FG,
            selectcolor=INPUT_BG,
            activebackground=PANEL,
            activeforeground=FG,
            font=("Microsoft YaHei UI", 9),
        ).grid(row=1, column=1, sticky="w", padx=(8, 0), pady=(4, 0))
        self.auto_sides_var = tk.BooleanVar(value=self.auto_sides_on)
        tk.Checkbutton(
            checks,
            text="自动左右",
            variable=self.auto_sides_var,
            command=self._auto_sides_changed,
            bg=PANEL,
            fg=FG,
            selectcolor=INPUT_BG,
            activebackground=PANEL,
            activeforeground=FG,
            font=("Microsoft YaHei UI", 9),
        ).grid(row=1, column=2, sticky="w", padx=(8, 0), pady=(4, 0))
        self.pure_model_var = tk.BooleanVar(value=self.pure_model_on)
        tk.Checkbutton(
            checks,
            text="纯模型(关abs兜底)",
            variable=self.pure_model_var,
            command=self._pure_model_changed,
            bg=PANEL,
            fg=ACCENT,
            selectcolor=INPUT_BG,
            activebackground=PANEL,
            activeforeground=ACCENT,
            font=("Microsoft YaHei UI", 9),
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.only_my_turn_var = tk.BooleanVar(value=self.only_my_turn_on)
        tk.Checkbutton(
            checks,
            text="仅自己回合",
            variable=self.only_my_turn_var,
            command=self._only_my_turn_changed,
            bg=PANEL,
            fg=MUTED,
            selectcolor=INPUT_BG,
            activebackground=PANEL,
            activeforeground=FG,
            font=("Microsoft YaHei UI", 9),
        ).grid(row=2, column=2, sticky="w", padx=(8, 0), pady=(4, 0))

        adv_btns = tk.Frame(self._adv_frame, bg=PANEL)
        adv_btns.pack(fill="x", pady=(8, 0))
        _flat_btn(
            adv_btns, "复制首选", self.copy_first, padx=8, pady=4
        ).pack(side="left")
        _flat_btn(
            adv_btns, "粘贴地形", self.paste_terrain, padx=8, pady=4
        ).pack(side="left", padx=(6, 0))
        _flat_btn(
            adv_btns, "士兵列表", self.show_soldiers, padx=8, pady=4
        ).pack(side="left", padx=(6, 0))
        self.allow_side_var = tk.BooleanVar(value=self.allow_side_hits)
        tk.Checkbutton(
            adv_btns,
            text="忽略同侧警告",
            variable=self.allow_side_var,
            command=self._allow_side_changed,
            bg=PANEL,
            fg=ERROR,
            selectcolor=INPUT_BG,
            activebackground=PANEL,
            activeforeground=ERROR,
            font=("Microsoft YaHei UI", 8),
        ).pack(side="right")

        footer = tk.Label(
            outer,
            text="只读辅助 · 人工确认开火 · 双击候选行可直接粘贴到游戏",
            bg=BG,
            fg="#64748b",
            anchor="w",
            font=("Microsoft YaHei UI", 8),
        )
        footer.pack(fill="x", pady=(6, 0))
        self._wrap_labels.append(footer)

    def _toggle_advanced(self) -> None:
        self._adv_open = not self._adv_open
        if self._adv_open:
            self._adv_btn.configure(text="▾ 收起高级设置", fg=ACCENT)
            self._adv_frame.pack(fill="x", pady=(4, 4))
        else:
            self._adv_btn.configure(
                text="▸ 高级设置（额外队友 / 预算 / 方向 / 破墙 / 调试）",
                fg=MUTED,
            )
            self._adv_frame.pack_forget()

    def _pure_model_changed(self) -> None:
        enabled = bool(self.pure_model_var.get())
        with self.settings_lock:
            self.pure_model_on = enabled
        self.last_key = None
        self._set_status(
            "纯模型模式已开启（关闭 abs 折线兜底，适合论文对比）"
            if enabled
            else "标准模式（允许 abs 折线兜底）",
            "waiting",
        )
        self.refresh()

    def _only_my_turn_changed(self) -> None:
        enabled = bool(self.only_my_turn_var.get())
        with self.settings_lock:
            self.only_my_turn_on = enabled
        self.last_key = None
        self._set_status(
            "仅在自己回合触发（检查 Fire 按钮与公式框）"
            if enabled
            else "任意亮红圈士兵自动求解（不拦截 Fire 状态）",
            "waiting",
        )

    def _on_canvas_configure(self, event) -> None:
        """Keep the content frame and wrapped labels inside the canvas."""
        self._scroll_canvas.itemconfigure(
            self._canvas_window, width=max(1, event.width)
        )
        wrap = max(260, event.width - 24)
        for label in self._wrap_labels:
            try:
                label.configure(wraplength=wrap)
            except tk.TclError:
                pass

    def _on_mousewheel(self, event) -> None:
        """Scroll the settings panel; no-op when everything already fits."""
        canvas = getattr(self, "_scroll_canvas", None)
        if canvas is None:
            return
        first, last = canvas.yview()
        if first <= 0.0 and last >= 1.0:
            return
        delta = int(event.delta)
        if delta == 0:
            return
        steps = max(1, abs(delta) // 120)
        canvas.yview_scroll(-steps if delta > 0 else steps, "units")

    def _place_window(self) -> None:
        width, height = 720, 700
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        x, y = 20, 60
        try:
            import game_window as gw  # local tool, optional

            hwnd = gw.find_game_window()
            x, y = gw.client_origin(hwnd)
            x += 1185
        except (Exception, SystemExit):
            # find_game_window raises SystemExit when the game is closed.
            pass
        x = max(0, min(x, screen_w - width - 20))
        y = max(0, min(y, screen_h - height - 20))
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.minsize(520, 460)
        try:
            self.root.update_idletasks()
            print(
                f"[overlay] screen={screen_w}x{screen_h} "
                f"dpi={self.root.winfo_fpixels('1i'):.0f} "
                f"tk_scaling={float(self.root.tk.call('tk', 'scaling')):.2f} "
                f"geometry={self.root.winfo_geometry()}",
                flush=True,
            )
        except (AttributeError, tk.TclError):
            pass

    # -------------------------------------------------------------- settings
    def _snapshot(
        self,
    ) -> tuple[
        str,
        set[int],
        int,
        int,
        bool,
        bool,
        int,
        bool,
        bool,
        bool,
        int,
        str,
        bool,
        bool,
    ] | None:
        """Copy plain settings for a worker; never touches Tk variables."""
        with self.settings_lock:
            if not self.settings_valid:
                return None
            return (
                self.window,
                set(self.team_indices),
                self.live_budget_ms,
                self.live_top_k,
                self.solo_on,
                self.auto_sides_on,
                self.live_seed,
                self.deep_on,
                self.allow_side_hits,
                self.tag_grouping_on,
                self.facing_value,
                self.model_mode,
                self.mlp_ga_fallback,
                self.ripple_boost_on,
            )

    def _settings_changed(self) -> None:
        """Validate the entries on the Tk thread and publish plain values."""
        text = self.team_var.get().strip()
        try:
            with self.settings_lock:
                ignore_team = self.solo_on
            team = set() if ignore_team else parse_team(text)
            budget = max(300, int(self.budget_var.get()))
            top_k = max(1, min(10, int(self.top_var.get())))
        except (ValueError, tk.TclError) as exc:
            with self.settings_lock:
                self.settings_valid = False
            self._set_status(f"设置错误：{exc}", "error")
            return
        with self.settings_lock:
            self.team_indices = team
            self.live_budget_ms = budget
            self.live_top_k = top_k
            self.settings_valid = True
        self.last_key = None
        if not text and not self.auto_sides_on and not self.solo_on:
            self._set_status(
                "手动模式：请填队友编号，或勾选自动左右分组",
                "waiting",
            )
        elif self.status_var.get().startswith("设置错误"):
            self._set_status("设置已更新", "waiting")

    def _auto_changed(self) -> None:
        self.auto_on = bool(self.auto_var.get())
        if self.auto_on:
            self.last_key = None
            self._set_status("自动刷新已开启", "waiting")
        else:
            self._set_status("自动刷新已关闭", "waiting")

    def _solo_changed(self) -> None:
        solo = bool(self.solo_var.get())
        self.team_entry.configure(state="normal")
        with self.settings_lock:
            self.solo_on = solo
            if solo:
                self.settings_valid = True
                self.auto_sides_on = False
        if solo:
            self.auto_sides_var.set(False)
        self.last_key = None
        if solo:
            self._set_status(
                "solo 模式：同侧若有士兵会拒绝求解，避免误伤队友",
                "waiting",
            )
        else:
            self._settings_changed()

    def _model_changed(self) -> None:
        mode = self.model_var.get().lower()
        if mode == "mlp" and self.mlp_params is None:
            self.model_var.set("GA")
            self._set_status(
                f"MLP 模型未加载：{self.mlp_load_error or 'models/mlp_v1.npz'}",
                "error",
            )
            return
        with self.settings_lock:
            self.model_mode = mode
        self.last_key = None
        self._set_status(
            "模型：MLP + 坐标精修" if mode == "mlp" else "模型：GA",
            "waiting",
        )
        self._settings_changed()
        self.refresh()

    def _fallback_changed(self) -> None:
        enabled = bool(self.fallback_var.get())
        with self.settings_lock:
            self.mlp_ga_fallback = enabled
        self.last_key = None
        self._set_status(
            "MLP 失败时自动 GA 兜底" if enabled else "MLP 失败时不兜底",
            "waiting",
        )
        self.refresh()

    def _facing_changed(self) -> None:
        text = self.facing_var.get()
        value = {"自动": 0, "向左": -1, "向右": 1}.get(text, 0)
        with self.settings_lock:
            self.facing_value = value
        self.last_key = None
        self._set_status(
            "方向自动（敌人多数）"
            if value == 0
            else f"方向锁定：{'向右' if value > 0 else '向左'}",
            "waiting",
        )
        self._settings_changed()

    def _tag_grouping_changed(self) -> None:
        enabled = bool(self.tag_grouping_var.get())
        with self.settings_lock:
            self.tag_grouping_on = enabled
        self.last_key = None
        self._set_status(
            "按名字牌颜色分组已开启"
            if enabled
            else "颜色分组已关闭：请用队友 idx 或自动左右",
            "waiting",
        )
        self._settings_changed()

    def _auto_sides_changed(self) -> None:
        auto_sides = bool(self.auto_sides_var.get())
        with self.settings_lock:
            self.auto_sides_on = auto_sides
            if auto_sides:
                self.solo_on = False
        if auto_sides:
            self.solo_var.set(False)
        self.team_entry.configure(state="normal")
        self.last_key = None
        self._set_status(
            "自动左右分组已开启（编号作为额外队友，可留空）"
            if auto_sides
            else "自动分组已关闭：编号框是完整队友列表",
            "waiting",
        )
        self._settings_changed()

    def _allow_side_changed(self) -> None:
        allow = bool(self.allow_side_var.get())
        with self.settings_lock:
            self.allow_side_hits = allow
        if allow:
            self._set_status("已允许同侧命中：请自行确认，默认不建议", "error")
        else:
            self._set_status("同侧命中会阻止粘贴", "waiting")

    def _deep_changed(self) -> None:
        deep = bool(self.deep_var.get())
        with self.settings_lock:
            self.deep_on = deep
        self.last_key = None
        if deep:
            self.budget_var.set(5000)
            self.top_var.set(8)
            self._settings_changed()
            self._set_status(
                "深度模式：100 种群 / 50 代 / 12000 评估 / 5 秒", "waiting"
            )
        else:
            self.budget_var.set(1500)
            self.top_var.set(5)
            self._settings_changed()
            self._set_status("标准模式：60 种群 / 30 代 / 4000 评估", "waiting")
        self.refresh()

    def _ripple_changed(self) -> None:
        enabled = bool(self.ripple_var.get())
        with self.settings_lock:
            self.ripple_boost_on = enabled
        self.last_key = None
        if enabled:
            self._set_status(
                "震荡增强：在趋势上按敌人位置对齐相位叠加小正弦，"
                "只保留 exact 复核后多杀且无友伤的候选",
                "waiting",
            )
        else:
            self._set_status("震荡增强已关闭", "waiting")
        self.refresh()

    def bump_seed(self) -> None:
        with self.settings_lock:
            self.live_seed += 1
            seed = self.live_seed
        self.last_key = None
        self._set_status(f"已换种子：{seed}", "waiting")
        self.refresh()

    # ---------------------------------------------------------------- status
    def _post(self, kind: str, payload: object) -> None:
        self.events.put((kind, payload))

    def _set_status(self, text: str, kind: str = "waiting") -> None:
        colors = {
            "waiting": MUTED,
            "computing": ACCENT,
            "ok": OK,
            "error": ERROR,
        }
        color = colors.get(kind, MUTED)
        self.status_var.set(text)
        self.status_label.configure(fg=color)
        if hasattr(self, "_status_stripe"):
            self._status_stripe.configure(bg=color)
        self._last_status = (text, kind)

    def _poll(self) -> None:
        while True:
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "status":
                text, tone = payload  # type: ignore[misc]
                if self._last_status != (text, tone):
                    self._set_status(text, tone)
            elif kind == "error":
                text = str(payload)
                if self._last_status != (text, "error"):
                    self._set_status(text, "error")
            elif kind == "result":
                self._show_result(payload)  # type: ignore[arg-type]
            elif kind == "place":
                self._place_window()
        if not self.stop:
            self.root.after(120, self._poll)

    def _show_result(self, result: TurnResult) -> None:
        self.last_result = result
        self.candidates = result.candidates
        self.terrain = result.terrain
        self.tree.delete(*self.tree.get_children())
        for candidate in result.candidates:
            self.tree.insert(
                "",
                "end",
                values=(
                    candidate.rank,
                    candidate.expression,
                    ",".join(str(i) for i in candidate.hits) or "-",
                    candidate.friendly,
                    ",".join(str(i) for i in candidate.side_friendly) or "-",
                    f"{candidate.angle:+.2f}°",
                    {
                        "path": "折线",
                        "ripple": "震荡",
                    }.get(candidate.family, candidate.family),
                    candidate.source.upper(),
                ),
                tags=(
                    ("danger",)
                    if candidate.side_friendly
                    else ("miss",)
                    if not candidate.hits
                    else ()
                ),
            )
        children = self.tree.get_children()
        if children:
            self.tree.selection_set(children[0])
            self.tree.focus(children[0])

        mode_label = {
            "auto": "自动分队",
            "auto+extra": "自动分队+额外",
            "tags": "名字牌颜色",
            "tags+extra": "颜色+额外",
            "sides": "自动左右",
            "sides+extra": "自动+额外",
            "manual": "手动编号",
            "solo": "solo",
        }.get(result.mode, result.mode)
        if result.deep:
            mode_label += "·深度"
        model_label = "MLP" if result.model == "mlp" else "GA"
        allies_text = ",".join(str(i) for i in result.allies) or "无"
        stamp = time.strftime("%H:%M:%S")
        side_badges = sorted(
            {
                index
                for candidate in result.candidates
                for index in candidate.side_friendly
            }
        )
        if result.candidates:
            hit_text = ",".join(
                str(i) for i in result.candidates[0].hits
            ) or "-"
            warning = (
                " · 警告：同侧命中 " + ",".join(str(i) for i in side_badges)
                if side_badges
                else ""
            )
            if result.team_uncertain:
                if result.mode.startswith("tags"):
                    warning += (
                        " · 颜色分组只识别到射手；若有同色队友可能漏检，"
                        "请核对士兵列表"
                    )
                else:
                    warning += " · 分队不确定：半场只检测到射手，若有队友可能漏检"
            self._set_status(
                f"完成[{stamp}] · 射手 {result.shooter_index}"
                f"@({result.shooter_px[0]:.0f},{result.shooter_px[1]:.0f}) · "
                f"{model_label} · {mode_label} · 队友 {allies_text} · "
                f"检测 {len(result.detected)} 士兵 · "
                f"{len(result.candidates)} 候选 · 首选命中 {hit_text} · "
                f"{result.elapsed_s:.2f}s{warning}",
                "error" if (side_badges or result.team_uncertain) else "ok",
            )
        elif result.terrain is not None:
            self._set_status(
                f"射手 {result.shooter_index}"
                f"@({result.shooter_px[0]:.0f},{result.shooter_px[1]:.0f})："
                f"没有击杀解；地形候选（破地形，不是击杀）："
                f"{result.terrain.expression} · "
                f"value={result.terrain.value:+.2f} · "
                f"opened={result.terrain.opened}",
                "error",
            )
        else:
            self._set_status(
                f"射手 {result.shooter_index}"
                f"@({result.shooter_px[0]:.0f},{result.shooter_px[1]:.0f})："
                f"没有击杀解，地形通道也没有候选（stop={result.stop_reason}, "
                f"evals={result.evaluations}, exact={result.exact_checked}, "
                f"seed={result.seed}）",
                "error",
            )

        if result.candidates:
            first = result.candidates[0]
            self.detail_var.set(
                f"{first.expression}\n"
                f"射手 {result.shooter_index} @ "
                f"({result.shooter_px[0]:.1f},{result.shooter_px[1]:.1f}) · "
                f"红圈 ({result.ring_px[0]:.1f},{result.ring_px[1]:.1f}) · "
                f"方向 {result.facing:+d} · {model_label} · {mode_label} · "
                f"叠加图：{result.overlay}"
            )
        elif result.terrain is not None:
            terrain = result.terrain
            self.detail_var.set(
                f"无击杀解。地形候选（破地形，不是击杀）：\n"
                f"{terrain.expression}\n"
                f"value={terrain.value:+.2f} · opened={terrain.opened} · "
                f"removed={terrain.removed_px}px · obstacle={terrain.obstacle}\n"
                "点“粘贴地形”写入公式框；开火仍由你确认。"
            )
        else:
            self.detail_var.set(
                "没有击杀解，地形通道也没有候选：可提高预算/候选数、"
                "点“换种子”，或检查地形和队友编号。"
            )

        self._update_preview(result)
        append_log(
            {
                "event": "result",
                "shooter": result.shooter_index,
                "shooter_px": [round(v, 2) for v in result.shooter_px],
                "ring_px": [round(v, 2) for v in result.ring_px],
                "facing": result.facing,
                "model": result.model,
                "mode": result.mode,
                "allies": list(result.allies),
                "side_allies": list(result.side_allies),
                "stop_reason": result.stop_reason,
                "evaluations": result.evaluations,
                "exact_checked": result.exact_checked,
                "seed": result.seed,
                "deep": result.deep,
                "team_uncertain": result.team_uncertain,
                "detected": [
                    {"idx": idx, "px": px, "py": py}
                    for idx, px, py in result.detected
                ],
                "obstacles_px": [list(item) for item in result.obstacle_px],
                "targets_px": [list(item) for item in result.target_px],
                "tag_group": list(result.tag_group),
                "tag_colors": {
                    str(idx): list(color)
                    for idx, color in result.tag_colors
                },
                "elapsed_s": round(result.elapsed_s, 3),
                "candidates": [
                    {
                        "rank": candidate.rank,
                        "expression": candidate.expression,
                        "hits": list(candidate.hits),
                        "friendly": candidate.friendly,
                        "side_friendly": list(candidate.side_friendly),
                        "angle": round(candidate.angle, 3),
                    }
                    for candidate in result.candidates
                ],
                "terrain": (
                    {
                        "expression": result.terrain.expression,
                        "value": result.terrain.value,
                        "opened": result.terrain.opened,
                        "removed_px": result.terrain.removed_px,
                        "obstacle": result.terrain.obstacle,
                    }
                    if result.terrain is not None
                    else None
                ),
            }
        )

    def _selection_changed(self, _event=None) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        values = self.tree.item(selection[0], "values")
        if len(values) >= 2:
            candidate = self._candidate_by_expression(str(values[1]))
            if candidate is not None:
                hits = ",".join(str(i) for i in candidate.hits) or "-"
                side = (
                    ",".join(str(i) for i in candidate.side_friendly) or "无"
                )
                self.detail_var.set(
                    f"{candidate.expression}\n"
                    f"命中 {hits} · 声明友伤 {candidate.friendly} · "
                    f"同侧命中 {side} · "
                    f"角度 {candidate.angle:+.2f}° · {candidate.family} · "
                    f"score {candidate.score:.2f}"
                )

    def _update_preview(self, result: TurnResult) -> None:
        """Render the latest overlay image directly inside the panel."""
        if not hasattr(self, "preview_label"):
            return
        path = result.overlay
        if path is None or not Path(path).exists():
            return
        try:
            from PIL import Image, ImageTk

            img = Image.open(path)
            if result.plot_rect is not None:
                x0, y0, x1, y1 = result.plot_rect
                x0 = max(0, min(x0, img.width - 1))
                y0 = max(0, min(y0, img.height - 1))
                x1 = max(x0 + 1, min(x1, img.width))
                y1 = max(y0 + 1, min(y1, img.height))
                img = img.crop((x0, y0, x1, y1))
            img = img.resize(self._preview_size, Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(img)
            self._preview_photo = photo
            self.preview_label.configure(
                image=photo,
                text="",
                width=self._preview_size[0],
                height=self._preview_size[1],
            )
        except Exception:  # noqa: BLE001 - preview is optional convenience
            pass

    def _on_preview_click(self, event) -> None:
        """Click a soldier on the embedded preview to toggle extra ally."""
        if self.last_result is None:
            return
        idx = hit_test_preview_soldier(
            event.x,
            event.y,
            self._preview_size,
            self.last_result.plot_rect,
            self.last_result.detected,
        )
        if idx is None or idx == self.last_result.shooter_index:
            return
        updated = toggle_soldier_in_team_text(self.team_var.get(), idx)
        self.team_var.set(updated)
        self._settings_changed()
        self._set_status(
            f"已切换士兵 {idx} 友军状态（额外队友：{updated or '无'}），正在刷新…",
            "computing",
        )
        self.refresh()

    def _candidate_by_expression(self, expression: str) -> CandidateView | None:
        for candidate in self.candidates:
            if candidate.expression == expression:
                return candidate
        return None

    def _selected_candidate(self) -> CandidateView | None:
        selection = self.tree.selection()
        if selection:
            values = self.tree.item(selection[0], "values")
            if len(values) >= 2:
                candidate = self._candidate_by_expression(str(values[1]))
                if candidate is not None:
                    return candidate
        return self.candidates[0] if self.candidates else None

    # --------------------------------------------------------------- actions
    def _begin(self) -> bool:
        with self.lock:
            if self.busy:
                return False
            self.busy = True
            return True

    def _end(self) -> None:
        with self.lock:
            self.busy = False

    def refresh(self) -> None:
        self._settings_changed()
        snapshot = self._snapshot()
        if snapshot is None:
            return
        if not self._begin():
            self._set_status("正在计算，请稍等…", "computing")
            return
        self._set_status("正在读取画面并求解…", "computing")
        threading.Thread(
            target=self._manual_worker, args=(snapshot,), daemon=True
        ).start()

    def _manual_worker(
        self,
        snapshot: tuple[
            str, set[int], int, int, bool, bool, int, bool, bool, bool, int,
            str, bool, bool
        ],
    ) -> None:
        (
            window,
            team,
            budget,
            top_k,
            solo,
            auto_sides,
            seed,
            deep,
            allow_side_hits,
            tag_grouping,
            facing_override,
            model_mode,
            mlp_ga_fallback,
            ripple_boost,
        ) = snapshot
        try:
            result = analyse_live(
                window,
                team,
                budget,
                top_k,
                solo=solo,
                auto_sides=auto_sides,
                seed=seed,
                deep=deep,
                allow_side_hits=allow_side_hits,
                tag_grouping=tag_grouping,
                facing_override=facing_override,
                model_mode=model_mode,
                mlp_params=self.mlp_params,
                mlp_config=self.mlp_config,
                mlp_ga_fallback=mlp_ga_fallback,
                ripple_boost=ripple_boost,
                pure_model=self.pure_model_on,
            )
        except Exception as exc:  # noqa: BLE001 - surface to the panel
            self._post("error", str(exc))
        else:
            self.last_key = result.turn_key
            self._post("result", result)
        finally:
            self._end()

    def copy_first(self) -> None:
        if not self.candidates:
            self._set_status("还没有候选可复制", "error")
            return
        self._copy(self.candidates[0])

    def copy_selected(self) -> None:
        candidate = self._selected_candidate()
        if candidate is None:
            self._set_status("还没有候选可复制", "error")
            return
        self._copy(candidate)

    def _copy(self, candidate: CandidateView) -> None:
        if not self._result_is_current():
            self._set_status(
                "射手/回合已变化，结果已过期；请先点“立即刷新”再复制",
                "error",
            )
            return
        if not candidate.hits:
            self._set_status(
                "这条候选预测命中 0 个敌人，已阻止复制；"
                "请开“MLP失败兜底GA”或提高预算后重试",
                "error",
            )
            return
        if candidate.side_friendly and not self.allow_side_hits:
            badges = ",".join(str(i) for i in candidate.side_friendly)
            messagebox.showwarning(
                "同侧友伤",
                f"第 {candidate.rank} 名会命中同侧士兵 {badges}，已阻止复制。\n"
                "请修正分队，或勾选“忽略同侧警告（危险）”。",
            )
            self._set_status(
                f"第 {candidate.rank} 名命中同侧士兵，已阻止复制", "error"
            )
            return
        expression = candidate.expression
        self.root.clipboard_clear()
        self.root.clipboard_append(expression)
        self.root.update()
        append_log(
            {
                "event": "copy",
                "rank": candidate.rank,
                "expression": expression,
                "shooter": (
                    self.last_result.shooter_index
                    if self.last_result is not None
                    else None
                ),
                "turn_key": (
                    list(self.last_result.turn_key)
                    if self.last_result is not None
                    else None
                ),
                "side_friendly": list(candidate.side_friendly),
            }
        )
        self._set_status(f"已复制第 {candidate.rank} 名：{expression}", "ok")

    def _live_shooter(self):
        """Return ``(index, ring_x, ring_y)`` for the active ring, or None."""
        state, frame = perception.capture_state(self.window)
        soldiers = reindex_left_to_right(list(state.soldiers))
        if not soldiers:
            return None
        ring = detect_active_ring(frame, state.plot_rect, soldiers)
        if ring is None:
            return None
        index, distance = _nearest_soldier(soldiers, ring)
        if distance > 15.0:
            return None
        return index, float(ring[0]), float(ring[1])

    def _current_turn_key(self):
        live_shooter = self._live_shooter()
        if live_shooter is None:
            return None
        index, rx, ry = live_shooter
        return (
            index,
            int(round(rx / 6.0)),
            int(round(ry / 6.0)),
        )

    def _result_is_current(self) -> bool:
        """A result is usable only while the same shooter and ring persist."""
        if self.last_result is None:
            return False
        try:
            live_shooter = self._live_shooter()
        except Exception:  # noqa: BLE001 - live UI must stay usable
            return False
        if live_shooter is None:
            return False
        index, rx, ry = live_shooter
        if index != self.last_result.shooter_index:
            return False
        dx = rx - self.last_result.ring_px[0]
        dy = ry - self.last_result.ring_px[1]
        return dx * dx + dy * dy <= 12.0 * 12.0

    def paste_first(self) -> None:
        candidate = self._selected_candidate()
        if candidate is None or self.last_result is None:
            self._set_status("还没有候选可粘贴", "error")
            return
        if not self._result_is_current():
            self._set_status(
                "射手/回合已变化，这条结果已过期；请先点“立即刷新”",
                "error",
            )
            return
        if self.last_result.team_uncertain and not self.allow_side_hits:
            self._set_status(
                "分队不确定：半场只检测到射手；若实际有队友，可能漏检。"
                "请核对士兵列表，或勾选“忽略同侧警告”",
                "error",
            )
            return
        if not candidate.hits:
            self._set_status(
                "这条候选预测命中 0 个敌人，已拒绝粘贴；"
                "请开“MLP失败兜底GA”或提高预算后重试",
                "error",
            )
            return
        if candidate.side_friendly and not self.allow_side_hits:
            badges = ",".join(str(i) for i in candidate.side_friendly)
            self._set_status(
                f"第 {candidate.rank} 名会命中同侧士兵 {badges}，已拒绝粘贴；"
                "请修正分队，或勾选“忽略同侧警告”",
                "error",
            )
            return
        expression = candidate.expression
        try:
            import game_window as gw

            hwnd = gw.find_game_window()
            gw.focus(hwnd)
            clicker = getattr(gw, "click_capture", gw.click)
            fx, fy = formula_click_point(
                self.last_result.plot_rect if self.last_result else None
            )
            clicker(hwnd, fx, fy)
            time.sleep(0.15)
            gw.paste_text(hwnd, expression)
        except (Exception, SystemExit) as exc:  # noqa: BLE001
            self._set_status(f"粘贴失败：{exc}", "error")
            return
        append_log(
            {
                "event": "paste",
                "rank": candidate.rank,
                "expression": expression,
                "shooter": self.last_result.shooter_index,
                "turn_key": list(self.last_result.turn_key),
                "side_friendly": list(candidate.side_friendly),
            }
        )
        self._set_status(
            f"已粘贴第 {candidate.rank} 名，请检查后自己按 Fire：{expression}",
            "ok",
        )

    def paste_terrain(self) -> None:
        if self.terrain is None or self.last_result is None:
            self._set_status("没有地形候选可粘贴", "error")
            return
        if not self._result_is_current():
            self._set_status(
                "射手/回合已变化，地形结果已过期；请先点“立即刷新”",
                "error",
            )
            return
        expression = self.terrain.expression
        try:
            import game_window as gw

            hwnd = gw.find_game_window()
            gw.focus(hwnd)
            clicker = getattr(gw, "click_capture", gw.click)
            fx, fy = formula_click_point(
                self.last_result.plot_rect if self.last_result else None
            )
            clicker(hwnd, fx, fy)
            time.sleep(0.15)
            gw.paste_text(hwnd, expression)
        except (Exception, SystemExit) as exc:  # noqa: BLE001
            self._set_status(f"粘贴地形失败：{exc}", "error")
            return
        append_log(
            {
                "event": "paste_terrain",
                "expression": expression,
                "shooter": self.last_result.shooter_index,
                "turn_key": list(self.last_result.turn_key),
                "value": self.terrain.value,
                "opened": self.terrain.opened,
            }
        )
        self._set_status(
            f"已粘贴地形候选（破地形，不保证击杀）：{expression}", "ok"
        )

    def open_overlay(self) -> None:
        if self.last_result is None or self.last_result.overlay is None:
            self._set_status("还没有叠加图", "error")
            return
        path = self.last_result.overlay
        if not path.exists():
            self._set_status(f"叠加图不存在：{path}", "error")
            return
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
        except OSError as exc:
            self._set_status(f"打开叠加图失败：{exc}", "error")

    def show_soldiers(self) -> None:
        text = ""
        try:
            state, frame = perception.capture_state(self.window)
            soldiers = reindex_left_to_right(list(state.soldiers))
            ring = detect_active_ring(frame, state.plot_rect, soldiers)
            active = None
            if ring is not None:
                active, _distance = _nearest_soldier(soldiers, ring)
            tag_colors = associate_tags(
                soldiers,
                detect_name_tags(frame, state.plot_rect),
            )
            text = side_table(soldiers, active, tag_colors)
            try:
                image_path = (
                    ROOT / "debug" / "recommend" / "soldiers_ui.png"
                )
                live.draw_overlay(
                    frame,
                    soldiers,
                    active if active is not None else -1,
                    set(),
                    ring,
                    [],
                    image_path,
                )
                text += f"\n标注图：{image_path}"
            except Exception:  # noqa: BLE001 - text table is enough
                pass
        except Exception as exc:  # noqa: BLE001
            if self.last_result is not None:
                text = self.last_result.soldier_table
            else:
                self._set_status(f"读取士兵失败：{exc}", "error")
                return
        window = tk.Toplevel(self.root)
        window.title("士兵列表")
        window.configure(bg=BG)
        window.attributes("-topmost", True)
        box = tk.Text(
            window,
            width=58,
            height=16,
            bg=PANEL,
            fg=FG,
            insertbackground=FG,
            relief="flat",
            font=("Consolas", 9),
        )
        box.pack(fill="both", expand=True, padx=8, pady=8)
        box.insert("1.0", text)
        box.configure(state="disabled")

    # ------------------------------------------------------------ auto loop
    def _auto_loop(self) -> None:
        absent_since: float | None = None
        while not self.stop:
            time.sleep(POLL_MS / 1000.0)
            if self.stop or not self.auto_on:
                continue
            snapshot = self._snapshot()
            if snapshot is None:
                self._post(
                    "status", ("设置错误：自动刷新已暂停", "error")
                )
                continue
            (
                window,
                team,
                budget,
                top_k,
                solo,
                auto_sides,
                seed,
                deep,
                allow_side_hits,
                tag_grouping,
                facing_override,
                model_mode,
                mlp_ga_fallback,
                ripple_boost,
            ) = snapshot
            try:
                state, frame = perception.capture_state(window)
            except Exception as exc:  # noqa: BLE001 - lobby/menu is normal
                self._post("status", (waiting_message(exc), "waiting"))
                absent_since = None
                continue
            if not self._placed_on_game:
                self._placed_on_game = True
                self._post("place", None)
            soldiers = reindex_left_to_right(list(state.soldiers))
            if not soldiers:
                continue
            ring = detect_active_ring(frame, state.plot_rect, soldiers)
            if ring is None:
                if absent_since is None:
                    absent_since = time.time()
                elif time.time() - absent_since > TURN_ABSENT_RESET_S:
                    self.last_key = None
                self._post("status", ("等待你的回合（未检测到红圈）", "waiting"))
                continue
            absent_since = None
            with self.settings_lock:
                only_my_turn = self.only_my_turn_on
                pure_model = self.pure_model_on
            if only_my_turn and not fire_ready(frame, state.plot_rect):
                self._post(
                    "status",
                    ("检测到回合，但公式框/Fire 不可用（不是你的回合？）", "waiting"),
                )
                continue
            shooter_index, distance = _nearest_soldier(soldiers, ring)
            if distance > 15.0:
                continue
            key = (
                shooter_index,
                int(round(ring[0] / 6.0)),
                int(round(ring[1] / 6.0)),
            )
            if key == self.last_key:
                continue
            if not self._begin():
                continue
            self.last_key = key
            self._post(
                "status", (f"你的回合：正在为射手 {shooter_index} 计算…", "computing")
            )
            try:
                result = analyse_capture(
                    state,
                    frame,
                    team,
                    budget,
                    top_k,
                    solo=solo,
                    auto_sides=auto_sides,
                    seed=seed,
                    deep=deep,
                    allow_side_hits=allow_side_hits,
                    tag_grouping=tag_grouping,
                    facing_override=facing_override,
                    model_mode=model_mode,
                    mlp_params=self.mlp_params,
                    mlp_config=self.mlp_config,
                    mlp_ga_fallback=mlp_ga_fallback,
                    ripple_boost=ripple_boost,
                    pure_model=pure_model,
                )
            except Exception as exc:  # noqa: BLE001 - keep polling
                self._post("error", str(exc))
            else:
                self._post("result", result)
            finally:
                self._end()

    # --------------------------------------------------------------- close
    def _on_close(self) -> None:
        self.stop = True
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--window", default="Graphwar", help="window title substring")
    parser.add_argument(
        "--team",
        default="",
        help="your soldier indices including the shooter, e.g. 1,2,3,4,6,7",
    )
    parser.add_argument("--budget-ms", type=int, default=1500)
    parser.add_argument("--top", type=int, default=5)
    parser.add_argument("--no-auto", action="store_true", help="start with auto mode off")
    parser.add_argument(
        "--solo",
        action="store_true",
        help="declare that you have no teammates (required when --team is empty in a multi-soldier frame)",
    )
    parser.add_argument(
        "--auto-sides",
        action="store_true",
        help=(
            "opt in to left/right team inference; off by default because "
            "spawn positions are not a reliable team indicator"
        ),
    )
    parser.add_argument(
        "--no-auto-sides",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument("--seed", type=int, default=0, help="GA seed")
    parser.add_argument(
        "--facing",
        choices=("auto", "left", "right"),
        default="auto",
        help="your team's firing direction; left=-1, right=+1",
    )
    parser.add_argument(
        "--model-mode",
        choices=("ga", "mlp"),
        default="ga",
        help="candidate generator: GA or the MLP + coordinate refinement",
    )
    parser.add_argument(
        "--no-mlp-ga-fallback",
        action="store_true",
        help="in MLP mode, do not call GA when every MLP proposal misses",
    )
    args = parser.parse_args(argv)
    try:
        parse_team(args.team)
    except ValueError as exc:
        print(f"error: {exc}")
        return 2
    app = OverlayApp(
        window=args.window,
        team_text=args.team,
        budget_ms=args.budget_ms,
        top_k=args.top,
        auto=not args.no_auto,
        solo=args.solo,
        auto_sides=bool(args.auto_sides and not args.no_auto_sides),
        seed=args.seed,
        facing={"auto": 0, "left": -1, "right": 1}[args.facing],
        model_mode=args.model_mode,
        mlp_ga_fallback=not args.no_mlp_ga_fallback,
    )
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
