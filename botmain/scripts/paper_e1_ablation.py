"""Paper-grade E1 ablation benchmark: Pure-MLP vs Pure-GA vs Path-DP vs Hybrid.

Separates pure learning (Pure-MLP), pure evolutionary search (Pure-GA),
classical deterministic grid-DP planning (Path-DP / abs), and Neuro-Symbolic
hybrids on identical states and time budgets so experimental claims stay
methodologically clean and directly citable in a thesis or paper.

Usage (from botmain):
    python scripts/paper_e1_ablation.py --count 20 --difficulty hard --budget 0.5
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from gwbot.eval.benchmark import generate_benchmark  # noqa: E402
from gwbot.learning.infer import infer_context  # noqa: E402
from gwbot.learning.mlp import load_model  # noqa: E402
from gwbot.solver import (  # noqa: E402
    GameEvaluator,
    SolveConfig,
    path_candidates,
    solve_shots,
)
from gwbot.solver.legality import (  # noqa: E402
    genome_problems,
    trajectory_problems,
)


def _eval_path_only(context) -> tuple[int, int]:
    """Run deterministic Path-DP alone and return ``(best_kills, friendly_hits)``."""
    exact = GameEvaluator(context, exact=True)
    best_kills = 0
    for pg in path_candidates(context):
        if genome_problems(pg, context, max_chars=240):
            continue
        ev, tr = exact.evaluate_with_trajectory(pg)
        if ev.friendly_hits > 0:
            continue
        if trajectory_problems(tr, friendly_hits=ev.friendly_hits, allow_friendly=False):
            continue
        best_kills = max(best_kills, len(ev.hit_set))
    return best_kills, 0


def run_ablation(
    *,
    model_path: Path,
    count: int = 20,
    difficulty: str = "hard",
    budget_s: float = 0.5,
    splits: tuple[str, ...] = ("id", "ood_density", "ood_teams"),
) -> dict:
    params, card = load_model(model_path)
    methods = (
        "Pure-MLP",
        "Pure-GA",
        "Path-DP(abs)",
        "Hybrid-GA",
        "Hybrid-MLP",
    )
    results: dict[str, dict[str, dict]] = {}

    for split_idx, split in enumerate(splits):
        states = generate_benchmark(
            count,
            split=split,
            seed=101 + 101 * split_idx,
            difficulty=difficulty,
        )
        split_out: dict[str, dict] = {}
        for method in methods:
            hits = 0
            kills_sum = 0
            multi_hits = 0
            multi_elig = 0
            ff_count = 0
            times_ms: list[float] = []

            for state in states:
                ctx = state.context
                alive_enemies = sum(1 for t in ctx.targets if not t.friendly)
                if alive_enemies >= 2:
                    multi_elig += 1

                t0 = time.perf_counter()
                if method == "Pure-MLP":
                    recs = infer_context(
                        ctx,
                        params,
                        card.config,
                        top_k=5,
                        ga_fallback=False,
                        use_cascade=False,
                    )
                    k = recs[0].kills if (recs and recs[0].friendly == 0) else 0
                    ff = recs[0].friendly if recs else 0
                elif method == "Pure-GA":
                    sol = solve_shots(
                        ctx,
                        SolveConfig(
                            time_budget_s=budget_s,
                            top_k=5,
                            seed=0,
                            use_path=False,
                        ),
                    )
                    k = len(sol.best.evaluation.hit_set) if sol.best else 0
                    ff = sol.best.evaluation.friendly_hits if sol.best else 0
                elif method == "Path-DP(abs)":
                    k, ff = _eval_path_only(ctx)
                elif method == "Hybrid-GA":
                    sol = solve_shots(
                        ctx,
                        SolveConfig(
                            time_budget_s=budget_s,
                            top_k=5,
                            seed=0,
                            use_path=True,
                        ),
                    )
                    k = len(sol.best.evaluation.hit_set) if sol.best else 0
                    ff = sol.best.evaluation.friendly_hits if sol.best else 0
                else:  # Hybrid-MLP
                    recs = infer_context(
                        ctx,
                        params,
                        card.config,
                        top_k=5,
                        ga_fallback=True,
                        ga_budget_s=budget_s,
                        use_cascade=True,
                    )
                    k = recs[0].kills if (recs and recs[0].friendly == 0) else 0
                    ff = recs[0].friendly if recs else 0
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                times_ms.append(elapsed_ms)

                if ff > 0:
                    ff_count += 1
                if k > 0 and ff == 0:
                    hits += 1
                    kills_sum += k
                    if alive_enemies >= 2 and k >= 2:
                        multi_hits += 1

            split_out[method] = {
                "n": len(states),
                "hit_rate": round(hits / max(1, len(states)), 3),
                "avg_kills": round(kills_sum / max(1, len(states)), 3),
                "multi_kill_rate": round(multi_hits / max(1, multi_elig), 3),
                "friendly_fire": ff_count,
                "p50_ms": round(float(np.median(times_ms)), 1),
                "p95_ms": round(float(np.percentile(times_ms, 95)), 1),
            }
        results[split] = split_out
    return {
        "difficulty": difficulty,
        "count_per_split": count,
        "budget_s": budget_s,
        "model": str(model_path),
        "splits": results,
    }


def format_markdown(report: dict) -> str:
    lines = [
        f"### E1 消融对比（difficulty={report['difficulty']}, n={report['count_per_split']}/split, budget={report['budget_s']}s）",
        "",
        "| Split | Method | Hit Rate | Avg Kills | Multi-Kill | FF | p50 (ms) | p95 (ms) |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for split, methods in report["splits"].items():
        for name, row in methods.items():
            lines.append(
                f"| `{split}` | **{name}** | {row['hit_rate']:.3f} | {row['avg_kills']:.3f} "
                f"| {row['multi_kill_rate']:.3f} | {row['friendly_fire']} | {row['p50_ms']:.1f} | {row['p95_ms']:.1f} |"
            )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=ROOT / "models" / "mlp_v1.npz")
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--difficulty", choices=("normal", "hard"), default="hard")
    parser.add_argument("--budget", type=float, default=0.5)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    report = run_ablation(
        model_path=args.model,
        count=args.count,
        difficulty=args.difficulty,
        budget_s=args.budget,
    )
    print(format_markdown(report))
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
