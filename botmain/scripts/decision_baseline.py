"""D0-D3 selection baselines on synthetic states.

This is the **selection** half of the decision baseline: every policy chooses
from the same verified candidate pool produced by ``solve_shots``.  It does
not simulate full matches or opponents yet; the gate numbers here are
selection proxies (kills, threat value, exposure), not win rates.

Usage (from botmain):

    py -3 scripts/decision_baseline.py --count 20 --top-k 5 --budget-ms 1000
    py -3 scripts/decision_baseline.py --count 20 --hard --noise-px 1.5
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT / "src",):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import numpy as np  # noqa: E402

from gwbot.decision import (  # noqa: E402
    POLICIES,
    DecisionConfig,
    build_entries,
    expected_metrics,
    select,
)
from gwbot.eval.benchmark import SPLITS, generate_benchmark  # noqa: E402
from gwbot.solver import SolveConfig, solve_shots  # noqa: E402


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))
    return ordered[index]


def _apply_weights(state, pattern: str):
    """Cycle the given weights over enemy targets (deterministic order)."""
    if not pattern.strip():
        return state
    weights = [float(item) for item in pattern.split(",") if item.strip()]
    if not weights:
        return state
    enemy_index = 0
    targets = []
    for target in state.context.targets:
        if target.friendly:
            targets.append(target)
        else:
            targets.append(
                dataclasses.replace(
                    target, weight=weights[enemy_index % len(weights)]
                )
            )
            enemy_index += 1
    context = dataclasses.replace(state.context, targets=tuple(targets))
    return dataclasses.replace(state, context=context)


def _perturb(state, rng: np.random.Generator, noise_px: float):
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


def _summarize(rows: list[dict]) -> dict:
    if not rows:
        return {"states": 0}
    hit = [row for row in rows if row["hit"]]
    return {
        "states": len(rows),
        "pool_coverage": len(hit) / len(rows),
        "hit_rate": len(hit) / len(rows),
        "mean_kills": float(np.mean([row["kills"] for row in hit])) if hit else 0.0,
        "mean_threat": float(np.mean([row["threat"] for row in hit])) if hit else 0.0,
        "mean_exposure": (
            float(np.mean([row["exposure"] for row in hit])) if hit else 0.0
        ),
        "mean_response_risk": (
            float(np.mean([row["response_risk"] for row in hit])) if hit else 0.0
        ),
        "friendly_rate": (
            sum(1 for row in hit if row["friendly"]) / len(hit) if hit else 0.0
        ),
        "mean_threat_ratio": (
            float(np.mean([row["threat_ratio"] for row in hit])) if hit else 0.0
        ),
        "p50_ms": round(statistics.median([row["elapsed_ms"] for row in rows]), 1),
        "p95_ms": round(_percentile([row["elapsed_ms"] for row in rows], 0.95), 1),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", default="id", choices=SPLITS)
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--budget-ms", type=int, default=1000)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--hard", action="store_true")
    parser.add_argument("--noise-px", type=float, default=0.0)
    parser.add_argument("--exposure-penalty", type=float, default=1.0)
    parser.add_argument(
        "--response-budget-ms",
        type=int,
        default=150,
        help="per-enemy solver budget for the D4 one-step response probe",
    )
    parser.add_argument("--risk-weight", type=float, default=1.0)
    parser.add_argument(
        "--pool-runs",
        type=int,
        default=1,
        help=(
            "run solve_shots several times with different seeds and merge the "
            "candidates, so the policies see distinct hit sets; the budget is "
            "split evenly across runs"
        ),
    )
    parser.add_argument(
        "--weight-pattern",
        default="",
        help=(
            "comma-separated target weights cycled over enemies, e.g. "
            "1,1.5,2; empty keeps the generator's equal weights"
        ),
    )
    parser.add_argument(
        "--out-dir", type=Path, default=ROOT / "debug" / "decision_baseline"
    )
    args = parser.parse_args(argv)
    if args.count < 1 or args.budget_ms < 50 or args.top_k < 1:
        print("count >= 1, budget-ms >= 50, top-k >= 1", file=sys.stderr)
        return 2

    difficulty = "hard" if args.hard else "normal"
    states = generate_benchmark(
        args.count, split=args.split, seed=args.seed, difficulty=difficulty
    )
    if args.noise_px > 0:
        states = [
            _perturb(
                state,
                np.random.default_rng(args.seed * 1_000 + index),
                args.noise_px,
            )
            for index, state in enumerate(states)
        ]

    states = [_apply_weights(state, args.weight_pattern) for state in states]
    config = DecisionConfig(
        exposure_penalty=args.exposure_penalty,
        response_budget_s=max(0.0, args.response_budget_ms / 1000.0),
        response_risk_weight=args.risk_weight,
    )
    rows_by_policy: dict[str, list[dict]] = {policy: [] for policy in POLICIES}
    pool_expected: list[dict] = []
    generated: list[dict] = []
    missing_pool = 0

    for index, state in enumerate(states):
        started = time.perf_counter()
        pool_runs = max(1, args.pool_runs)
        per_run_budget = max(0.05, args.budget_ms / 1000.0 / pool_runs)
        candidates = []
        for run in range(pool_runs):
            solution = solve_shots(
                state.context,
                SolveConfig(
                    time_budget_s=per_run_budget,
                    top_k=args.top_k,
                    seed=args.seed + run,
                ),
            )
            candidates.extend(solution.candidates)
        solve_ms = (time.perf_counter() - started) * 1000.0
        entries = build_entries(
            state.context,
            candidates,
            config,
            need_response_risk=args.response_budget_ms > 0,
        )
        if not entries:
            missing_pool += 1
        else:
            pool_expected.append(
                {"state_id": state.state_id, **expected_metrics(entries)}
            )
        max_threat = max((entry.threat for entry in entries), default=0.0)
        for policy_index, policy in enumerate(POLICIES):
            rng = np.random.default_rng(
                args.seed * 10_000 + index * 10 + policy_index
            )
            chosen = select(policy, entries, config=config, rng=rng)
            row = {
                "state_id": state.state_id,
                "policy": policy,
                "pool_size": len(entries),
                "solve_ms": round(solve_ms, 1),
                "hit": chosen is not None,
                "kills": chosen.kills if chosen else 0,
                "threat": chosen.threat if chosen else 0.0,
                "exposure": chosen.exposure if chosen else 0,
                "friendly": chosen.friendly if chosen else 0,
                "response_risk": chosen.response_risk if chosen else 0,
                "nearest_px": (
                    round(chosen.nearest_px, 2)
                    if chosen and np.isfinite(chosen.nearest_px)
                    else None
                ),
                "threat_ratio": (
                    float(chosen.threat) / max_threat if chosen and max_threat else 0.0
                ),
                "expression": chosen.candidate.expression if chosen else "",
                "elapsed_ms": round(solve_ms, 1),
            }
            rows_by_policy[policy].append(row)
            generated.append(row)

    summary = {
        policy: _summarize(rows) for policy, rows in rows_by_policy.items()
    }
    for policy in POLICIES:
        item = summary[policy]
        print(
            f"{policy} states={item.get('states', 0)} "
            f"coverage={item.get('pool_coverage', 0):.3f} "
            f"kills={item.get('mean_kills', 0):.2f} "
            f"threat={item.get('mean_threat', 0):.2f} "
            f"exposure={item.get('mean_exposure', 0):.2f} "
            f"risk={item.get('mean_response_risk', 0):.2f} "
            f"threat_ratio={item.get('mean_threat_ratio', 0):.3f} "
            f"friendly={item.get('friendly_rate', 0):.3f}"
        )
    d3_gain = (
        summary["d3"].get("mean_threat_ratio", 0.0)
        - summary["d1"].get("mean_threat_ratio", 0.0)
    )
    print(f"gate: D3 - D1 threat_ratio = {d3_gain:+.3f} (target >= +0.030)")
    print(f"states without a candidate pool: {missing_pool}")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = args.out_dir / "selection.jsonl"
    with jsonl_path.open("w", encoding="utf-8") as handle:
        for row in generated:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    summary_path = args.out_dir / "selection_summary.json"
    summary_path.write_text(
        json.dumps(
            {
                "split": args.split,
                "difficulty": difficulty,
                "noise_px": args.noise_px,
                "count": args.count,
                "budget_ms": args.budget_ms,
                "top_k": args.top_k,
                "exposure_penalty": args.exposure_penalty,
                "summary": summary,
                "pool_expected": _summarize(
                    [
                        {
                            "hit": True,
                            "kills": row["kills"],
                            "threat": row["threat"],
                            "exposure": row["exposure"],
                            "friendly": row["friendly"],
                            "response_risk": 0,
                            "threat_ratio": 1.0,
                            "elapsed_ms": 0.0,
                        }
                        for row in pool_expected
                    ]
                ),
                "gate_d3_minus_d1_threat_ratio": d3_gain,
                "missing_pool_states": missing_pool,
                "note": (
                    "selection benchmark: all policies share the same verified "
                    "candidate pool; these are not full-game win rates"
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
