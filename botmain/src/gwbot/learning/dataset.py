"""GA-labelled MLP dataset in the plan 9.8 JSONL format.

One line is one state.  Labels are the exact-verified candidates returned by
:func:`gwbot.solver.solve_shots`; only candidates that kill at least one enemy
are kept, so a state with no kill goes to ``failed/`` instead of teaching the
model that a solvable position is hopeless.  Every kept label is replayed
through the exact simulator and its enemy hit set is compared with the label,
which catches a broken expression/coordinate conversion at generation time
rather than after training.

Directory layout::

    data/mlp/
      manifest.json
      train/shard-00000.jsonl
      val/shard-00000.jsonl
      test_id/...
      test_ood_density/...
      test_ood_teams/...
      failed/train-shard-00000.jsonl
      failed/...

Generation is deterministic per ``(split, seed_base, index)`` and resumable:
records already present in a split (or in its failed file) are skipped.  Work
is split into fixed chunks so a rerun writes the same shard names.  ``workers``
uses a process pool; the per-chunk result is returned to the parent, which is
the only writer.

Splits use disjoint seed bases.  ``test_ood_perception`` is not synthesised:
plan 9.8 defines it from real screenshots plus injected noise, so the split is
reserved for the perception pipeline.
"""

from __future__ import annotations

import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

from gwbot.eval import BenchmarkState, generate_state
from gwbot.sim import ShotContext, simulate
from gwbot.solver import (
    LEGACY_FAMILIES,
    SolutionCandidate,
    SolveConfig,
    compile_expression,
    solve_shots,
)

from .encoding import (
    CANVAS,
    GRID_VERSION,
    INPUT_DIM,
    context_from_record,
    encode_record,
    relative_state,
)

DATASET_VERSION = "mlp-dataset-v1"
GENERATOR = "scripts/gen_mlp_data.py"

DEFAULT_SEED_BASES = {
    "train": 11_000,
    "val": 12_000,
    "test_id": 13_000,
    "test_ood_density": 21_000,
    "test_ood_teams": 22_000,
    "test_ood_perception": 23_000,
}
SYNTHETIC_SPLITS = ("train", "val", "test_id", "test_ood_density", "test_ood_teams")

# Dataset splits are named after plan 9.8, while the benchmark generator names
# its distributions id/ood_density/ood_teams.  train/val/test_id are three
# disjoint seed ranges of the same in-distribution map generator.
BENCHMARK_SPLIT = {
    "train": "id",
    "val": "id",
    "test_id": "id",
    "test_ood_density": "ood_density",
    "test_ood_teams": "ood_teams",
}


@dataclass(frozen=True)
class DatasetConfig:
    """Fixed solver settings; changing any of them invalidates a dataset."""

    budget_s: float = 1.0
    top_k: int = 5
    solver_seed: int = 0
    turn: int = 0
    function_mode: str = "normal"
    verify_labels: bool = True
    chunk_size: int = 50
    seed_bases: dict[str, int] = field(
        default_factory=lambda: dict(DEFAULT_SEED_BASES)
    )

    def validate(self) -> None:
        if self.budget_s <= 0:
            raise ValueError("budget_s must be positive")
        if self.top_k < 1:
            raise ValueError("top_k must be at least 1")
        if self.chunk_size < 1:
            raise ValueError("chunk_size must be at least 1")
        unknown = set(self.seed_bases) - set(DEFAULT_SEED_BASES)
        if unknown:
            raise ValueError(f"unknown split seed bases: {sorted(unknown)}")
        bases = list(self.seed_bases.values())
        if len(set(bases)) != len(bases):
            raise ValueError("split seed bases must be distinct")


@dataclass
class SplitReport:
    split: str
    requested: int = 0
    generated: int = 0
    failed: int = 0
    skipped_existing: int = 0
    label_replay_mismatch: int = 0
    elapsed_s: float = 0.0


@dataclass
class DatasetReport:
    splits: dict[str, SplitReport] = field(default_factory=dict)
    started_at: str = ""
    finished_at: str = ""

    @property
    def generated(self) -> int:
        return sum(report.generated for report in self.splits.values())

    @property
    def failed(self) -> int:
        return sum(report.failed for report in self.splits.values())


def split_seed(split: str, index: int, base: int | None = None) -> int:
    """Map an index to a map seed; different splits never share a seed."""
    if base is None:
        if split not in DEFAULT_SEED_BASES:
            raise ValueError(
                f"unknown split {split!r}; expected one of {sorted(DEFAULT_SEED_BASES)}"
            )
        base = DEFAULT_SEED_BASES[split]
    return base * 1_000_003 + index * 1009


def _rounded(value: float) -> float:
    return round(float(value), 6)


def _label_record(candidate: SolutionCandidate, ga_time_ms: int) -> dict:
    return {
        "family": candidate.genome.family.value,
        "params": [_rounded(value) for value in candidate.genome.params],
        "expression": candidate.expression,
        "hit_set": list(candidate.evaluation.hit_set),
        "kill_count": len(candidate.evaluation.hit_set),
        "complexity": int(candidate.genome.complexity),
        "ga_time_ms": ga_time_ms,
    }


def label_from_candidate(
    candidate: SolutionCandidate, ga_time_ms: int
) -> dict | None:
    """Plan 9.8 label, or ``None`` for a legal shot that kills nobody."""
    if not candidate.evaluation.hit_set:
        return None
    return _label_record(candidate, ga_time_ms)


def replay_label(
    label: dict, context: ShotContext
) -> tuple[bool, tuple[int, ...], int]:
    """Replay a label's expression on the exact simulator.

    Returns ``(matches, enemy_hit_set, friendly_hits)``.  The label text is a
    facing-world expression; the simulator expects shooter-relative ``F(t)``,
    so replay shifts by ``context.shooter_facing_x``.
    """
    function = compile_expression(label["expression"])
    shift = context.shooter_facing_x

    def scalar(t: float) -> float:
        return float(function(shift + t))

    trajectory = simulate(scalar, context, exact=True, scalar=scalar)
    hit_indices = {hit.target for hit in trajectory.hits}
    enemy_hits = tuple(
        sorted(
            index
            for index in hit_indices
            if not context.targets[index].friendly
        )
    )
    friendly_hits = sum(
        1 for index in hit_indices if context.targets[index].friendly
    )
    matches = enemy_hits == tuple(sorted(label["hit_set"])) and friendly_hits == 0
    return matches, enemy_hits, friendly_hits


def _state_id(state: BenchmarkState) -> str:
    return state.state_id


def failure_record(
    state: BenchmarkState,
    reason: str,
    solution,
    config: DatasetConfig,
) -> dict:
    return {
        "state_id": _state_id(state),
        "map_seed": state.map_seed,
        "split": state.split,
        "source": "simulator",
        "reason": reason,
        "stop_reason": solution.stop_reason,
        "candidates_returned": len(solution.candidates),
        "elapsed_s": _rounded(solution.elapsed_s),
        "solver_budget_s": config.budget_s,
    }


def record_from_state(
    state: BenchmarkState,
    solution,
    config: DatasetConfig,
) -> tuple[dict | None, dict | None]:
    """Build ``(record, failure)``; exactly one is ``None``.

    Labels are replayed against the *reconstructed* context of the rounded
    record, not the generator's original context.  A hit that only survives
    with full-precision coordinates would not reproduce from the stored
    representation, so it is dropped here rather than surfacing later in
    ``check_mlp_data.py``.
    """
    context = state.context
    shooter, targets, obstacles = relative_state(context)

    record = {
        "state_id": _state_id(state),
        "map_seed": state.map_seed,
        "split": state.split,
        "source": "simulator",
        "turn": config.turn,
        "canvas": dict(CANVAS),
        "shooter": {"x": _rounded(shooter[0]), "y": _rounded(shooter[1])},
        "facing": context.facing,
        "function_mode": config.function_mode,
        "time_budget_s": config.budget_s,
        "targets": [
            {
                "dx": _rounded(target.dx),
                "dy": _rounded(target.dy),
                "team": 0 if target.friendly else 1,
                "alive": bool(target.alive),
                "occluded": bool(target.occluded),
            }
            for target in targets
        ],
        "obstacles": [
            {
                "dx": _rounded(obstacle.dx),
                "dy": _rounded(obstacle.dy),
                "r": _rounded(obstacle.r),
            }
            for obstacle in obstacles
        ],
        "grid_version": GRID_VERSION,
        "labels": [],
    }
    check_context = context_from_record(record) if config.verify_labels else context

    labels: list[dict] = []
    ga_time_ms = int(round(solution.elapsed_s * 1000.0))
    had_hit_candidate = False
    mismatch = 0
    for candidate in solution.candidates:
        label = label_from_candidate(candidate, ga_time_ms)
        if label is None:
            continue
        had_hit_candidate = True
        if config.verify_labels:
            matches, _, _ = replay_label(label, check_context)
            if not matches:
                mismatch += 1
                continue
        labels.append(label)

    labels.sort(
        key=lambda item: (
            -item["kill_count"],
            item["complexity"],
            len(item["expression"]),
            item["expression"],
        )
    )
    labels = labels[: config.top_k]

    if not labels:
        if mismatch or had_hit_candidate:
            reason = "label_replay_mismatch"
        elif solution.candidates:
            reason = "no_hit"
        else:
            reason = solution.stop_reason or "no_legal_candidate"
        return None, failure_record(state, reason, solution, config)

    record["labels"] = labels
    # Fail early if the record cannot be re-encoded for training.
    encode_record(record)
    return record, None


def dedupe_key(record: dict) -> tuple:
    """Repeat-state key: shooter position plus the living soldier set.

    Duplicate maps with a different obstacle layout are kept, because a map
    seed is not repeated across splits and obstacle variation is signal.
    """
    shooter = (round(record["shooter"]["x"], 1), round(record["shooter"]["y"], 1))
    soldiers = tuple(
        sorted(
            (
                round(target["dx"], 1),
                round(target["dy"], 1),
                int(target["team"]),
            )
            for target in record["targets"]
            if target.get("alive", True)
        )
    )
    return shooter + (soldiers,)


def _solve_state(
    split: str, index: int, map_seed: int, config: DatasetConfig
) -> tuple[dict | None, dict | None]:
    state = generate_state(map_seed, split=BENCHMARK_SPLIT[split], index=index)
    state = replace(
        state,
        split=split,
        state_id=f"{split}-{index:04d}-{map_seed}",
    )
    solution = solve_shots(
        state.context,
        SolveConfig(
            time_budget_s=config.budget_s,
            top_k=config.top_k,
            seed=config.solver_seed + index,
            # Labels must stay inside the four families the MLP output layout
            # encodes.  The GA can search ripples, but a ripple label would
            # have no family index in the trained model.
            families=LEGACY_FAMILIES,
        ),
    )
    return record_from_state(state, solution, config)


def _run_chunk(payload: tuple) -> list[tuple[dict | None, dict | None]]:
    split, start, count, config = payload
    results: list[tuple[dict | None, dict | None]] = []
    for index in range(start, start + count):
        seed = split_seed(split, index, config.seed_bases.get(split))
        results.append(_solve_state(split, index, seed, config))
    return results


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    records: list[dict] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                # A crash can leave one partial line; the state is regenerated
                # because its id is absent from the parsed set.
                continue
    return records


def _write_merged(path: Path, records: list[dict]) -> int:
    """Append records not already present, atomically replacing the file."""
    existing = read_jsonl(path)
    seen = {record.get("state_id") for record in existing}
    fresh = [record for record in records if record.get("state_id") not in seen]
    if not fresh:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as handle:
        for record in existing:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True))
            handle.write("\n")
        for record in fresh:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True))
            handle.write("\n")
    os.replace(temp, path)
    return len(fresh)


def _existing_ids(out: Path, split: str) -> set[str]:
    ids: set[str] = set()
    split_dir = out / split
    for path in sorted(split_dir.glob("*.jsonl")):
        ids.update(
            record.get("state_id") for record in read_jsonl(path) if record.get("state_id")
        )
    for path in sorted((out / "failed").glob(f"{split}-*.jsonl")):
        ids.update(
            record.get("state_id") for record in read_jsonl(path) if record.get("state_id")
        )
    return ids


def _chunks(start: int, count: int, size: int) -> list[tuple[int, int]]:
    return [(offset, min(size, count - offset)) for offset in range(start, start + count, size)]


def generate_split(
    out: Path | str,
    split: str,
    count: int,
    config: DatasetConfig,
    *,
    workers: int = 1,
    resume: bool = True,
) -> SplitReport:
    """Generate ``count`` states for one split, skipping existing state ids."""
    config.validate()
    if split not in config.seed_bases:
        raise ValueError(f"unknown split {split!r}")
    if count < 1:
        return SplitReport(split=split)
    out = Path(out)
    report = SplitReport(split=split, requested=count)
    started = time.perf_counter()

    existing = _existing_ids(out, split) if resume else set()
    pending = [
        index
        for index in range(count)
        if f"{split}-{index:04d}-{split_seed(split, index, config.seed_bases[split])}"
        not in existing
    ]
    report.skipped_existing = count - len(pending)
    if not pending:
        report.elapsed_s = time.perf_counter() - started
        return report

    # Keep chunks starting at fixed multiples so a resumed run rewrites the
    # same shard names.
    size = config.chunk_size
    blocks = sorted(
        {
            (index // size) * size
            for index in pending
        }
    )
    payloads = [(split, block, min(size, count - block), config) for block in blocks]

    if workers <= 1:
        results = [_run_chunk(payload) for payload in payloads]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_run_chunk, payloads))

    for block, chunk_results in zip(blocks, results):
        good = [record for record, failure in chunk_results if record is not None]
        bad = [failure for record, failure in chunk_results if record is None]
        written = _write_merged(out / split / f"shard-{block:05d}.jsonl", good)
        _write_merged(out / "failed" / f"{split}-shard-{block:05d}.jsonl", bad)
        report.generated += written
        report.failed += len(bad)
        report.label_replay_mismatch += sum(
            1 for failure in bad if failure["reason"] == "label_replay_mismatch"
        )

    report.elapsed_s = time.perf_counter() - started
    return report


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _scan_dataset(out: Path) -> dict:
    """Count labels, families, complexity and failure reasons on disk."""
    splits: dict[str, dict] = {}
    families: dict[str, int] = {}
    complexity: dict[str, int] = {}
    reasons: dict[str, int] = {}
    labels_total = 0
    failed_total = 0
    for split in SYNTHETIC_SPLITS:
        records = [
            record
            for path in sorted((out / split).glob("*.jsonl"))
            for record in read_jsonl(path)
        ]
        failures = [
            record
            for path in sorted((out / "failed").glob(f"{split}-*.jsonl"))
            for record in read_jsonl(path)
        ]
        splits[split] = {
            "states": len(records),
            "failed": len(failures),
            "shards": len(list((out / split).glob("*.jsonl"))),
        }
        failed_total += len(failures)
        for record in records:
            for label in record.get("labels", []):
                labels_total += 1
                families[label["family"]] = families.get(label["family"], 0) + 1
                key = str(label["complexity"])
                complexity[key] = complexity.get(key, 0) + 1
        for record in failures:
            reason = record.get("reason", "unknown")
            reasons[reason] = reasons.get(reason, 0) + 1
    return {
        "splits": splits,
        "labels": {
            "total": labels_total,
            "families": dict(sorted(families.items())),
            "complexity": dict(sorted(complexity.items(), key=lambda item: int(item[0]))),
        },
        "failed": {"total": failed_total, "reasons": dict(sorted(reasons.items()))},
    }


def write_manifest(
    out: Path | str,
    config: DatasetConfig,
    report: DatasetReport,
) -> dict:
    """Write ``manifest.json`` and return the payload."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    scan = _scan_dataset(out)
    manifest = {
        "dataset_version": DATASET_VERSION,
        "created_at": report.finished_at or _now(),
        "started_at": report.started_at or _now(),
        "generator": GENERATOR,
        "encoding": {
            "grid_version": GRID_VERSION,
            "input_dim": INPUT_DIM,
            "canvas": dict(CANVAS),
            "frame": "shooter_facing_world",
            "note": "TEAM2 dx is mirrored; positions are world units relative to the shooter",
        },
        "solver": {
            "budget_s": config.budget_s,
            "top_k": config.top_k,
            "solver_seed": config.solver_seed,
            "config": "SolveConfig defaults from gwbot.solver.solve",
        },
        "seed_bases": dict(sorted(config.seed_bases.items())),
        "splits": scan["splits"],
        "labels": scan["labels"],
        "failed": scan["failed"],
        "notes": [
            "Only states with at least one exact-verified kill are in a split.",
            "test_ood_perception is not synthesised; it needs real screenshots.",
            "Labels keep the top-K distinct solutions by kill count, complexity and text.",
        ],
    }
    path = out / "manifest.json"
    temp = path.with_suffix(".json.tmp")
    with temp.open("w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(temp, path)
    return manifest
