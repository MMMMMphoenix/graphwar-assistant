"""Dataset quality checks for the MLP JSONL files (plan 9.8).

The generator already replays every label once.  This module re-opens the
written files, rebuilds a :class:`~gwbot.sim.ShotContext` from each record and
replays the labels again, which catches schema drift, a broken coordinate
round-trip and hand edits.  It also reports duplicate states, label-family and
complexity distributions, and failure reasons.

The synthetic dataset uses the fixed world origin at capture ``(400, 240)``;
the record stores the shooter in facing-world coordinates, so the reconstruction
is ``sx = 400 + facing * x * 15.4`` and ``sy = 240 - y * 15.4``.  Perceived
states use the same fixed cross; if that ever changes, pass ``origin_px``.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .dataset import DATASET_VERSION, read_jsonl, dedupe_key, replay_label, split_seed
from .encoding import (
    GRID_VERSION,
    INPUT_DIM,
    ORIGIN_PX,
    context_from_record,
    encode_record,
)
REQUIRED_KEYS = (
    "state_id",
    "map_seed",
    "split",
    "shooter",
    "facing",
    "targets",
    "obstacles",
    "grid_version",
    "labels",
)
SPLIT_NAMES = (
    "train",
    "val",
    "test_id",
    "test_ood_density",
    "test_ood_teams",
)


@dataclass(frozen=True)
class RecordProblem:
    state_id: str
    problem: str


def check_record(record: dict, *, origin_px: tuple[float, float] = ORIGIN_PX) -> list[str]:
    """Return every hard problem found in one record (empty means valid)."""
    problems: list[str] = []
    missing = [key for key in REQUIRED_KEYS if key not in record]
    if missing:
        return [f"missing keys: {missing}"]
    if record["grid_version"] != GRID_VERSION:
        problems.append(
            f"grid_version {record['grid_version']!r} != {GRID_VERSION!r}"
        )
    try:
        features = encode_record(record)
    except (KeyError, TypeError, ValueError) as exc:
        return [f"cannot encode: {exc}"]
    if features.vector.shape[0] != INPUT_DIM:
        problems.append(f"unexpected input dimension {features.vector.shape[0]}")
    labels = record["labels"]
    if not labels:
        problems.append("no labels (should be in failed/)")
        return problems

    targets = record["targets"]
    for index, label in enumerate(labels):
        for key in ("family", "params", "expression", "hit_set", "kill_count"):
            if key not in label:
                problems.append(f"label {index}: missing {key}")
                return problems
        if label["kill_count"] != len(label["hit_set"]):
            problems.append(f"label {index}: kill_count != len(hit_set)")
        if any(
            not isinstance(hit, int) or hit < 0 or hit >= len(targets)
            for hit in label["hit_set"]
        ):
            problems.append(f"label {index}: hit_set out of range")
            continue
        if len(label["params"]) > 5:
            problems.append(f"label {index}: too many params")

    try:
        context = context_from_record(record, origin_px=origin_px)
    except (KeyError, TypeError, ValueError) as exc:
        problems.append(f"cannot rebuild context: {exc}")
        return problems

    for index, label in enumerate(labels):
        try:
            matches, _, _ = replay_label(label, context)
        except Exception as exc:  # noqa: BLE001 - a quality report must survive bad text
            problems.append(f"label {index}: replay raised {type(exc).__name__}: {exc}")
            continue
        if not matches:
            problems.append(f"label {index}: replay hit set differs from label")
    return problems


def _split_files(out: Path, split: str) -> list[Path]:
    return sorted((out / split).glob("*.jsonl"))


def inspect_dataset(
    out: Path | str,
    *,
    sample: int | None = None,
    keep_problems: int = 50,
) -> dict:
    """Validate on-disk splits and return a JSON-ready report.

    ``sample`` limits the number of records checked per split; statistics are
    computed on the checked subset.  The report's ``ok`` is false when any
    hard problem, duplicate or empty label list is found.
    """
    out = Path(out)
    problems: list[RecordProblem] = []
    families: Counter[str] = Counter()
    complexity: Counter[int] = Counter()
    labels_per_state: Counter[int] = Counter()
    target_counts: Counter[int] = Counter()
    obstacle_counts: Counter[int] = Counter()
    split_counts: Counter[str] = Counter()
    seen: dict[tuple, str] = {}
    duplicates = 0
    checked = 0

    for split in SPLIT_NAMES:
        records = [
            record for path in _split_files(out, split) for record in read_jsonl(path)
        ]
        if sample is not None:
            records = records[:sample]
        for record in records:
            checked += 1
            split_counts[record.get("split", split)] += 1
            found = check_record(record)
            for problem in found:
                problems.append(RecordProblem(record.get("state_id", "?"), problem))
            key = dedupe_key(record)
            if key in seen:
                duplicates += 1
                problems.append(
                    RecordProblem(
                        record.get("state_id", "?"),
                        f"duplicate of {seen[key]}",
                    )
                )
            else:
                seen[key] = record.get("state_id", "?")
            labels = record.get("labels", [])
            labels_per_state[len(labels)] += 1
            target_counts[len(record.get("targets", []))] += 1
            obstacle_counts[len(record.get("obstacles", []))] += 1
            for label in labels:
                families[label.get("family", "?")] += 1
                complexity[int(label.get("complexity", 0))] += 1

    failed_records = [
        record for path in sorted((out / "failed").glob("*.jsonl")) for record in read_jsonl(path)
    ]
    reasons = Counter(record.get("reason", "?") for record in failed_records)
    manifest_path = out / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}

    return {
        "dataset_version": manifest.get("dataset_version", DATASET_VERSION),
        "encoding": manifest.get("encoding", {}).get("grid_version", GRID_VERSION),
        "checked_records": checked,
        "ok": not problems,
        "problems": [
            {"state_id": item.state_id, "problem": item.problem}
            for item in problems[:keep_problems]
        ],
        "problem_count": len(problems),
        "duplicates": duplicates,
        "splits": dict(sorted(split_counts.items())),
        "labels_per_state": dict(sorted(labels_per_state.items())),
        "families": dict(sorted(families.items())),
        "complexity": dict(sorted(complexity.items())),
        "targets_per_state": dict(sorted(target_counts.items())),
        "obstacles_per_state": dict(sorted(obstacle_counts.items())),
        "failed": {"total": len(failed_records), "reasons": dict(sorted(reasons.items()))},
    }


def split_seed_set(split_bases: dict[str, int], count: int) -> dict[str, set[int]]:
    """Seeds per split, useful for asserting that splits do not overlap."""
    return {
        split: {split_seed(split, index, base) for index in range(count)}
        for split, base in split_bases.items()
    }
