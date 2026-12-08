"""DAgger-style labels: states the MLP misses, labelled by the solver.

The first dataset labels every training state with GA from scratch.  DAgger
asks the opposite question: on states the *current policy* sees and fails, what
would a stronger generator do?  This script:

1. generates hard synthetic states (no clear-corridor guarantee);
2. runs the verified MLP path on each state (no GA fallback);
3. keeps only states where every MLP candidate misses;
4. labels those states with ``solve_shots`` (GA + polyline), verifies the
   labels against the rounded record, and writes a small train/val dataset.

The output is meant for a short warm-start fine-tune of ``mlp_v1``, not for a
full retrain.  The manifest records how many states were generated, skipped
(MLP already solved) and failed to label.

Usage (from botmain):

    py -3 scripts/dagger_labels.py --states 120 --budget-ms 1000
    py -3 scripts/train_mlp.py --data data/mlp_dagger --init models/mlp_v1.npz \
        --epochs 60 --lr 3e-4 --out models/mlp_v11_dagger.npz
    py -3 scripts/eval_mlp.py --model models/mlp_v11_dagger.npz --splits test_id --verified
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT / "src", ROOT / "scripts"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from gwbot.eval.benchmark import SPLITS, generate_benchmark  # noqa: E402
from gwbot.learning.dataset import (  # noqa: E402
    DatasetConfig,
    record_from_state,
)
from gwbot.learning.infer import infer_context  # noqa: E402
from gwbot.learning.mlp import load_model  # noqa: E402
from gwbot.solver import LEGACY_FAMILIES, SolveConfig, solve_shots  # noqa: E402


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--states", type=int, default=120)
    parser.add_argument("--split", default="id", choices=SPLITS)
    parser.add_argument(
        "--hard", action="store_true", help="use the no-corridor difficulty"
    )
    parser.add_argument("--budget-ms", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=9000)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument(
        "--keep-partial",
        action="store_true",
        help=(
            "also keep states where the MLP hits but the solver kills more "
            "(partial improvement), not only total misses"
        ),
    )
    parser.add_argument(
        "--fast-label",
        action="store_true",
        help=(
            "lean solver settings for throughput (12 generations, 36 "
            "population, fewer repairs); use for large DAgger scans"
        ),
    )
    parser.add_argument(
        "--model", type=Path, default=ROOT / "models" / "mlp_v1.npz"
    )
    parser.add_argument(
        "--out", type=Path, default=ROOT / "data" / "mlp_dagger"
    )
    parser.add_argument("--val-fraction", type=float, default=0.2)
    args = parser.parse_args(argv)
    if args.states < 1 or args.budget_ms < 50:
        print("states must be >= 1 and budget-ms >= 50", file=sys.stderr)
        return 2
    if not 0.0 < args.val_fraction < 1.0:
        print("val-fraction must be in (0, 1)", file=sys.stderr)
        return 2

    params, card = load_model(args.model)
    difficulty = "hard" if args.hard else "normal"
    states = generate_benchmark(
        args.states,
        split=args.split,
        seed=args.seed,
        difficulty=difficulty,
    )
    config = DatasetConfig(
        budget_s=args.budget_ms / 1000.0,
        top_k=args.top_k,
        solver_seed=args.seed,
        verify_labels=True,
    )

    records: list[dict] = []
    mlp_solved = 0
    label_failed = 0
    failures: list[dict] = []
    for index, state in enumerate(states):
        proposals = infer_context(
            state.context,
            params,
            card.config,
            top_k=args.top_k,
            refine=True,
            ga_fallback=False,
            time_budget_s=args.budget_ms / 1000.0,
        )
        mlp_best = max((row.kills for row in proposals), default=0)
        if mlp_best > 0:
            mlp_solved += 1
            if not args.keep_partial:
                continue
        solver_kwargs = dict(
            time_budget_s=args.budget_ms / 1000.0,
            top_k=args.top_k,
            seed=args.seed,
            # The MLP has four fixed family heads.  Disable the polyline
            # candidate here: its labels cannot be represented by the
            # network, and it was the source of the earlier
            # "unknown family 'path'" tensor error.
            families=LEGACY_FAMILIES,
            use_path=False,
        )
        if args.fast_label:
            solver_kwargs.update(
                generations=12,
                population_size=36,
                max_evaluations=1200,
                target_repairs=1,
                refine_candidates=1,
                exact_candidates=10,
                exact_reserve_s=0.1,
            )
        solution = solve_shots(state.context, SolveConfig(**solver_kwargs))
        solution.candidates = [
            candidate
            for candidate in solution.candidates
            if candidate.genome.family in LEGACY_FAMILIES
        ]
        solver_best = max(
            (len(candidate.evaluation.hit_set) for candidate in solution.candidates),
            default=0,
        )
        if solver_best <= mlp_best:
            # Not informative: the network is already at least as good here.
            continue
        record, failure = record_from_state(state, solution, config)
        if record is None:
            label_failed += 1
            failures.append(failure or {"state_id": state.state_id})
            continue
        record["source"] = "dagger"
        record["dagger_reason"] = (
            "mlp_miss" if mlp_best == 0 else "mlp_partial"
        )
        records.append(record)
        if (index + 1) % 10 == 0:
            print(
                f"  scanned {index + 1}/{len(states)}: kept={len(records)} "
                f"mlp_solved={mlp_solved} label_failed={label_failed}",
                flush=True,
            )

    if not records:
        print("no informative states found; nothing written", file=sys.stderr)
        return 1
    random.Random(args.seed).shuffle(records)
    val_count = min(
        len(records) - 1,
        max(1, int(round(len(records) * args.val_fraction))),
    )
    val_records = records[:val_count]
    train_records = records[val_count:]

    _write_jsonl(args.out / "train" / "dagger.jsonl", train_records)
    _write_jsonl(args.out / "val" / "dagger.jsonl", val_records)
    _write_jsonl(args.out / "failures" / "failed.jsonl", failures)
    manifest = {
        "kind": "dagger_v1",
        "difficulty": difficulty,
        "split": args.split,
        "seed": args.seed,
        "states_requested": args.states,
        "states_scanned": len(states),
        "mlp_already_solved": mlp_solved,
        "informative_records": len(records),
        "train_records": len(train_records),
        "val_records": len(val_records),
        "label_failed": label_failed,
        "keep_partial": bool(args.keep_partial),
        "fast_label": bool(args.fast_label),
        "model": str(args.model),
        "budget_ms": args.budget_ms,
        "top_k": args.top_k,
        "note": (
            "kept states are informative: MLP missed, or (--keep-partial) the "
            "solver killed more; labels use the four legacy families only"
        ),
    }
    (args.out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(
        f"done: {len(states)} states -> kept {len(records)} "
        f"(train {len(train_records)}, val {len(val_records)}), "
        f"mlp solved {mlp_solved}, label failed {label_failed}"
    )
    print(f"output: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
