"""E1 pilot: GA and MLP on the same synthetic ShotContexts.

Plan 9.10 asks for a method comparison under fixed shot budgets.  This script
runs four generators on identical states:

* ``ga``        - pure GA, deterministic path candidate disabled;
* ``ga_path``   - GA plus the grid-DP polyline candidate;
* ``mlp``       - the live verified MLP path (target fits + refine + exact);
* ``mlp_ga``    - MLP with the seeded GA fallback enabled.

Every candidate is already exact-replayed by the generator, so the metrics
here are hit rates, not network confidence.  The synthetic benchmark
guarantees one clear corridor per state, so these numbers are an upper bound
and are not live-game hit rates.

Usage (from botmain):

    py -3 scripts/e1_compare.py --count 10 --budgets 250,500,1000,2000
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import statistics
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT / "src", ROOT / "scripts"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from gwbot.eval.benchmark import SPLITS, generate_benchmark  # noqa: E402
from gwbot.learning.encoding import encode_context  # noqa: E402
from gwbot.learning.infer import infer_context  # noqa: E402
from gwbot.learning.mlp import load_model  # noqa: E402
from gwbot.solver import SolveConfig, solve_shots  # noqa: E402


def _perturb_state(state, rng: np.random.Generator, noise_px: float):
    """Approximate P2 perception: jitter every detected coordinate."""
    targets = tuple(
        dataclasses.replace(
            target,
            x=target.x + float(rng.normal(0.0, noise_px)),
            y=target.y + float(rng.normal(0.0, noise_px)),
        )
        for target in state.context.targets
    )
    obstacles = tuple(
        dataclasses.replace(
            obstacle,
            x=obstacle.x + float(rng.normal(0.0, noise_px)),
            y=obstacle.y + float(rng.normal(0.0, noise_px)),
            r=max(1.0, obstacle.r + float(rng.normal(0.0, noise_px * 0.1))),
        )
        for obstacle in state.context.obstacles
    )
    context = dataclasses.replace(
        state.context,
        shooter_px=(
            state.context.shooter_px[0] + float(rng.normal(0.0, noise_px)),
            state.context.shooter_px[1] + float(rng.normal(0.0, noise_px)),
        ),
        targets=targets,
        obstacles=obstacles,
    )
    return dataclasses.replace(state, context=context)


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))
    return ordered[index]


def _summarize(rows: list[dict]) -> dict:
    if not rows:
        return {}
    latencies = [row["elapsed_ms"] for row in rows]
    return {
        "states": len(rows),
        "hit_rate": sum(row["hit"] for row in rows) / len(rows),
        "top1_hit_rate": sum(row["top1_hit"] for row in rows) / len(rows),
        "mean_best_kills": sum(row["best_kills"] for row in rows) / len(rows),
        "friendly_fire_rate": sum(row["friendly"] for row in rows) / len(rows),
        "p50_ms": round(statistics.median(latencies), 1),
        "p95_ms": round(_percentile(latencies, 0.95), 1),
    }


def _ga_row(state, budget_ms: int, use_path: bool, seed: int) -> dict:
    started = time.perf_counter()
    solution = solve_shots(
        state.context,
        SolveConfig(
            time_budget_s=budget_ms / 1000.0,
            top_k=1,
            seed=seed,
            use_path=use_path,
        ),
    )
    elapsed = (time.perf_counter() - started) * 1000.0
    best = solution.candidates[0] if solution.candidates else None
    hits = tuple(best.evaluation.hit_set) if best else ()
    return {
        "state_id": state.state_id,
        "hit": bool(hits),
        "top1_hit": bool(hits),
        "best_kills": len(hits),
        "friendly": bool(best and best.evaluation.friendly_hits),
        "family": best.genome.family.value if best else "",
        "elapsed_ms": elapsed,
        "stop_reason": solution.stop_reason,
    }


def _mlp_row(state, params, config, budget_ms: int, fallback: bool) -> dict:
    started = time.perf_counter()
    rows = infer_context(
        state.context,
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
        "state_id": state.state_id,
        "hit": any(row.kills > 0 for row in rows),
        "top1_hit": bool(first and first.kills > 0),
        "best_kills": max((row.kills for row in rows), default=0),
        "friendly": any(row.friendly > 0 for row in rows),
        "family": first.family if first else "",
        "elapsed_ms": elapsed,
        "stop_reason": first.stop_reason if first else "",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--splits", default="id", help="comma-separated: id,ood_density,ood_teams"
    )
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--budgets", default="250,500,1000,2000")
    parser.add_argument(
        "--hard",
        action="store_true",
        help="skip the clear-corridor guarantee (some states unsolvable)",
    )
    parser.add_argument(
        "--noise-px",
        type=float,
        default=0.0,
        help="perception-noise sigma in capture pixels (0 = exact synthetic)",
    )
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--model", type=Path, default=ROOT / "models" / "mlp_v1.npz"
    )
    parser.add_argument(
        "--out-dir", type=Path, default=ROOT / "debug" / "e1"
    )
    args = parser.parse_args(argv)

    splits = [item.strip() for item in args.splits.split(",") if item.strip()]
    unknown = [item for item in splits if item not in SPLITS]
    if unknown:
        print(f"unknown split(s): {', '.join(unknown)}", file=sys.stderr)
        return 2
    budgets = [int(item) for item in args.budgets.split(",") if item.strip()]
    if not budgets or min(budgets) < 50 or args.count < 1:
        print("budgets must be >= 50 and count >= 1", file=sys.stderr)
        return 2

    params, card = load_model(args.model)
    generated: list[dict] = []
    summary: dict[str, dict] = {}
    difficulty = "hard" if args.hard else "normal"
    args.out_dir.mkdir(parents=True, exist_ok=True)

    for split_index, split in enumerate(splits):
        states = generate_benchmark(
            args.count,
            split=split,
            seed=args.seed,
            difficulty=difficulty,
        )
        if args.noise_px > 0:
            states = [
                _perturb_state(
                    state,
                    np.random.default_rng(
                        args.seed * 1_000 + split_index * 100 + index
                    ),
                    args.noise_px,
                )
                for index, state in enumerate(states)
            ]
        for state in states:
            # Encoding is part of the MLP cost; do a warm-up encode so the
            # first state does not pay import/initialisation time.
            encode_context(state.context, turn=0, time_budget_s=1.0)

        for budget in budgets:
            rows = {"ga": [], "ga_path": [], "mlp": [], "mlp_ga": []}
            for state in states:
                rows["ga"].append(_ga_row(state, budget, False, args.seed))
                rows["ga_path"].append(_ga_row(state, budget, True, args.seed))
                rows["mlp"].append(
                    _mlp_row(state, params, card.config, budget, False)
                )
                rows["mlp_ga"].append(
                    _mlp_row(state, params, card.config, budget, True)
                )
            for method, method_rows in rows.items():
                key = f"{split}/{method}/b{budget}"
                summary[key] = _summarize(method_rows)
                for row in method_rows:
                    generated.append(
                        {
                            "split": split,
                            "difficulty": difficulty,
                            "noise_px": args.noise_px,
                            "method": method,
                            "budget_ms": budget,
                            **row,
                        }
                    )
                item = summary[key]
                print(
                    f"{split:13s} {method:8s} b={budget:5d} "
                    f"hit={item['hit_rate']:.3f} "
                    f"top1={item['top1_hit_rate']:.3f} "
                    f"kills={item['mean_best_kills']:.2f} "
                    f"friendly={item['friendly_fire_rate']:.3f} "
                    f"p50={item['p50_ms']:.0f}ms p95={item['p95_ms']:.0f}ms",
                    flush=True,
                )

    jsonl_path = args.out_dir / "e1_pilot.jsonl"
    with jsonl_path.open("w", encoding="utf-8") as handle:
        for row in generated:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    summary_path = args.out_dir / "e1_pilot_summary.json"
    summary_path.write_text(
        json.dumps(
            {
                "model": str(args.model),
                "splits": splits,
                "difficulty": difficulty,
                "noise_px": args.noise_px,
                "count": args.count,
                "budgets_ms": budgets,
                "seed": args.seed,
                "summary": summary,
                "note": (
                    "synthetic benchmark states guarantee one clear corridor; "
                    "these are upper bounds, not live-game hit rates"
                ),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"jsonl: {jsonl_path}")
    print(f"summary: {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
