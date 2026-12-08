"""Write a human-readable spot-check sheet for the MLP dataset (plan 9.10 step 1).

Example (from ``botmain``)::

    py -3 scripts/spotcheck_mlp_data.py --data data/mlp --count 100

The sheet samples records across splits, re-encodes each one, rebuilds the
shot context and replays every GA label on the exact simulator.  It is meant
for eyeballing: state geometry, label text, hit sets and the occupancy grid.
``debug/`` is local-only and may contain state ids (no player names).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from gwbot.learning.dataset import read_jsonl, replay_label  # noqa: E402
from gwbot.learning.encoding import (  # noqa: E402
    GRID_SIZE,
    INPUT_DIM,
    context_from_record,
    encode_record,
)

SPLITS = ("train", "val", "test_id", "test_ood_density", "test_ood_teams")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data/mlp"))
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--out", type=Path, default=Path("debug/mlp_spotcheck.txt"))
    return parser.parse_args()


def _even(items: list[dict], count: int) -> list[dict]:
    """Deterministic even sample that includes the first and last record."""
    if count >= len(items):
        return items
    if count <= 1:
        return items[:count]
    step = (len(items) - 1) / (count - 1)
    return [items[round(index * step)] for index in range(count)]


def _grid_preview(grid) -> list[str]:
    """Coarse text preview: every fourth cell, '#' solid."""
    rows = []
    for row in range(0, GRID_SIZE, 4):
        line = "".join(
            "#" if grid[row, column] > 0.5 else "."
            for column in range(0, GRID_SIZE, 4)
        )
        rows.append(line)
    return rows


def main() -> int:
    args = parse_args()
    pools = {
        split: [
            record
            for path in sorted((args.data / split).glob("*.jsonl"))
            for record in read_jsonl(path)
        ]
        for split in SPLITS
    }
    available = [split for split, pool in pools.items() if pool]
    if not available:
        print(f"no records under {args.data}", file=sys.stderr)
        return 1
    per_split = {}
    remaining = args.count
    for index, split in enumerate(available):
        take = remaining // (len(available) - index)
        per_split[split] = max(1, min(take, len(pools[split])))
        remaining -= per_split[split]

    lines: list[str] = []
    checked = 0
    labels_ok = 0
    labels_bad = 0
    for split in available:
        records = _even(pools[split], per_split[split])
        lines.append(f"\n{'=' * 78}\n{split}: {len(records)} of {len(pools[split])} records\n{'=' * 78}")
        for record in records:
            checked += 1
            features = encode_record(record)
            context = context_from_record(record)
            grid_filled = int((features.grid > 0.5).sum())
            lines.append(
                f"\n[{record['state_id']}] facing={record['facing']} "
                f"shooter=({record['shooter']['x']:.4f}, {record['shooter']['y']:.4f}) "
                f"targets={len(record['targets'])} obstacles={len(record['obstacles'])}"
            )
            lines.append(
                f"  input_dim={features.vector.shape[0]} grid_cells={grid_filled}/{GRID_SIZE * GRID_SIZE} "
                f"target_mask={int(features.target_mask.sum())}"
            )
            for index, target in enumerate(record["targets"]):
                lines.append(
                    f"  target[{index}] dx={target['dx']:+.3f} dy={target['dy']:+.3f} "
                    f"{'enemy' if target['team'] else 'friend'} "
                    f"{'alive' if target.get('alive', True) else 'dead'}"
                    f"{' occluded' if target.get('occluded') else ''}"
                )
            for label in record["labels"]:
                matches, enemy, friendly = replay_label(label, context)
                labels_ok += int(matches)
                labels_bad += int(not matches)
                lines.append(
                    f"  label {label['family']:4s} {label['expression']} "
                    f"kills={label['kill_count']} hit_set={label['hit_set']} "
                    f"replay={'OK' if matches else 'MISMATCH'} enemy={list(enemy)} "
                    f"friendly={friendly}"
                )
            lines.extend(f"  |{row}|" for row in _grid_preview(features.grid))

    lines.append(
        f"\nCHECKED {checked} records, {labels_ok + labels_bad} labels: "
        f"{labels_ok} replays OK, {labels_bad} mismatched"
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        f"spotcheck: records={checked} labels={labels_ok + labels_bad} "
        f"ok={labels_ok} mismatch={labels_bad} input_dim={INPUT_DIM}"
    )
    print(f"sheet: {args.out}")
    return 0 if labels_bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
