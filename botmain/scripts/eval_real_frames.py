"""Compare GA / MLP generators on saved real screen frames.

Synthetic states guarantee a clear corridor and exact coordinates; this script
uses the actual capture path instead: PrintWindow frame -> perception ->
red-ring shooter -> centre correction -> ShotContext.  It is the closest
offline proxy for the live overlay, and it is where the MLP's synthetic 100%
must be checked.

By default every other soldier is treated as an enemy (``--solo``).  Pass
``--allies 1,2`` when the frames have known teammates.  Frames without a
detected red ring are skipped.

Usage (from botmain):

    py -3 scripts/eval_real_frames.py \
        --frames debug/debug/live_check2.png,debug/debug/test2_battle1.png \
        --budget-ms 1000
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
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import numpy as np  # noqa: E402

import recommend as live  # noqa: E402
from gwbot.learning.infer import infer_context  # noqa: E402
from gwbot.learning.mlp import load_model  # noqa: E402
from gwbot.perception import state as perception  # noqa: E402
from gwbot.solver import SolveConfig, solve_shots  # noqa: E402


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))
    return ordered[index]


def _parse_indices(text: str) -> set[int]:
    values: set[int] = set()
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if part:
            values.add(int(part))
    return values


def _context_for_frame(path: Path, allies: set[int]):
    state, frame = perception.analyze_image(str(path))
    soldiers = state.soldiers
    ring = live.find_active_ring(frame, state.plot_rect)
    if ring is None:
        return None
    distances = [
        (soldier.px - ring[0]) ** 2 + (soldier.py - ring[1]) ** 2
        for soldier in soldiers
    ]
    shooter_index = int(np.argmin(distances))
    if float(np.sqrt(min(distances))) > 15.0:
        return None
    shooter = soldiers[shooter_index]
    dx = ring[0] - shooter.px
    dy = ring[1] - shooter.py
    if abs(dx) <= 4.0 and abs(dy) <= 8.0:
        for soldier in soldiers:
            soldier.px += dx
            soldier.py += dy
            soldier.x += dx / 15.4
            soldier.y -= dy / 15.4
    enemies = [
        soldier
        for soldier in soldiers
        if soldier.index != shooter_index and soldier.index not in allies
    ]
    left = sum(1 for soldier in enemies if soldier.px < shooter.px)
    right = len(enemies) - left
    facing = 1 if right >= left else -1
    context = live.build_context(
        soldiers,
        state.obstacles,
        shooter_index=shooter_index,
        allies=allies,
        facing=facing,
        plot_rect=state.plot_rect,
    )
    return context, shooter_index, facing, len(soldiers)


def _ga_row(context, budget_ms: int, use_path: bool, seed: int) -> dict:
    started = time.perf_counter()
    solution = solve_shots(
        context,
        SolveConfig(
            time_budget_s=budget_ms / 1000.0,
            top_k=5,
            seed=seed,
            use_path=use_path,
        ),
    )
    elapsed = (time.perf_counter() - started) * 1000.0
    best = solution.candidates[0] if solution.candidates else None
    hits = tuple(best.evaluation.hit_set) if best else ()
    return {
        "hit": bool(hits),
        "top1_hit": bool(hits),
        "best_kills": len(hits),
        "friendly": bool(best and best.evaluation.friendly_hits),
        "family": best.genome.family.value if best else "",
        "elapsed_ms": elapsed,
    }


def _mlp_row(context, params, config, budget_ms: int, fallback: bool) -> dict:
    started = time.perf_counter()
    rows = infer_context(
        context,
        params,
        config,
        top_k=5,
        refine=True,
        ga_fallback=fallback,
        ga_budget_s=budget_ms / 1000.0,
        time_budget_s=budget_ms / 1000.0,
    )
    elapsed = (time.perf_counter() - started) * 1000.0
    first = rows[0] if rows else None
    return {
        "hit": any(row.kills > 0 for row in rows),
        "top1_hit": bool(first and first.kills > 0),
        "best_kills": max((row.kills for row in rows), default=0),
        "friendly": any(row.friendly > 0 for row in rows),
        "family": first.family if first else "",
        "elapsed_ms": elapsed,
    }


def _summarize(rows: list[dict]) -> dict:
    if not rows:
        return {}
    latencies = [row["elapsed_ms"] for row in rows]
    return {
        "frames": len(rows),
        "hit_rate": sum(row["hit"] for row in rows) / len(rows),
        "top1_hit_rate": sum(row["top1_hit"] for row in rows) / len(rows),
        "mean_best_kills": sum(row["best_kills"] for row in rows) / len(rows),
        "friendly_rate": sum(row["friendly"] for row in rows) / len(rows),
        "p50_ms": round(statistics.median(latencies), 1),
        "p95_ms": round(_percentile(latencies, 0.95), 1),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--frames", required=True, help="comma-separated saved PNG paths"
    )
    parser.add_argument("--allies", default="", help="known teammate indices")
    parser.add_argument("--budget-ms", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--model", type=Path, default=ROOT / "models" / "mlp_v1.npz"
    )
    parser.add_argument(
        "--out-dir", type=Path, default=ROOT / "debug" / "eval_real"
    )
    args = parser.parse_args(argv)
    if args.budget_ms < 50:
        print("--budget-ms must be >= 50", file=sys.stderr)
        return 2

    paths = [Path(item.strip()) for item in args.frames.split(",") if item.strip()]
    allies = _parse_indices(args.allies)
    params, card = load_model(args.model)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    generated: list[dict] = []
    summary: dict[str, dict] = {}
    methods = ("ga", "ga_path", "mlp", "mlp_ga")
    rows_by_method: dict[str, list[dict]] = {method: [] for method in methods}
    skipped: list[str] = []

    for path in paths:
        try:
            built = _context_for_frame(path, allies)
        except Exception as exc:  # noqa: BLE001 - saved-frame scan
            skipped.append(f"{path}: {exc}")
            continue
        if built is None:
            skipped.append(f"{path}: no active ring / shooter")
            continue
        context, shooter, facing, soldier_count = built
        per_frame = {
            "ga": _ga_row(context, args.budget_ms, False, args.seed),
            "ga_path": _ga_row(context, args.budget_ms, True, args.seed),
            "mlp": _mlp_row(context, params, card.config, args.budget_ms, False),
            "mlp_ga": _mlp_row(context, params, card.config, args.budget_ms, True),
        }
        for method, row in per_frame.items():
            row.update(
                {
                    "frame": path.name,
                    "shooter": shooter,
                    "facing": facing,
                    "soldiers": soldier_count,
                }
            )
            rows_by_method[method].append(row)
            generated.append({"method": method, **row})

    for method in methods:
        summary[method] = _summarize(rows_by_method[method])
        item = summary[method]
        if not item:
            continue
        print(
            f"{method:8s} frames={item['frames']} "
            f"hit={item['hit_rate']:.3f} top1={item['top1_hit_rate']:.3f} "
            f"kills={item['mean_best_kills']:.2f} "
            f"friendly={item['friendly_rate']:.3f} "
            f"p50={item['p50_ms']:.0f}ms p95={item['p95_ms']:.0f}ms"
        )
    for note in skipped:
        print(f"skip: {note}")

    jsonl_path = args.out_dir / "real_frames.jsonl"
    with jsonl_path.open("w", encoding="utf-8") as handle:
        for row in generated:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    summary_path = args.out_dir / "real_frames_summary.json"
    summary_path.write_text(
        json.dumps(
            {
                "frames": [str(path) for path in paths],
                "allies": sorted(allies),
                "budget_ms": args.budget_ms,
                "model": str(args.model),
                "summary": summary,
                "skipped": skipped,
                "note": (
                    "real captured frames; unsolved means the generator found "
                    "no exact hit, not necessarily that the map is solvable"
                ),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"jsonl: {jsonl_path}")
    print(f"summary: {summary_path}")
    return 0 if generated else 1


if __name__ == "__main__":
    raise SystemExit(main())
