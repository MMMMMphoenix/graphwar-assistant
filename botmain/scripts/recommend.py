"""Read the game screen, run the GA, and print the best function to type.

This is the first end-to-end in-game path: perception -> ShotContext ->
``GameEvaluator`` -> GA -> expression text.  It only *recommends*; it never
fires.  The human still decides whether to paste and click Fire, which keeps
the default "human confirms" rule.

The active soldier is found from the light-red ring the client draws around
the current player's soldier.  That ring is a symmetric 20x20 px overlay, so
its bounding-box centre is also the true soldier centre; the detector's
contour centroid is biased downwards by the saturated yellow lower body.  The
ring-to-detection offset is applied to every soldier of that frame before the
simulation, which removes the measured +4.3 px y bias.

Team labels are still manual by design.  Every other soldier is treated as an
enemy unless listed in ``--allies``; if you have teammates, pass their indices
from the printed table (also drawn on ``debug/recommend/latest.png``).  In a
one-soldier-per-side game pass ``--solo``.

Kill candidates and terrain-remodelling candidates (plan 5.7) are always
reported in separate sections.  A terrain candidate does not hit a soldier: it
places a crater on the shooter-facing side of a terrain disc to clear a lane,
and its ``value`` is a lane proxy (our lanes opened minus enemy lanes exposed,
with partial digging discounted), not a kill score.  ``--no-terrain`` skips
that pass.

Usage (run from the botmain directory):

    py -3 scripts/recommend.py --solo
    py -3 scripts/recommend.py --allies 1,4 --budget-ms 3000 --top 5
    py -3 scripts/recommend.py --image debug/debug/seq1-field-test.png \
        --shooter-index 5 --allies 1
    py -3 scripts/recommend.py --solo --paste    # paste rank 1 into the
                                                 # already-focused formula box

``--paste`` writes the expression into the formula field but does not press
Fire.  Click the formula box first, then run with ``--paste``.  Run the tool
only on your own turn: the ring marks the current player, but this first
version does not read the turn timer or the field's enabled state.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from gwbot.perception import state as perception  # noqa: E402
from gwbot.perception.state import Team  # noqa: E402
from gwbot.perception.vendor.graphwar_aim import geometry  # noqa: E402
from gwbot.sim import (  # noqa: E402
    ShotContext,
    ShotObstacle,
    ShotTarget,
    plane_to_capture,
)
from gwbot.solver import (  # noqa: E402
    SolveConfig,
    TerrainConfig,
    solve_shots,
    solve_terrain_shots,
)

ORIGIN = (400.0, 240.0)
SOLDIER_RADIUS_PX = 7.0


def find_active_ring(frame: np.ndarray, plot_rect: tuple[int, int, int, int]):
    """Return the centre of the light-red current-player ring, or ``None``.

    The client draws a 20x20 px hollow ring in RGB (255,106,106).  Shape and
    colour filters keep out red player colours (which are much darker in
    green/blue) and red text.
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

    count, labels, stats, _ = cv2.connectedComponentsWithStats(
        red.astype(np.uint8), connectivity=8
    )
    best = None
    for i in range(1, count):
        x, y, w, h, area = stats[i]
        if not (18 <= w <= 24 and 18 <= h <= 24):
            continue
        if not (40 <= area <= 200):
            continue
        cx = x + w / 2.0 - 0.5
        cy = y + h / 2.0 - 0.5
        # A filled red ball has the centre filled; the ring does not.
        if red[int(round(cy)), int(round(cx))]:
            continue
        best = (float(cx), float(cy), int(area))
    return best


def soldier_table(soldiers) -> str:
    lines = ["index  px (left to right)  world (fixed cross)   team"]
    for s in soldiers:
        wx = (s.px - ORIGIN[0]) / 15.4
        wy = (ORIGIN[1] - s.py) / 15.4
        lines.append(
            f"{s.index:>5}  ({s.px:6.1f},{s.py:6.1f})  "
            f"({wx:7.2f},{wy:6.2f})  {s.team.value}"
        )
    return "\n".join(lines)


def build_context(
    soldiers,
    obstacles,
    shooter_index: int,
    allies: set[int],
    facing: int,
    plot_rect: tuple[int, int, int, int],
    *,
    terrain_mask: np.ndarray | None = None,
) -> ShotContext:
    """Perceived state -> simulator inputs, all in capture pixels."""
    shooter = soldiers[shooter_index]
    targets = tuple(
        ShotTarget(
            x=s.px,
            y=s.py,
            radius_px=SOLDIER_RADIUS_PX,
            friendly=s.index in allies,
        )
        for s in soldiers
        if s.index != shooter_index
    )
    rect = geometry.PlotRect(*plot_rect)
    sx, sy = geometry.world_scale_per_pixel(rect)
    units_per_px = (sx + sy) / 2.0
    obstacles_px = tuple(
        ShotObstacle(
            x=geometry.world_to_pixel(o.x, o.y, rect)[0],
            y=geometry.world_to_pixel(o.x, o.y, rect)[1],
            r=o.r / units_per_px,
        )
        for o in obstacles
    )
    return ShotContext(
        shooter_px=(shooter.px, shooter.py),
        origin_px=ORIGIN,
        facing=facing,
        targets=targets,
        obstacles=obstacles_px,
        terrain_mask=terrain_mask,
    )


def draw_overlay(
    frame: np.ndarray,
    soldiers,
    shooter_index: int,
    allies: set[int],
    ring,
    paths,
    path,
    terrain_paths=(),
    terrain_targets=(),
    plane_offset: tuple[float, float] = (0.0, 0.0),
) -> None:
    img = frame.copy()
    for s in soldiers:
        if s.index == shooter_index:
            color = (0, 0, 255)
        elif s.index in allies:
            color = (0, 160, 0)
        else:
            color = (255, 0, 0)
        centre = (int(round(s.px)), int(round(s.py)))
        cv2.circle(img, centre, 10, color, 1, cv2.LINE_AA)
        cv2.putText(
            img,
            str(s.index),
            (centre[0] + 11, centre[1] - 7),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            color,
            1,
            cv2.LINE_AA,
        )
    if ring is not None:
        cv2.drawMarker(
            img,
            (int(round(ring[0])), int(round(ring[1]))),
            (0, 0, 255),
            cv2.MARKER_CROSS,
            10,
            1,
        )
    palette = [(0, 0, 255), (0, 140, 255), (255, 0, 255)]
    for index, trajectory in enumerate(paths):
        pts = np.round(trajectory.points).astype(int)
        cv2.polylines(
            img, [pts], False, palette[index % len(palette)], 1, cv2.LINE_AA
        )
    # Terrain candidates use a cool palette so they never read as kill shots.
    terrain_palette = [(255, 255, 0), (255, 170, 0), (200, 255, 0)]
    plane_left, plane_top = plane_offset
    for index, trajectory in enumerate(terrain_paths):
        colour = terrain_palette[index % len(terrain_palette)]
        pts = np.round(trajectory.points).astype(int)
        cv2.polylines(img, [pts], False, colour, 1, cv2.LINE_AA)
        if trajectory.crater_px is not None:
            crater = (
                int(round(trajectory.crater_px[0] + plane_left)),
                int(round(trajectory.crater_px[1] + plane_top)),
            )
            cv2.circle(img, crater, 12, colour, 1, cv2.LINE_AA)
    for point in terrain_targets:
        cv2.drawMarker(
            img,
            (int(round(point[0])), int(round(point[1]))),
            (255, 255, 0),
            cv2.MARKER_TILTED_CROSS,
            9,
            1,
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), img)


def paste_expression(expression: str) -> None:
    sys.path.insert(0, str(ROOT / "tools"))
    import game_window as gw  # noqa: PLC0415 - optional live-only dependency

    hwnd = gw.find_game_window()
    gw.paste_text(hwnd, expression)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--image", help="analyze a saved screenshot instead of the live window")
    source.add_argument("--window", default="Graphwar", help="window title substring (default Graphwar)")
    parser.add_argument("--shooter-index", type=int, help="override the ring-derived shooter")
    parser.add_argument("--allies", help="comma-separated indices of your other soldiers")
    parser.add_argument("--solo", action="store_true", help="declare that you have no teammates")
    parser.add_argument("--facing", type=int, choices=(1, -1), help="override the firing direction")
    parser.add_argument("--budget-ms", type=int, default=2000)
    parser.add_argument("--generations", type=int, default=30)
    parser.add_argument("--population", type=int, default=60)
    parser.add_argument("--top", type=int, default=3)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--no-terrain",
        action="store_true",
        help="skip terrain-remodelling candidates (plan 5.7)",
    )
    parser.add_argument(
        "--terrain-budget-ms",
        type=int,
        default=1500,
        help="wall-clock budget for the terrain pass (default 1500)",
    )
    parser.add_argument("--terrain-top", type=int, default=3)
    parser.add_argument("--paste", action="store_true", help="paste the chosen expression into the focused formula box")
    parser.add_argument("--paste-rank", type=int, default=1)
    parser.add_argument("--out-dir", default=str(ROOT / "debug" / "recommend"))
    args = parser.parse_args(argv)

    if args.allies is None and not args.solo:
        print("error: pass --allies 1,4 for your teammates, or --solo if you have none.")
        return 2
    allies = set() if args.allies is None else {
        int(x) for x in args.allies.split(",") if x.strip()
    }
    if args.solo and allies:
        print("error: --solo and --allies are mutually exclusive.")
        return 2

    try:
        if args.image:
            state, frame = perception.analyze_image(
                args.image, shooter_index=args.shooter_index
            )
        else:
            state, frame = perception.capture_state(
                args.window, shooter_index=args.shooter_index
            )
    except ValueError as exc:
        print(f"perception failed: {exc}")
        print("The lobby/menu has no soldiers; run this during a battle.")
        return 2

    ring = find_active_ring(frame, state.plot_rect)
    soldiers = state.soldiers

    if args.shooter_index is None:
        if ring is None:
            print("No active-player ring found. Soldier table:")
            print(soldier_table(soldiers))
            print("Pass --shooter-index N after checking the screen.")
            return 2
        distances = [
            (s.px - ring[0]) ** 2 + (s.py - ring[1]) ** 2 for s in soldiers
        ]
        shooter_index = int(np.argmin(distances))
        if np.sqrt(min(distances)) > 15.0:
            print("Ring found but no soldier is near it; pass --shooter-index.")
            print(soldier_table(soldiers))
            return 2
    else:
        shooter_index = args.shooter_index
        if not 0 <= shooter_index < len(soldiers):
            print(f"error: shooter index {shooter_index} out of range")
            return 2
        if ring is not None:
            near = min(
                soldiers,
                key=lambda s: (s.px - ring[0]) ** 2 + (s.py - ring[1]) ** 2,
            )
            if near.index != shooter_index:
                print(
                    f"warning: ring is next to soldier {near.index}, not "
                    f"{shooter_index}; using your override and no ring calibration."
                )
                ring = None

    if ring is not None:
        soldier = soldiers[shooter_index]
        dx = ring[0] - soldier.px
        dy = ring[1] - soldier.py
        if abs(dx) <= 4.0 and abs(dy) <= 8.0:
            for s in soldiers:
                s.px += dx
                s.py += dy
                # Keep the world fields consistent for the printed table.
                s.x += dx / 15.4
                s.y -= dy / 15.4
            print(
                f"active ring at ({ring[0]:.1f},{ring[1]:.1f}); "
                f"centre correction applied to all soldiers: "
                f"dx={dx:+.1f}px dy={dy:+.1f}px"
            )
        else:
            print(
                f"warning: ring offset ({dx:+.1f},{dy:+.1f}) px is too large "
                "for sprite-bias calibration; using raw detections."
            )

    shooter = soldiers[shooter_index]
    facing = args.facing
    if facing is None:
        # Spawn positions are random in practice, so do not infer the firing
        # direction from x alone.  Point at the side with more non-allies.
        enemies = [
            soldier
            for soldier in soldiers
            if soldier.index != shooter_index
            and soldier.index not in allies
        ]
        if enemies:
            left = sum(1 for soldier in enemies if soldier.px < shooter.px)
            right = len(enemies) - left
            facing = 1 if right >= left else -1
        else:
            facing = 1 if shooter.px < 385.0 else -1

    for index in allies:
        if not 0 <= index < len(soldiers):
            print(f"error: ally index {index} out of range")
            return 2
        if index == shooter_index:
            print("error: the shooter cannot also be an ally")
            return 2

    # analyze_image labels the leftmost soldier as SELF when no shooter is
    # given; relabel from the ring-resolved shooter and the manual ally list.
    for s in soldiers:
        if s.index == shooter_index:
            s.team = Team.SELF
        elif s.index in allies:
            s.team = Team.ALLY
        else:
            s.team = Team.ENEMY

    context = build_context(
        soldiers,
        state.obstacles,
        shooter_index=shooter_index,
        allies=allies,
        facing=facing,
        plot_rect=state.plot_rect,
    )

    print(
        f"source={state.source} soldiers={len(soldiers)} "
        f"obstacles={len(context.obstacles)}"
    )
    print(soldier_table(soldiers))
    print(
        f"shooter=[{shooter_index}] px=({shooter.px:.1f},{shooter.py:.1f}) "
        f"world_x={context.shooter_facing_x:+.2f} facing={facing:+d}"
    )
    print(
        "allies="
        + (",".join(str(i) for i in sorted(allies)) if allies else "none")
        + "  (pass --allies / --solo to change)"
    )

    solution = solve_shots(
        context,
        SolveConfig(
            time_budget_s=max(args.budget_ms, 1) / 1000.0,
            population_size=args.population,
            generations=args.generations,
            top_k=max(args.top, 1),
            seed=args.seed,
        ),
    )
    kill_found = bool(solution.candidates)
    target_soldiers = [s.index for s in soldiers if s.index != shooter_index]
    if not kill_found:
        print(f"kill candidates: none (stop={solution.stop_reason})")
    else:
        print(
            f"kill GA: {solution.evaluations} evaluations, "
            f"{solution.generations} generations across "
            f"{len(solution.runs)} subsets, "
            f"{solution.elapsed_s * 1000:.0f} ms, "
            f"exact={solution.exact_checked}, stop={solution.stop_reason}"
        )
        print()
        for rank, candidate in enumerate(solution.candidates, start=1):
            evaluation = candidate.evaluation
            trajectory = candidate.trajectory
            hits = (
                ",".join(str(target_soldiers[i]) for i in evaluation.hit_set)
                or "-"
            )
            aim = (
                ",".join(str(target_soldiers[i]) for i in candidate.subset)
                if candidate.subset
                else "-"
            )
            print(
                f"[{rank}] score={evaluation.score:7.2f} "
                f"family={candidate.genome.family.value:<4} "
                f"hits={hits} friendly={evaluation.friendly_hits} aim={aim} "
                f"stop={trajectory.stop_reason} "
                f"angle={np.degrees(trajectory.start_angle):+.2f}deg"
            )
            print(f"    {candidate.expression}")

    terrain_solution = None
    if not args.no_terrain:
        terrain_solution = solve_terrain_shots(
            context,
            TerrainConfig(
                time_budget_s=max(args.terrain_budget_ms, 1) / 1000.0,
                population_size=args.population,
                generations=args.generations,
                top_k=max(args.terrain_top, 1),
                seed=args.seed,
            ),
        )
        print()
        if not terrain_solution.candidates:
            print(
                "terrain candidates: none "
                f"(stop={terrain_solution.stop_reason}, "
                f"targets={len(terrain_solution.targets)})"
            )
        else:
            print(
                f"terrain GA: {terrain_solution.evaluations} evaluations, "
                f"{terrain_solution.generations} generations across "
                f"{len(terrain_solution.runs)} obstacle targets, "
                f"{terrain_solution.elapsed_s * 1000:.0f} ms, "
                f"exact={terrain_solution.exact_checked}, "
                f"stop={terrain_solution.stop_reason}"
            )
            print(
                "terrain value = lane proxy (our minus exposure; partial "
                "digging is discounted), not a kill score"
            )
            for rank, candidate in enumerate(
                terrain_solution.candidates, start=1
            ):
                value = candidate.value
                target_px = plane_to_capture(
                    context, candidate.target.point_px
                )
                print(
                    f"[T{rank}] value={value.value:+.2f} "
                    f"our={value.our_effect:.2f} "
                    f"exposure={value.exposure_effect:.2f} "
                    f"opened={len(value.opened_our)} "
                    f"exposed={len(value.opened_exposure)} "
                    f"removed={value.removed_px}px "
                    f"obstacle={candidate.target.obstacle_index} "
                    f"target=({target_px[0]:.0f},{target_px[1]:.0f}) "
                    f"dist={candidate.target_distance_px:.1f}px "
                    f"family={candidate.genome.family.value:<4} "
                    f"stop={candidate.trajectory.stop_reason}"
                )
                print(f"    {candidate.expression}")

    terrain_candidates = (
        terrain_solution.candidates if terrain_solution is not None else []
    )
    out_dir = Path(args.out_dir)
    if not kill_found and not terrain_candidates:
        print()
        print("no candidates at all")
        out_dir.mkdir(parents=True, exist_ok=True)
        # Truncate previous results so a stale recommendation is never reused.
        (out_dir / "latest.txt").write_text("", encoding="utf-8")
        if terrain_solution is not None:
            (out_dir / "terrain.txt").write_text("", encoding="utf-8")
        return 1

    overlay = out_dir / "latest.png"
    draw_overlay(
        frame,
        soldiers,
        shooter_index,
        allies,
        ring,
        [candidate.trajectory for candidate in solution.candidates],
        overlay,
        terrain_paths=[
            candidate.trajectory for candidate in terrain_candidates
        ],
        terrain_targets=[
            plane_to_capture(context, candidate.target.point_px)
            for candidate in terrain_candidates
        ],
        plane_offset=(context.plane_left, context.plane_top),
    )
    text = out_dir / "latest.txt"
    text.parent.mkdir(parents=True, exist_ok=True)
    text.write_text(
        "\n".join(
            f"{candidate.expression}\t{candidate.evaluation.score:.3f}"
            for candidate in solution.candidates
        )
        + ("\n" if solution.candidates else ""),
        encoding="utf-8",
    )
    terrain_text = out_dir / "terrain.txt"
    if terrain_solution is not None:
        terrain_text.write_text(
            "\n".join(
                f"{candidate.expression}\t{candidate.value.value:.3f}\t"
                f"{candidate.value.our_effect:.3f}\t"
                f"{candidate.value.exposure_effect:.3f}\t"
                f"{len(candidate.value.opened_our)}\t"
                f"{candidate.value.removed_px}"
                for candidate in terrain_candidates
            )
            + ("\n" if terrain_candidates else ""),
            encoding="utf-8",
        )
    print()
    print(f"overlay: {overlay}")
    print(f"expressions: {text}")
    if terrain_solution is not None:
        print(f"terrain expressions: {terrain_text}")
    print("Recommendation only. Check the overlay, then paste and fire yourself.")

    if args.paste:
        if not solution.candidates:
            print("nothing to paste: there are no kill candidates")
        else:
            rank = max(1, min(args.paste_rank, len(solution.candidates))) - 1
            expression = solution.candidates[rank].expression
            paste_expression(expression)
            print(f"pasted rank {rank + 1}: {expression}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
