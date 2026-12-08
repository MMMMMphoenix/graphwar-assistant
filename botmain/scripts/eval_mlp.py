"""Evaluate MLP top-K shots with the exact simulator (plan 9.10 step 2).

Example (from ``botmain``)::

    py -3 scripts/eval_mlp.py --model models/mlp_v1.npz --splits test_id,val
    py -3 scripts/eval_mlp.py --model models/mlp_v1.npz --splits test_ood_density,test_ood_teams

The report counts top-1 hits, top-K hits, friendly fire, kills, family
agreement with the GA labels and inference latency.  ``--limit`` samples the
first N records per split; use ``--shuffle`` to sample across shards instead.
Nothing is written unless ``--report`` is given.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from gwbot.learning import load_model  # noqa: E402
from gwbot.learning.dataset import read_jsonl  # noqa: E402
from gwbot.learning.evaluate import evaluate_split  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data/mlp"))
    parser.add_argument("--model", type=Path, default=Path("models/mlp_v1.npz"))
    parser.add_argument("--splits", default="test_id")
    parser.add_argument("--limit", type=int, default=0, help="0 = every record")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--shuffle", action="store_true")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--refine",
        action="store_true",
        help="apply the solver's coordinate refinement before exact replay",
    )
    parser.add_argument(
        "--verified",
        action="store_true",
        help=(
            "score the live path: target-fit repairs + coordinate refine + "
            "exact ranking (what the overlay runs)"
        ),
    )
    parser.add_argument(
        "--target-fits",
        type=int,
        default=2,
        help="enemies per proposal repaired in --verified mode",
    )
    parser.add_argument(
        "--refine-rounds",
        type=int,
        default=3,
        help="coordinate-refine rounds per candidate in --verified mode",
    )
    parser.add_argument("--report", type=Path, default=None)
    return parser.parse_args()


def _load_split(data: Path, split: str, limit: int, shuffle: bool, seed: int) -> list[dict]:
    records = [
        record
        for path in sorted((data / split).glob("*.jsonl"))
        for record in read_jsonl(path)
    ]
    if shuffle:
        random.Random(seed).shuffle(records)
    if limit > 0:
        records = records[:limit]
    return records


def main() -> int:
    args = parse_args()
    params, card = load_model(args.model)
    splits = [name.strip() for name in args.splits.split(",") if name.strip()]
    report: dict[str, dict] = {}
    for split in splits:
        records = _load_split(args.data, split, args.limit, args.shuffle, args.seed)
        if not records:
            print(f"  {split:20s} no records under {args.data / split}", file=sys.stderr)
            continue
        _, summary = evaluate_split(
            records,
            params,
            card.config,
            top_k=args.top_k,
            refine=args.refine,
            verified=args.verified,
            target_fits=args.target_fits,
            refine_rounds=args.refine_rounds,
        )
        report[split] = summary
        print(
            f"  {split:20s} states={summary['states']:4d} "
            f"top1={summary['top1_hit_rate']:.3f} "
            f"top{args.top_k}={summary['topk_hit_rate']:.3f} "
            f"friendly={summary['friendly_fire_rate']:.3f} "
            f"best_kills={summary['mean_best_kills']:.2f} "
            f"family_acc={summary['top1_family_accuracy']:.3f} "
            f"fwd={summary.get('forward_ms_per_state', 0.0):.2f}ms"
        )
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "model": str(args.model),
            "data": str(args.data),
            "top_k": args.top_k,
            "splits": report,
        }
        args.report.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"report: {args.report}")
    return 0 if report else 1


if __name__ == "__main__":
    raise SystemExit(main())
