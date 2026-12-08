"""Tests for the MLP state encoding and GA-labelled dataset writer."""

from __future__ import annotations

import json

import numpy as np
import pytest

from gwbot.eval import BenchmarkState
from gwbot.learning import (
    GRID_SIZE,
    GRID_VERSION,
    INPUT_DIM,
    MAX_TARGETS,
    DatasetConfig,
    StateFeatures,
    check_record,
    context_from_record,
    dedupe_key,
    encode_context,
    encode_record,
    generate_split,
    inspect_dataset,
    record_from_state,
    replay_label,
    split_seed,
    write_manifest,
)
from gwbot.learning import dataset as dataset_module
from gwbot.learning.tensors import load_split_many
from gwbot.sim import ShotContext, ShotObstacle, ShotTarget, simulate
from gwbot.solver import (
    Evaluation,
    Genome,
    Family,
    SolutionCandidate,
    SolutionSet,
)

ORIGIN = (400.0, 240.0)


def make_context(
    *,
    shooter: tuple[float, float] = (246.0, 240.0),
    targets: tuple[ShotTarget, ...] = (),
    obstacles: tuple[ShotObstacle, ...] = (),
    facing: int = 1,
) -> ShotContext:
    return ShotContext(
        shooter_px=shooter,
        origin_px=ORIGIN,
        facing=facing,
        targets=targets,
        obstacles=obstacles,
    )


def straight_candidate(context: ShotContext) -> SolutionCandidate:
    genome = Genome(Family.POLY, (0.0,))
    trajectory = simulate(
        genome.evaluate, context, exact=True, scalar=genome.evaluate_scalar
    )
    return SolutionCandidate(
        genome=genome,
        evaluation=Evaluation(
            score=100.0, hit_set=(0,), complexity=genome.complexity
        ),
        trajectory=trajectory,
        subset=(0,),
        expression=genome.expression_at(context.shooter_facing_x),
    )


def make_state(context: ShotContext, index: int = 0) -> BenchmarkState:
    enemies = sum(1 for target in context.targets if not target.friendly)
    friends = len(context.targets) - enemies
    return BenchmarkState(
        state_id=f"train-{index:04d}-1",
        split="train",
        map_seed=1,
        context=context,
        enemies=enemies,
        friends=friends,
        obstacles=len(context.obstacles),
    )


def test_encoding_shapes_and_dimension() -> None:
    context = make_context(
        targets=(ShotTarget(554.0, 240.0), ShotTarget(300.0, 200.0, friendly=True)),
        obstacles=(ShotObstacle(400.0, 240.0, 10.0),),
    )
    features = encode_context(context)
    assert isinstance(features, StateFeatures)
    assert features.targets.shape == (MAX_TARGETS, 6)
    assert features.target_mask.tolist()[:2] == [True, True]
    assert not features.target_mask[2:].any()
    assert features.grid.shape == (GRID_SIZE, GRID_SIZE)
    assert features.globals.shape == (10,)
    assert features.vector.shape == (INPUT_DIM,)
    assert np.isfinite(features.vector).all()


def test_forward_targets_win_the_last_slots() -> None:
    ahead = tuple(ShotTarget(300.0 + 20.0 * index, 240.0) for index in range(8))
    behind = ShotTarget(200.0, 240.0)  # dx = -2.99, unreachable this turn
    features = encode_context(make_context(targets=(behind, *ahead)))
    assert features.target_mask.all()
    assert (features.targets[:, 0] > 0).all()


def test_targets_are_sorted_by_relative_x_and_masked() -> None:
    near = ShotTarget(454.0, 240.0)  # dx = 13.5
    far = ShotTarget(554.0, 240.0)  # dx = 20
    features = encode_context(
        make_context(targets=(far, near), facing=1)
    )
    assert features.targets[0, 0] < features.targets[1, 0]
    assert features.targets[0, 0] == pytest.approx(
        (454.0 - 246.0) / 15.4 / 50.0, abs=1e-6
    )
    assert features.targets[1, 0] == pytest.approx(20.0 / 50.0, abs=1e-5)


def test_encoding_mirrors_team2() -> None:
    left = make_context(
        shooter=(246.0, 240.0),
        targets=(ShotTarget(554.0, 240.0),),
        obstacles=(
            ShotObstacle(400.0, 220.0, 10.0),
            ShotObstacle(500.0, 260.0, 20.0),
        ),
        facing=1,
    )
    right = make_context(
        shooter=(554.0, 240.0),
        targets=(ShotTarget(246.0, 240.0),),
        obstacles=(
            ShotObstacle(400.0, 220.0, 10.0),
            ShotObstacle(300.0, 260.0, 20.0),
        ),
        facing=-1,
    )
    a = encode_context(left)
    b = encode_context(right)
    np.testing.assert_allclose(a.targets, b.targets, atol=1e-6)
    np.testing.assert_array_equal(a.target_mask, b.target_mask)
    np.testing.assert_allclose(a.grid, b.grid, atol=1e-6)
    np.testing.assert_allclose(a.globals[:-1], b.globals[:-1], atol=1e-6)
    assert a.globals[-1] == 1.0 and b.globals[-1] == -1.0


def test_occlusion_and_nearest_terrain_features() -> None:
    context = make_context(
        targets=(
            ShotTarget(554.0, 240.0),  # straight ray crosses the disc
            ShotTarget(500.0, 300.0),  # above the disc
        ),
        obstacles=(ShotObstacle(400.0, 240.0, 20.0),),
    )
    features = encode_context(context)
    rows = {round(float(row[0]), 5): row for row in features.targets[:2]}
    through = rows[round(20.0 / 50.0, 5)]
    above = rows[round((500.0 - 246.0) / 15.4 / 50.0, 5)]
    assert through[4] == 1.0
    assert above[4] == 0.0
    assert 0.0 <= through[5] <= 1.0
    assert 0.0 <= above[5] <= 1.0


def test_grid_marks_terrain_position() -> None:
    context = make_context(obstacles=(ShotObstacle(400.0, 240.0, 20.0),))
    features = encode_context(context)
    assert features.grid.sum() > 0
    # Shooter facing x is -10, so ahead = 35 units; the disc sits at dx=10.
    column = int(10.0 / 35.0 * GRID_SIZE)
    rows = np.nonzero(features.grid[:, max(0, column - 1) : column + 2].any(axis=1))[0]
    assert rows.size
    assert rows.min() <= GRID_SIZE // 2 <= rows.max()


def test_encode_record_matches_context_encoding() -> None:
    context = make_context(
        targets=(ShotTarget(554.0, 240.0), ShotTarget(450.0, 280.0, friendly=True)),
        obstacles=(ShotObstacle(400.0, 200.0, 5.0),),
    )
    state = make_state(context)
    solution = SolutionSet(
        candidates=[straight_candidate(context)], elapsed_s=0.25
    )
    record, failure = record_from_state(
        state, solution, DatasetConfig(budget_s=1.0)
    )
    assert failure is None
    encoded = encode_record(record)
    direct = encode_context(context, time_budget_s=1.0)
    np.testing.assert_allclose(encoded.vector, direct.vector, atol=1e-6)


def test_load_split_many_merges_extra_directories(tmp_path) -> None:
    context = make_context(targets=(ShotTarget(554.0, 240.0),))
    record, failure = record_from_state(
        make_state(context),
        SolutionSet(candidates=[straight_candidate(context)], elapsed_s=0.1),
        DatasetConfig(budget_s=1.0),
    )
    assert failure is None and record is not None
    for name in ("main", "extra"):
        shard = tmp_path / name / "train"
        shard.mkdir(parents=True)
        (shard / "part.jsonl").write_text(
            json.dumps(record) + "\n", encoding="utf-8"
        )

    merged = load_split_many(
        tmp_path / "main", "train", extra=(tmp_path / "extra",)
    )
    assert merged.size == 2
    assert merged.inputs.shape[0] == 2


def test_record_schema_and_labels() -> None:
    context = make_context(targets=(ShotTarget(554.0, 240.0),))
    state = make_state(context)
    solution = SolutionSet(
        candidates=[straight_candidate(context)], elapsed_s=0.123
    )
    record, failure = record_from_state(
        state, solution, DatasetConfig(budget_s=1.0, top_k=3)
    )
    assert failure is None
    assert record["state_id"] == state.state_id
    assert record["map_seed"] == 1
    assert record["split"] == "train"
    assert record["source"] == "simulator"
    assert record["grid_version"] == GRID_VERSION
    assert record["facing"] == 1
    assert record["shooter"]["x"] == pytest.approx(-10.0)
    assert record["targets"][0]["team"] == 1
    assert record["targets"][0]["dx"] == pytest.approx(20.0, abs=1e-5)
    label = record["labels"][0]
    assert label["family"] == "poly"
    assert label["params"] == [0.0]
    assert label["hit_set"] == [0]
    assert label["kill_count"] == 1
    assert label["ga_time_ms"] == 123

    matches, hits, friendly = replay_label(label, context)
    assert matches
    assert hits == (0,)
    assert friendly == 0


def test_label_replay_detects_a_wrong_hit_set() -> None:
    context = make_context(targets=(ShotTarget(554.0, 240.0),))
    state = make_state(context)
    record, _ = record_from_state(
        state,
        SolutionSet(candidates=[straight_candidate(context)], elapsed_s=0.1),
        DatasetConfig(budget_s=1.0),
    )
    label = dict(record["labels"][0])
    label["hit_set"] = [7]
    matches, hits, _ = replay_label(label, context)
    assert not matches
    assert hits == (0,)


def test_a_legal_shot_without_a_kill_is_a_failed_state() -> None:
    context = make_context(targets=(ShotTarget(554.0, 400.0),))
    genome = Genome(Family.POLY, (2.0,))
    trajectory = simulate(
        genome.evaluate, context, exact=True, scalar=genome.evaluate_scalar
    )
    candidate = SolutionCandidate(
        genome=genome,
        evaluation=Evaluation(score=0.0, hit_set=()),
        trajectory=trajectory,
        subset=(0,),
        expression=genome.expression_at(context.shooter_facing_x),
    )
    record, failure = record_from_state(
        make_state(context),
        SolutionSet(candidates=[candidate], elapsed_s=0.2),
        DatasetConfig(budget_s=1.0),
    )
    assert record is None
    assert failure["reason"] == "no_hit"


def test_empty_solution_is_a_failed_state() -> None:
    context = make_context(targets=(ShotTarget(554.0, 240.0),))
    record, failure = record_from_state(
        make_state(context),
        SolutionSet(stop_reason="no_legal_candidate"),
        DatasetConfig(),
    )
    assert record is None
    assert failure["reason"] == "no_legal_candidate"
    assert failure["state_id"] == "train-0000-1"


def test_split_seeds_are_disjoint_and_stable() -> None:
    names = ("train", "val", "test_id", "test_ood_density", "test_ood_teams")
    seeds = {split_seed(name, index) for name in names for index in range(40)}
    assert len(seeds) == len(names) * 40
    assert split_seed("train", 7) == split_seed("train", 7)


def test_generate_split_writes_failures_manifest_and_resumes(
    tmp_path, monkeypatch
) -> None:
    def empty_solver(context, config=None):
        return SolutionSet(stop_reason="no_targets")

    monkeypatch.setattr(dataset_module, "solve_shots", empty_solver)
    config = DatasetConfig(budget_s=0.01, chunk_size=2)
    report = generate_split(tmp_path, "train", 3, config)
    assert report.failed == 3
    assert report.generated == 0
    failed_lines = [
        line
        for path in (tmp_path / "failed").glob("train-*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(failed_lines) == 3

    again = generate_split(tmp_path, "train", 3, config)
    assert again.skipped_existing == 3
    assert again.failed == 0
    total = sum(
        len(path.read_text(encoding="utf-8").splitlines())
        for path in (tmp_path / "failed").glob("train-*.jsonl")
    )
    assert total == 3

    from gwbot.learning import DatasetReport

    manifest = write_manifest(tmp_path, config, DatasetReport())
    assert manifest["dataset_version"]
    assert manifest["encoding"]["grid_version"] == GRID_VERSION
    assert manifest["splits"]["train"]["failed"] == 3
    assert manifest["failed"]["reasons"]["no_targets"] == 3
    on_disk = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert on_disk["splits"]["train"]["states"] == 0


def test_record_roundtrips_to_a_replayable_context() -> None:
    context = make_context(
        shooter=(300.0, 220.0),
        targets=(
            ShotTarget(250.0, 220.0),
            ShotTarget(250.0, 260.0, friendly=True),
        ),
        obstacles=(ShotObstacle(400.0, 280.0, 6.0),),
        facing=-1,
    )
    record, failure = record_from_state(
        make_state(context, 3),
        SolutionSet(candidates=[straight_candidate(context)], elapsed_s=0.2),
        DatasetConfig(budget_s=1.0),
    )
    assert failure is None
    rebuilt = context_from_record(record)
    assert rebuilt.facing == context.facing
    assert rebuilt.shooter_px == pytest.approx(context.shooter_px, abs=1e-4)
    assert len(rebuilt.targets) == len(context.targets)
    for a, b in zip(rebuilt.targets, context.targets):
        assert a.x == pytest.approx(b.x, abs=1e-4)
        assert a.y == pytest.approx(b.y, abs=1e-4)
        assert a.friendly == b.friendly
    matches, _, _ = replay_label(record["labels"][0], rebuilt)
    assert matches
    np.testing.assert_allclose(
        encode_context(rebuilt).vector, encode_record(record).vector, atol=1e-5
    )


def test_check_record_reports_a_corrupted_record() -> None:
    context = make_context(targets=(ShotTarget(554.0, 240.0),))
    record, _ = record_from_state(
        make_state(context),
        SolutionSet(candidates=[straight_candidate(context)], elapsed_s=0.1),
        DatasetConfig(budget_s=1.0),
    )
    assert check_record(record) == []
    broken = json.loads(json.dumps(record))
    broken["labels"][0]["expression"] = "0"
    broken["labels"][0]["hit_set"] = [4]
    problems = check_record(broken)
    assert any("out of range" in problem for problem in problems)


def test_inspect_dataset_reports_duplicates(tmp_path) -> None:
    context = make_context(targets=(ShotTarget(554.0, 240.0),))
    record, _ = record_from_state(
        make_state(context),
        SolutionSet(candidates=[straight_candidate(context)], elapsed_s=0.1),
        DatasetConfig(budget_s=1.0),
    )
    split_dir = tmp_path / "train"
    split_dir.mkdir()
    path = split_dir / "shard-00000.jsonl"
    path.write_text(
        json.dumps(record) + "\n" + json.dumps(record) + "\n", encoding="utf-8"
    )
    report = inspect_dataset(tmp_path)
    assert report["checked_records"] == 2
    assert report["duplicates"] == 1
    assert not report["ok"]
    assert report["families"] == {"poly": 2}


def test_dedupe_key_uses_shooter_and_living_soldiers() -> None:
    context = make_context(targets=(ShotTarget(554.0, 240.0),))
    record, _ = record_from_state(
        make_state(context),
        SolutionSet(candidates=[straight_candidate(context)], elapsed_s=0.1),
        DatasetConfig(budget_s=1.0),
    )
    copy = json.loads(json.dumps(record))
    assert dedupe_key(record) == dedupe_key(copy)
    copy["shooter"]["x"] += 1.0
    assert dedupe_key(record) != dedupe_key(copy)
