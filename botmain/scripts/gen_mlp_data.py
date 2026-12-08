"""Generate GA-labelled JSONL states for the MLP (plan 9.8 / 9.10 step 1).

Example (from ``botmain``)::

    # pipeline smoke test, roughly a minute
    py -3 scripts/gen_mlp_data.py --states 20 --budget-ms 300 --out data/mlp-smoke

    # plan 9.8 debug set
    py -3 scripts/gen_mlp_data.py --states 2000 --budget-ms 1000 --workers 4

    # add small OOD sets to the same dataset
    py -3 scripts/gen_mlp_data.py --out data/mlp --ood-states 100

The command is resumable: rerunning the same command skips state ids already
present in the split or its failed file.  Changing ``--budget-ms``, ``--top-k``
or the split seed bases requires a new output directory, because the manifest
records them as immutable dataset settings.

No screenshots or player data are written.  ``test_ood_perception`` is not
synthesised here; it belongs to the perception pipeline.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from gwbot.learning import (  # noqa: E402
    DEFAULT_SEED_BASES,
    DatasetConfig,
    DatasetReport,
    generate_split,
    write_manifest,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _counts(total: int, splits: list[str]) -> dict[str, int]:
    """70/15/15 for the three in-distribution splits, at least one each."""
    if not splits:
        return {}
    if len(splits) == 1:
        return {splits[0]: total}
    if total < len(splits):
        return {split: 1 for split in splits[:total]}
    if splits == ["train", "val", "test_id"]:
        val = max(1, int(round(total * 0.15)))
        test = max(1, int(round(total * 0.15)))
        train = total - val - test
        if train < 1:
            train, val, test = total - 2, 1, 1
        return {"train": train, "val": val, "test_id": test}
    base = total // len(splits)
    return {
        split: base + (1 if index < total % len(splits) else 0)
        for index, split in enumerate(splits)
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("data/mlp"))
    parser.add_argument(
        "--states",
        type=int,
        default=2000,
        help="total in-distribution states (train/val/test_id)",
    )
    parser.add_argument(
        "--splits",
        default="train,val,test_id",
        help="comma-separated in-distribution splits",
    )
    parser.add_argument(
        "--ood-states",
        type=int,
        default=0,
        help="states for each of test_ood_density and test_ood_teams (0 = skip)",
    )
    parser.add_argument("--budget-ms", type=int, default=1000)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--solver-seed", type=int, default=0)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--chunk-size", type=int, default=50)
    parser.add_argument(
        "--no-verify",
        action="store_true",
        help="skip exact replay of every label (debug only)",
    )
    parser.add_argument(
        "--no-resume",
        action="store_true",
        help="regenerate states already present (do not combine with a partial run)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    splits = [name.strip() for name in args.splits.split(",") if name.strip()]
    unknown = [name for name in splits if name not in DEFAULT_SEED_BASES]
    if unknown:
        print(f"unknown splits: {unknown}", file=sys.stderr)
        return 2
    if args.budget_ms <= 0 or args.top_k < 1 or args.workers < 1:
        print("budget-ms, top-k and workers must be positive", file=sys.stderr)
        return 2

    config = DatasetConfig(
        budget_s=args.budget_ms / 1000.0,
        top_k=args.top_k,
        solver_seed=args.solver_seed,
        chunk_size=args.chunk_size,
        verify_labels=not args.no_verify,
    )
    counts = _counts(args.states, splits)
    if args.ood_states > 0:
        counts["test_ood_density"] = args.ood_states
        counts["test_ood_teams"] = args.ood_states

    args.out.mkdir(parents=True, exist_ok=True)
    report = DatasetReport(started_at=_now())
    print(
        f"out={args.out} budget={args.budget_ms} ms top_k={config.top_k} "
        f"workers={args.workers} states={counts}"
    )
    for split, count in counts.items():
        part = generate_split(
            args.out,
            split,
            count,
            config,
            workers=args.workers,
            resume=not args.no_resume,
        )
        report.splits[split] = part
        print(
            f"  {split:20s} requested={part.requested:5d} "
            f"written={part.generated:5d} failed={part.failed:5d} "
            f"skipped={part.skipped_existing:5d} "
            f"mismatch={part.label_replay_mismatch:3d} "
            f"{part.elapsed_s:7.1f}s"
        )

    report.finished_at = _now()
    manifest = write_manifest(args.out, config, report)
    print(
        f"\ndone: states={sum(s['states'] for s in manifest['splits'].values())} "
        f"failed={manifest['failed']['total']} "
        f"labels={manifest['labels']['total']} "
        f"families={manifest['labels']['families']}"
    )
    print(f"manifest: {args.out / 'manifest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
