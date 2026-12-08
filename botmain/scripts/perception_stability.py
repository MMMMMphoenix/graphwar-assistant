"""Measure real-frame perception stability and shooter-centre bias.

The vendored detector is known to put the soldier centre a few pixels off
(the calibration shot showed +4.3 px in y).  The red turn ring is a stronger
local reference: the game draws it around the active soldier, so
``ring_centre - detected_centre`` is a direct bias sample without human
labelling.  This script runs that check on saved frames or a live window and
also reports soldier/obstacle count and plot-rect variability.

Usage (from botmain):

    py -3 scripts/perception_stability.py --frames debug/debug/live_check2.png,...
    py -3 scripts/perception_stability.py --window Graphwar --captures 20
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT / "src", ROOT / "scripts"):
    sys.path.insert(0, str(_path))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import recommend as live  # noqa: E402
from gwbot.perception import state as perception  # noqa: E402


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))
    return ordered[index]


def _sample(state, frame, source: str) -> dict | None:
    ring = live.find_active_ring(frame, state.plot_rect)
    if ring is None:
        return None
    soldiers = state.soldiers
    if not soldiers:
        return None
    distances = [
        (soldier.px - ring[0]) ** 2 + (soldier.py - ring[1]) ** 2
        for soldier in soldiers
    ]
    index = int(np.argmin(distances))
    if float(np.sqrt(min(distances))) > 15.0:
        return None
    soldier = soldiers[index]
    return {
        "source": source,
        "shooter": index,
        "ring_px": [round(float(ring[0]), 2), round(float(ring[1]), 2)],
        "detected_px": [round(float(soldier.px), 2), round(float(soldier.py), 2)],
        "bias_dx": round(float(ring[0] - soldier.px), 3),
        "bias_dy": round(float(ring[1] - soldier.py), 3),
        "bias_px": round(
            float(np.hypot(ring[0] - soldier.px, ring[1] - soldier.py)), 3
        ),
        "soldiers": len(soldiers),
        "obstacles": len(state.obstacles),
        "plot_rect": list(state.plot_rect),
    }


def _summarize(rows: list[dict]) -> dict:
    if not rows:
        return {"samples": 0}
    dx = [row["bias_dx"] for row in rows]
    dy = [row["bias_dy"] for row in rows]
    magnitude = [row["bias_px"] for row in rows]
    counts = [row["soldiers"] for row in rows]
    obstacles = [row["obstacles"] for row in rows]
    rects = [tuple(row["plot_rect"]) for row in rows]
    return {
        "samples": len(rows),
        "bias_dx_mean": round(statistics.fmean(dx), 3),
        "bias_dy_mean": round(statistics.fmean(dy), 3),
        "bias_dx_std": round(statistics.pstdev(dx), 3) if len(dx) > 1 else 0.0,
        "bias_dy_std": round(statistics.pstdev(dy), 3) if len(dy) > 1 else 0.0,
        "bias_abs_median": round(statistics.median(magnitude), 3),
        "bias_abs_p95": round(_percentile(magnitude, 0.95), 3),
        "soldiers_min": min(counts),
        "soldiers_max": max(counts),
        "obstacles_min": min(obstacles),
        "obstacles_max": max(obstacles),
        "plot_rect_unique": len(set(rects)),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--frames", default="", help="comma-separated PNG paths")
    source.add_argument("--window", default="", help="live window title substring")
    parser.add_argument("--captures", type=int, default=20, help="live frames")
    parser.add_argument("--interval", type=float, default=0.6, help="seconds")
    parser.add_argument(
        "--save-frames",
        type=Path,
        default=None,
        help="optional directory for the captured live frames",
    )
    parser.add_argument(
        "--out", type=Path, default=ROOT / "debug" / "perception_stability"
    )
    args = parser.parse_args(argv)
    if args.captures < 1 or args.interval < 0:
        print("--captures must be >= 1 and --interval >= 0", file=sys.stderr)
        return 2

    rows: list[dict] = []
    skipped: list[str] = []
    if args.frames:
        paths = [Path(item.strip()) for item in args.frames.split(",") if item.strip()]
        for path in paths:
            try:
                state, frame = perception.analyze_image(str(path))
            except Exception as exc:  # noqa: BLE001 - benchmark scan
                skipped.append(f"{path}: {exc}")
                continue
            row = _sample(state, frame, path.name)
            if row is None:
                skipped.append(f"{path}: no ring / shooter")
                continue
            rows.append(row)
    else:
        if args.save_frames is not None:
            args.save_frames.mkdir(parents=True, exist_ok=True)
        for index in range(args.captures):
            try:
                state, frame = perception.capture_state(args.window)
            except Exception as exc:  # noqa: BLE001 - lobby/menu is normal
                skipped.append(f"capture {index}: {exc}")
                time.sleep(args.interval)
                continue
            row = _sample(state, frame, f"live:{index}")
            if row is None:
                skipped.append(f"capture {index}: no ring / shooter")
            else:
                rows.append(row)
            if args.save_frames is not None:
                cv2.imwrite(str(args.save_frames / f"frame_{index:03d}.png"), frame)
            time.sleep(args.interval)

    summary = _summarize(rows)
    summary["skipped"] = skipped
    args.out.mkdir(parents=True, exist_ok=True)
    jsonl_path = args.out / "samples.jsonl"
    with jsonl_path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    summary_path = args.out / "summary.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    if rows:
        print(
            f"samples={summary['samples']} "
            f"bias_dx={summary['bias_dx_mean']:+.2f} "
            f"bias_dy={summary['bias_dy_mean']:+.2f} "
            f"|bias| median={summary['bias_abs_median']:.2f} "
            f"p95={summary['bias_abs_p95']:.2f} px "
            f"soldiers={summary['soldiers_min']}-{summary['soldiers_max']} "
            f"obstacles={summary['obstacles_min']}-{summary['obstacles_max']}"
        )
    for note in skipped:
        print(f"skip: {note}")
    print(f"samples: {jsonl_path}")
    print(f"summary: {summary_path}")
    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(main())
