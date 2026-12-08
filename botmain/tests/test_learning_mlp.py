"""Tests for the numpy K-head MLP and its tensor loader."""

from __future__ import annotations

import numpy as np
import pytest

from gwbot.learning.curves import (
    CURVE_JAC_LIMIT,
    CURVE_PLANE_Y,
    CURVE_SAMPLES,
    CURVE_Y_LIMIT,
    label_curve,
    predicted_curve,
)
from gwbot.learning.encoding import INPUT_DIM
from gwbot.learning.mlp import (
    MLPConfig,
    decode_suggestions,
    fit,
    init_params,
    load_model,
    loss_and_grads,
    normalize_params,
    predict,
    save_model,
    ModelCard,
)
from gwbot.learning.tensors import (
    FAMILY_NAMES,
    MAX_PARAM_DIM,
    DatasetTensors,
    records_to_tensors,
)


def _batch(seed: int = 3, states: int = 8) -> DatasetTensors:
    rng = np.random.default_rng(seed)
    heads = 4
    inputs = rng.normal(size=(states, 10)).astype(np.float32)
    target_mask = np.zeros((states, 8), dtype=bool)
    target_mask[:, :2] = True
    families = np.tile(np.array([[0, 1, 2, 3]]), (states, 1))
    params = rng.uniform(-0.8, 0.8, size=(states, heads, MAX_PARAM_DIM)).astype(np.float32)
    param_mask = np.zeros((states, heads, MAX_PARAM_DIM), dtype=bool)
    param_mask[:, 0, :2] = True
    param_mask[:, 1, :3] = True
    param_mask[:, 2, :2] = True
    param_mask[:, 3, :3] = True
    label_mask = np.ones((states, heads), dtype=bool)
    return DatasetTensors(
        inputs=inputs,
        target_mask=target_mask,
        families=families,
        params=params,
        param_mask=param_mask,
        label_mask=label_mask,
        state_ids=tuple(f"s{index}" for index in range(states)),
    )


def _single_label_batch(seed: int = 5, states: int = 4) -> DatasetTensors:
    """One abs label and one head: the WTA assignment cannot flip.

    The abs family keeps the analytic curve Jacobian below the trust-region
    clip, so a finite-difference check validates the real derivative.
    """
    rng = np.random.default_rng(seed)
    param_mask = np.zeros((states, 1, MAX_PARAM_DIM), dtype=bool)
    param_mask[:, :, :2] = True
    return DatasetTensors(
        inputs=rng.normal(size=(states, 10)).astype(np.float32),
        target_mask=np.zeros((states, 8), dtype=bool),
        families=np.full((states, 1), 2, dtype=np.int64),
        params=rng.uniform(-0.4, 0.4, size=(states, 1, MAX_PARAM_DIM)).astype(
            np.float32
        ),
        param_mask=param_mask,
        label_mask=np.ones((states, 1), dtype=bool),
        state_ids=tuple(f"s{index}" for index in range(states)),
        hit_dx=rng.uniform(2.0, 12.0, size=(states, 1, 2)).astype(np.float32),
        hit_dy=rng.uniform(-2.0, 2.0, size=(states, 1, 2)).astype(np.float32),
        hit_mask=np.ones((states, 1, 2), dtype=bool),
    )


def _batch_with_targets(seed: int = 3, states: int = 8) -> DatasetTensors:
    """Batch with enemy coordinates at the labels' hit points."""
    batch = _batch(seed=seed, states=states)
    rng = np.random.default_rng(seed + 1)
    hit_dx = rng.uniform(2.0, 12.0, size=(states, 4, 2)).astype(np.float32)
    hit_dy = rng.uniform(-3.0, 3.0, size=(states, 4, 2)).astype(np.float32)
    hit_mask = np.ones((states, 4, 2), dtype=bool)
    hit_mask[:2, 3, :] = False
    return DatasetTensors(
        inputs=batch.inputs,
        target_mask=batch.target_mask,
        families=batch.families,
        params=batch.params,
        param_mask=batch.param_mask,
        label_mask=batch.label_mask,
        state_ids=batch.state_ids,
        hit_dx=hit_dx,
        hit_dy=hit_dy,
        hit_mask=hit_mask,
    )


def _batch_with_flat_targets() -> DatasetTensors:
    """Enemies at height zero at two forward distances; easy to fit."""
    batch = _batch_with_targets()
    hit_dx = np.broadcast_to(
        np.array([6.0, 10.0], dtype=np.float32), (batch.size, 4, 2)
    ).copy()
    hit_dy = np.zeros_like(hit_dx)
    return DatasetTensors(
        inputs=batch.inputs,
        target_mask=batch.target_mask,
        families=batch.families,
        params=batch.params,
        param_mask=batch.param_mask,
        label_mask=batch.label_mask,
        state_ids=batch.state_ids,
        hit_dx=hit_dx,
        hit_dy=hit_dy,
        hit_mask=np.ones_like(hit_dx, dtype=bool),
    )


def test_forward_shapes_and_probabilities():
    config = MLPConfig(input_dim=12, hidden=16, heads=3, seed=0)
    params = init_params(config)
    inputs = np.random.default_rng(1).normal(size=(5, 12))
    probs, raw = predict(params, inputs, config)
    assert probs.shape == (5, 3, len(FAMILY_NAMES))
    assert raw.shape == (5, 3, MAX_PARAM_DIM)
    np.testing.assert_allclose(probs.sum(axis=2), 1.0, atol=1e-12)


def test_gradient_matches_finite_difference():
    batch = _single_label_batch()
    config = MLPConfig(
        input_dim=10, hidden=8, heads=1, weight_decay=0.0, seed=1, curve_weight=1.0
    )
    params = init_params(config, np.random.default_rng(0))
    _, grads, _ = loss_and_grads(params, batch, config)

    epsilon = 1e-6
    tolerance = 1e-5
    for name in params:
        flat = params[name].reshape(-1)
        for index in range(flat.size):
            original = flat[index]
            flat[index] = original + epsilon
            plus, _, _ = loss_and_grads(params, batch, config)
            flat[index] = original - epsilon
            minus, _, _ = loss_and_grads(params, batch, config)
            flat[index] = original
            numeric = (plus - minus) / (2.0 * epsilon)
            assert abs(numeric - grads[name].reshape(-1)[index]) < tolerance, (
                name,
                index,
                numeric,
                grads[name].reshape(-1)[index],
            )


def test_gradient_matches_finite_difference_with_target_loss():
    batch = _single_label_batch()
    config = MLPConfig(
        input_dim=10,
        hidden=8,
        heads=1,
        weight_decay=0.0,
        seed=1,
        target_weight=1.0,
    )
    params = init_params(config, np.random.default_rng(0))
    params["bf"][:] = 0.0
    params["bf"].reshape(1, len(FAMILY_NAMES))[0, 2] = 10.0
    # raw = 0 decodes to the abs family's centres, where the curve Jacobian
    # stays inside the trust region; otherwise the finite difference compares
    # against the clipped surrogate rather than the true derivative.
    params["wp"][:] = 0.0
    params["bp"][:] = 0.0
    _, grads, _ = loss_and_grads(params, batch, config)

    epsilon = 1e-6
    tolerance = 1e-5
    for name in params:
        flat = params[name].reshape(-1)
        for index in range(flat.size):
            original = flat[index]
            flat[index] = original + epsilon
            plus, _, _ = loss_and_grads(params, batch, config)
            flat[index] = original - epsilon
            minus, _, _ = loss_and_grads(params, batch, config)
            flat[index] = original
            numeric = (plus - minus) / (2.0 * epsilon)
            assert abs(numeric - grads[name].reshape(-1)[index]) < tolerance, (
                name,
                index,
                numeric,
                grads[name].reshape(-1)[index],
            )


def test_target_loss_lowers_enemy_region_error():
    batch = _batch_with_flat_targets()

    def train(weight: float) -> dict[str, np.ndarray]:
        config = MLPConfig(
            input_dim=10,
            hidden=48,
            heads=4,
            weight_decay=0.0,
            seed=0,
            target_weight=weight,
        )
        params = init_params(config)
        fit(params, batch, config, epochs=300, batch_size=8, lr=5e-3, seed=0)
        return params

    baseline = train(0.0)
    target_trained = train(1.0)
    config = MLPConfig(
        input_dim=10, hidden=48, heads=4, weight_decay=0.0, target_weight=1.0
    )
    _, _, base_stats = loss_and_grads(baseline, batch, config)
    _, _, target_stats = loss_and_grads(target_trained, batch, config)
    assert target_stats["target_mae"] < base_stats["target_mae"]
    assert target_stats["target_coverage"] > 0.0


def test_wta_training_reduces_loss_and_uses_heads():
    batch = _batch()
    config = MLPConfig(input_dim=10, hidden=48, heads=4, weight_decay=0.0, seed=0)
    params = init_params(config)
    initial, _, _ = loss_and_grads(params, batch, config)
    history = fit(params, batch, config, epochs=300, batch_size=8, lr=5e-3, seed=0)
    final, _, stats = loss_and_grads(params, batch, config)
    assert final < 0.5 * initial
    assert history.last["train_family_accuracy"] >= 0.75
    assert stats["head_usage"] >= 2.0


def test_curve_auxiliary_loss_trains_curve_error_down():
    batch = _batch()
    config = MLPConfig(
        input_dim=10, hidden=48, heads=4, weight_decay=0.0, seed=0, curve_weight=0.1
    )
    params = init_params(config)
    initial, _, initial_stats = loss_and_grads(params, batch, config)
    fit(params, batch, config, epochs=400, batch_size=8, lr=5e-3, seed=0)
    final, _, stats = loss_and_grads(params, batch, config)
    assert "curve_mae" in initial_stats and "curve_mae" in stats
    assert stats["curve_mae"] < initial_stats["curve_mae"]
    assert final < 0.5 * initial
    assert stats["family_accuracy"] >= 0.75


def _normalized_for(name: str, physical: tuple[float, ...]) -> np.ndarray:
    from gwbot.learning.param_stats import PARAM_CENTERS, PARAM_HALF_RANGES

    family = FAMILY_NAMES.index(name)
    raw = np.zeros(MAX_PARAM_DIM)
    values = np.asarray(physical, dtype=np.float64)
    raw[: values.size] = (
        values - PARAM_CENTERS[family, : values.size]
    ) / PARAM_HALF_RANGES[family, : values.size]
    return raw


def test_curve_matches_genome_evaluate_and_jacobian():
    from gwbot.solver.families import Family, Genome

    physical = {
        "poly": (0.5, -0.02, 0.001, 0.0, 0.0),
        "sin": (3.0, 0.5, 0.3),
        "abs": (1.2, 3.0),
        "exp": (-2.0, 0.2, 0.3),
    }
    families = np.arange(len(FAMILY_NAMES))
    raw = np.stack(
        [_normalized_for(name, physical[name]) for name in FAMILY_NAMES]
    )
    y, jac = predicted_curve(families, raw)
    epsilon = 1e-6
    numeric = np.zeros_like(jac)
    for dim in range(MAX_PARAM_DIM):
        delta = np.zeros_like(raw)
        delta[:, dim] = epsilon
        plus, _ = predicted_curve(families, raw + delta)
        minus, _ = predicted_curve(families, raw - delta)
        numeric[:, :, dim] = (plus - minus) / (2.0 * epsilon)
    for family, name in enumerate(FAMILY_NAMES):
        genome = Genome(
            Family(name),
            physical[name],
            degree=5 if name == "poly" else 0,
        )
        expected = np.clip(
            genome.evaluate(CURVE_SAMPLES), -CURVE_Y_LIMIT, CURVE_Y_LIMIT
        )
        np.testing.assert_allclose(y[family], expected, atol=1e-9)
        np.testing.assert_allclose(
            jac[family], np.clip(numeric[family], -CURVE_JAC_LIMIT, CURVE_JAC_LIMIT),
            atol=1e-6,
        )


def test_label_curve_ignores_off_plane_samples():
    raw = _normalized_for("poly", (1.4, 0.0, 0.0, 0.0, 0.0))  # y = 1.4 x
    families = np.array([FAMILY_NAMES.index("poly")])
    normalized = raw[np.newaxis, :]
    y, valid = label_curve(families, normalized)
    inside = np.abs(y[0]) <= CURVE_PLANE_Y
    np.testing.assert_array_equal(valid[0], inside)
    assert valid[0, 0] and not valid[0, -1]


def test_label_curve_keeps_outlier_parameters_unclipped():
    raw = _normalized_for("poly", (1.4, 0.0, 0.0, 0.0, 0.0))
    raw[0] = 2.0  # outside the trained range; labels must not clip
    y, _ = label_curve(np.array([FAMILY_NAMES.index("poly")]), raw[np.newaxis, :])
    assert y[0, 0] == pytest.approx(2.8 * CURVE_SAMPLES[0])


def test_normalize_params_uses_data_scale():
    from gwbot.learning.mlp import PARAM_CENTERS, PARAM_HALF_RANGES

    families = np.array([[0, 1]])  # poly, sin
    params = np.zeros((1, 2, MAX_PARAM_DIM))
    mask = np.zeros((1, 2, MAX_PARAM_DIM), dtype=bool)
    params[0, 0, 0] = PARAM_CENTERS[0, 0] + PARAM_HALF_RANGES[0, 0]
    params[0, 1, 0] = PARAM_CENTERS[1, 0] - PARAM_HALF_RANGES[1, 0]
    mask[0, 0, 0] = True
    mask[0, 1, 0] = True
    normalized = normalize_params(families, params, mask)
    assert normalized[0, 0, 0] == pytest.approx(1.0)
    assert normalized[0, 1, 0] == pytest.approx(-1.0)
    assert normalized[0, 0, 1] == 0.0


def test_decode_suggestions_respects_predicted_family_bounds():
    probs = np.zeros((2, len(FAMILY_NAMES)))
    probs[0, FAMILY_NAMES.index("abs")] = 0.9
    probs[1, FAMILY_NAMES.index("poly")] = 0.8
    raw = np.zeros((2, MAX_PARAM_DIM))
    raw[0, 0] = 1.0
    raw[0, 1] = -1.0
    raw[1, 0] = 0.5
    suggestions = decode_suggestions(probs, raw)
    top = suggestions[0]
    assert top.family == "abs"
    assert top.genome.family.value == "abs"
    assert top.genome.params[0] == pytest.approx(0.56 + 3.71)
    assert top.genome.params[1] == pytest.approx(5.68 - 6.11)
    poly = [item for item in suggestions if item.family == "poly"][0]
    assert poly.genome.params[0] == pytest.approx(0.7)


def test_decode_clips_out_of_range_outputs():
    probs = np.zeros((1, len(FAMILY_NAMES)))
    probs[0, 0] = 1.0
    raw = np.full((1, MAX_PARAM_DIM), 5.0)
    suggestion = decode_suggestions(probs, raw)[0]
    assert suggestion.genome.params[0] == pytest.approx(1.4)


def test_save_load_roundtrip(tmp_path):
    config = MLPConfig(input_dim=12, hidden=16, heads=3, seed=0)
    params = init_params(config)
    card = ModelCard.from_config(config, created_at="2026-10-31T00:00:00+00:00")
    path = tmp_path / "model.npz"
    save_model(path, params, card, extra={"note": "test"})
    loaded, loaded_card = load_model(path)
    assert loaded_card.config == config
    assert loaded_card.families == tuple(FAMILY_NAMES)
    inputs = np.random.default_rng(2).normal(size=(4, 12))
    expected_probs, expected_raw = predict(params, inputs, config)
    got_probs, got_raw = predict(loaded, inputs, loaded_card.config)
    np.testing.assert_allclose(got_probs, expected_probs)
    np.testing.assert_allclose(got_raw, expected_raw)


def _record(labels: list[dict]) -> dict:
    return {
        "state_id": "unit-0",
        "map_seed": 1,
        "split": "unit",
        "source": "simulator",
        "turn": 0,
        "canvas": {"xmin": -25.0, "xmax": 25.0, "ymin": -15.0, "ymax": 15.0},
        "shooter": {"x": -10.0, "y": -2.0},
        "facing": 1,
        "function_mode": "normal",
        "time_budget_s": 1.0,
        "targets": [{"dx": 12.0, "dy": 6.0, "team": 1, "alive": True, "occluded": False}],
        "obstacles": [],
        "grid_version": "relative-32x32-v1",
        "labels": labels,
    }


def test_records_to_tensors_param_mask():
    record = _record(
        [
            {
                "family": "poly",
                "params": [0.5, -0.02],
                "expression": "0.5*x - 0.02*x^2",
                "hit_set": [0],
                "kill_count": 1,
                "complexity": 3,
                "ga_time_ms": 100,
            },
            {
                "family": "sin",
                "params": [3.0, 0.5, 0.1],
                "expression": "3*sin(0.5*x + 0.1)",
                "hit_set": [0],
                "kill_count": 1,
                "complexity": 4,
                "ga_time_ms": 100,
            },
        ]
    )
    tensors = records_to_tensors([record], max_labels=3)
    assert tensors.inputs.shape == (1, INPUT_DIM)
    assert tensors.families.shape == (1, 3)
    assert tensors.families[0, 0] == FAMILY_NAMES.index("poly")
    assert tensors.families[0, 1] == FAMILY_NAMES.index("sin")
    assert tensors.label_mask.tolist() == [[True, True, False]]
    assert tensors.param_mask[0, 0].tolist() == [True, True, True, True, True]
    assert tensors.param_mask[0, 1].tolist() == [True, True, True, False, False]
    assert tensors.param_mask[0, 2].sum() == 0


def test_too_many_labels_rejected():
    record = _record(
        [
            {
                "family": "poly",
                "params": [0.5],
                "expression": "0.5*x",
                "hit_set": [0],
                "kill_count": 1,
                "complexity": 2,
                "ga_time_ms": 100,
            }
        ]
        * 4
    )
    with pytest.raises(ValueError):
        records_to_tensors([record], max_labels=3)
