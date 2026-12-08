"""Batch-evaluate the GA on reproducible synthetic states.

This is the first half of plan E1: it measures the GA alone, at a fixed budget,
on the in-distribution, density-OOD and team-size-OOD splits from
``gwbot.eval.benchmark``.  The MLP half runs on the same states once it exists.

Metrics are top-1 hit rate (any enemy hit), multi-kill rate, friendly-fire
rate, legal-output rate, mean hits and latency.  The plan's GA acceptance gate
is a 2 s budget with a top-1 hit rate of at least 95% on the in-distribution
split; ``--acceptance`` prints pass/fail.

Example (from botmain):

    py -3 scripts/eval_ga.py --split all --count 20 --budget-ms 2000
    py -3 scripts/eval_ga.py --split id --count 50 --budget-ms 500 --tag fast

The benchmark and the GA are deterministic for a fixed seed as long as the
runs stop on the generation cap rather than the wall clock.  When the time
budget binds, latency-dependent stopping makes exact reproduction unlikely;
the stop reason is part of every record's summary.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from gwbot.eval import (  # noqa: E402
    SPLITS,
    EvalRecord,
    format_summary,
    generate_benchmark,
    summarize,
)
from gwbot.solver import (  # noqa: E402
    LEGACY_FAMILIES,
    SolveConfig,
    solve_shots,
)


def run_split(
    split: str,
    args: argparse.Namespace,
) -> tuple[list[EvalRecord], list[dict]]:
    states = generate_benchmark(
        args.count,
        split=split,
        seed=args.seed,
        split_offset=SPLITS.index(split),
    )
    records: list[EvalRecord] = []
    rows: list[dict] = []
    print(f"\n== split={split} ==")
    for position, state in enumerate(states):
        started = time.perf_counter()
        solution = solve_shots(
            state.context,
            SolveConfig(
                time_budget_s=args.budget_ms / 1000.0,
                generations=args.generations,
                population_size=args.population,
                top_k=1,
                seed=args.seed,
                families=LEGACY_FAMILIES if args.no_ripple else None,
                use_path=not args.no_path,
            ),
        )
        wall_ms = (time.perf_counter() - started) * 1000.0
        candidate = solution.best
        record = EvalRecord(
            state_id=state.state_id,
            split=split,
            map_seed=state.map_seed,
            budget_ms=args.budget_ms,
            enemies=state.enemies,
            friends=state.friends,
            obstacles=state.obstacles,
            elapsed_ms=solution.elapsed_s * 1000.0,
        )
        if candidate is None:
            record.legal = False
            record.problems = ("no legal candidate",)
        else:
            record.expression = candidate.expression
            record.family = candidate.genome.family.value
            record.subset = candidate.subset
            record.hits = tuple(candidate.evaluation.hit_set)
            record.friendly_hits = candidate.evaluation.friendly_hits
            record.score = candidate.evaluation.score
            record.legal = candidate.legal
            record.problems = candidate.problems
        records.append(record)
        rows.append(
            {
                **asdict(record),
                "hits": list(record.hits),
                "problems": list(record.problems),
                "wall_ms": wall_ms,
                "stop_reason": solution.stop_reason,
                "generations": solution.generations,
                "evaluations": solution.evaluations,
                "exact_checked": solution.exact_checked,
            }
        )
        print(
            f"[{position:03d}] {state.state_id} "
            f"e={state.enemies} f={state.friends} o={state.obstacles} "
            f"hits={record.hit_count} friendly={record.friendly_hits} "
            f"legal={'T' if record.legal else 'F'} "
            f"{record.elapsed_ms:.0f}ms "
            f"{record.expression or '<none>'}"
        )
    return records, rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split",
        choices=(*SPLITS, "all"),
        default="id",
        help="benchmark split, or 'all' for the three synthetic splits",
    )
    parser.add_argument("--count", type=int, default=20, help="states per split")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--budget-ms", type=int, default=2000)
    parser.add_argument("--generations", type=int, default=30)
    parser.add_argument("--population", type=int, default=60)
    parser.add_argument(
        "--no-ripple",
        action="store_true",
        help="ablation: search only the four legacy families (no trend+ripple)",
    )
    parser.add_argument(
        "--no-path",
        action="store_true",
        help="ablation: disable the deterministic grid-DP path candidate",
    )
    parser.add_argument("--acceptance", type=float, default=0.95)
    parser.add_argument("--tag", default="", help="suffix for the output files")
    parser.add_argument(
        "--out-dir",
        default=str(ROOT / "debug" / "eval"),
        help="where to write JSONL records and the summary",
    )
    args = parser.parse_args(argv)
    if args.count < 1:
        print("--count must be positive")
        return 2

    splits = list(SPLITS) if args.split == "all" else [args.split]
    all_records: list[EvalRecord] = []
    all_rows: list[dict] = []
    summaries: dict[str, dict] = {}

    for split in splits:
        records, rows = run_split(split, args)
        summaries[split] = summarize(records)
        all_records.extend(records)
        all_rows.extend(rows)
        print(f"summary {split}: {format_summary(summaries[split])}")

    overall = summarize(all_records)
    print(f"\nsummary all: {format_summary(overall)}")

    acceptance_split = "id" if "id" in summaries else splits[0]
    rate = float(summaries[acceptance_split].get("hit_rate", 0.0))
    passed = rate >= args.acceptance
    print(
        f"acceptance split={acceptance_split} hit_rate={rate:.3f} "
        f"target={args.acceptance:.3f}: {'PASS' if passed else 'FAIL'}"
    )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = args.tag or f"seed{args.seed}-b{args.budget_ms}"
    split_tag = "all" if len(splits) > 1 else splits[0]
    jsonl_path = out_dir / f"ga_{split_tag}_{tag}.jsonl"
    summary_path = out_dir / f"ga_{split_tag}_{tag}.json"
    with jsonl_path.open("w", encoding="utf-8") as handle:
        for row in all_rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    summary_path.write_text(
        json.dumps(
            {
                "config": {
                    "splits": splits,
                    "count": args.count,
                    "seed": args.seed,
                    "budget_ms": args.budget_ms,
                    "generations": args.generations,
                    "population": args.population,
                    "ripple": not args.no_ripple,
                },
                "splits": summaries,
                "overall": overall,
                "acceptance": {
                    "split": acceptance_split,
                    "target": args.acceptance,
                    "hit_rate": rate,
                    "passed": passed,
                },
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"records: {jsonl_path}")
    print(f"summary: {summary_path}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
