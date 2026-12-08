"""Validate a generated MLP dataset (plan 9.8 quality checks).

Re-encodes every record, rebuilds the simulator context from the stored
shooter-relative coordinates, replays every label exactly, and reports
duplicates, family/complexity distributions, target/obstacle counts and
failure reasons.

Example (from ``botmain``)::

    py -3 scripts/check_mlp_data.py --data data/mlp
    py -3 scripts/check_mlp_data.py --data data/mlp --sample 100 --report debug/mlp_quality.json

Exit code 1 means at least one hard problem (schema, label replay, duplicate,
or an empty label list in a split).  ``--sample`` checks only the first N
records per split but still scans every failed record for reasons.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from gwbot.learning import inspect_dataset  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data/mlp"))
    parser.add_argument(
        "--sample",
        type=int,
        default=None,
        help="check only the first N records per split",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="write the full JSON report to this path",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.data.exists():
        print(f"dataset not found: {args.data}", file=sys.stderr)
        return 2
    if args.sample is not None and args.sample < 1:
        print("--sample must be positive", file=sys.stderr)
        return 2

    report = inspect_dataset(args.data, sample=args.sample)
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print(
        f"checked={report['checked_records']} "
        f"problems={report['problem_count']} "
        f"duplicates={report['duplicates']} "
        f"failed={report['failed']['total']} "
        f"ok={report['ok']}"
    )
    print(f"splits: {report['splits']}")
    print(f"families: {report['families']}")
    print(f"complexity: {report['complexity']}")
    print(f"labels/state: {report['labels_per_state']}")
    print(f"targets/state: {report['targets_per_state']}")
    print(f"obstacles/state: {report['obstacles_per_state']}")
    print(f"failure reasons: {report['failed']['reasons']}")
    for problem in report["problems"][:10]:
        print(f"  {problem['state_id']}: {problem['problem']}")
    if args.report is not None:
        print(f"report: {args.report}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
