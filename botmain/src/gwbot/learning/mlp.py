"""K-head MLP shot generator (plan 5.12 / 5.14), in plain numpy.

The network is a small MLP with two heads per candidate slot:

* a function-family classifier (``NUM_FAMILIES`` classes per head),
* a parameter regressor (``MAX_PARAM_DIM`` values per head, normalised to
  roughly ``[-1, 1]`` by data-driven per-family statistics).

Training uses winner-take-all: for every label, the head with the lowest
per-label loss is the one that receives the gradient.  A head that predicts the
wrong family still pays the classification loss, but its parameter output is
not pulled toward the label's parameters (plan 5.14: a wrong family must not
drag the parameters).  This keeps multimodal labels from being averaged.

``MLPConfig.curve_weight`` enables the optional curve-level auxiliary loss from
:mod:`gwbot.learning.curves`: the predicted curve is compared with each label
curve at fixed forward distances, which is much closer to the 7 px hit test
than coefficient-space Huber.  It is off by default so old models stay
reproducible; ``scripts/train_mlp.py`` enables it.

Why numpy and not torch: the project targets CPU inference in this phase,
torch is not installed, and the model is small enough (a few hundred thousand
parameters) that an explicit forward/backward pass is easy to audit.  The
weights are stored in a ``.npz`` file with a JSON model card; training and
inference share exactly one implementation.

Parameter normalisation: each family/dimension has a center and a scale taken
from the training-label distribution (medians and the 90th percentile of the
absolute deviation).  A label's parameters are mapped with
``(value - center) / scale``; at inference the predicted family's constants
map back and the result is clipped to the solver's legal bounds.  Normalising
by the legal bounds was tried first and matched the label spread poorly:
poly coefficients cluster around zero while the repair bound is +-8, so the
network spent all its precision representing a range the labels never use.
Poly is still decoded at degree 5; coefficients beyond the label's degree are
trained toward zero.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from gwbot.solver.families import (
    MAX_POLY_DEGREE,
    PARAM_BOUNDS,
    POLY_COEFF_BOUND,
    Family,
    Genome,
    repair,
)

from .curves import (
    CURVE_HUBER_DELTA,
    CURVE_SAMPLES,
    label_curve,
    predicted_curve,
)
from .encoding import INPUT_DIM
from .param_stats import PARAM_CENTERS, PARAM_HALF_RANGES
from .tensors import (
    FAMILY_NAMES,
    MAX_PARAM_DIM,
    NUM_FAMILIES,
    DatasetTensors,
)

DEFAULT_HEADS = 5
DEFAULT_HIDDEN = 256
HUBER_DELTA = 0.5
PARAM_WEIGHT = 1.0


def _family_bounds(family: str) -> tuple[tuple[float, float], ...]:
    """Per-family parameter bounds, in solver parameter order."""
    if family == "poly":
        return tuple((-POLY_COEFF_BOUND, POLY_COEFF_BOUND) for _ in range(MAX_POLY_DEGREE))
    return PARAM_BOUNDS[Family(family)]


# Data-driven parameter scaling lives in ``param_stats`` (shared with the
# curve loss); the arrays are re-exported here because the model card and the
# decoder use them.


@dataclass(frozen=True)
class MLPConfig:
    input_dim: int = INPUT_DIM
    hidden: int = DEFAULT_HIDDEN
    heads: int = DEFAULT_HEADS
    families: int = NUM_FAMILIES
    param_dim: int = MAX_PARAM_DIM
    family_weight: float = 1.0
    param_weight: float = PARAM_WEIGHT
    # Auxiliary trajectory loss (``curves.py``): 0 disables it.  It compares
    # the predicted curve with each label curve at fixed forward distances,
    # which is closer to the hit test than coefficient-space Huber.
    curve_weight: float = 0.0
    # Enemy-region curve loss: weight the label-curve comparison only at fixed
    # samples within ``target_region_width`` of an enemy the label killed.
    # Zero disables it.  ``target_hit_radius`` is only the reporting radius
    # for the target_hit_rate statistic (world units, 7 px / 15.4).
    target_weight: float = 0.0
    target_region_width: float = 2.0
    target_hit_radius: float = 0.45
    weight_decay: float = 1e-4
    seed: int = 0

    def validate(self) -> None:
        if self.input_dim < 1 or self.hidden < 1:
            raise ValueError("input_dim and hidden must be positive")
        if self.heads < 1:
            raise ValueError("heads must be at least 1")
        if self.families != NUM_FAMILIES:
            raise ValueError("family head must cover the solver registry")
        if self.param_dim < MAX_PARAM_DIM:
            raise ValueError(f"param_dim must be at least {MAX_PARAM_DIM}")
        if self.curve_weight < 0.0:
            raise ValueError("curve_weight must not be negative")
        if self.target_weight < 0.0:
            raise ValueError("target_weight must not be negative")
        if self.target_region_width <= 0.0:
            raise ValueError("target_region_width must be positive")
        if self.target_hit_radius <= 0.0:
            raise ValueError("target_hit_radius must be positive")


def init_params(config: MLPConfig, rng: np.random.Generator | None = None) -> dict[str, np.ndarray]:
    """He-initialised weights; biases start at zero."""
    config.validate()
    rng = rng if rng is not None else np.random.default_rng(config.seed)

    def linear(fan_in: int, fan_out: int) -> tuple[np.ndarray, np.ndarray]:
        scale = np.sqrt(2.0 / fan_in)
        return (
            rng.normal(0.0, scale, size=(fan_in, fan_out)),
            np.zeros(fan_out, dtype=np.float64),
        )

    w1, b1 = linear(config.input_dim, config.hidden)
    w2, b2 = linear(config.hidden, config.hidden)
    wf, bf = linear(config.hidden, config.heads * config.families)
    wp, bp = linear(config.hidden, config.heads * config.param_dim)
    return {
        "w1": w1,
        "b1": b1,
        "w2": w2,
        "b2": b2,
        "wf": wf,
        "bf": bf,
        "wp": wp,
        "bp": bp,
    }


def _forward(params: dict[str, np.ndarray], inputs: np.ndarray, config: MLPConfig):
    pre1 = inputs @ params["w1"] + params["b1"]
    h1 = np.maximum(pre1, 0.0)
    pre2 = h1 @ params["w2"] + params["b2"]
    h2 = np.maximum(pre2, 0.0)
    logits = (h2 @ params["wf"] + params["bf"]).reshape(
        -1, config.heads, config.families
    )
    raw = (h2 @ params["wp"] + params["bp"]).reshape(
        -1, config.heads, config.param_dim
    )
    return {
        "inputs": inputs,
        "pre1": pre1,
        "h1": h1,
        "pre2": pre2,
        "h2": h2,
        "logits": logits,
        "raw": raw,
    }


def predict(
    params: dict[str, np.ndarray], inputs: np.ndarray, config: MLPConfig
) -> tuple[np.ndarray, np.ndarray]:
    """Return ``(family_probs, normalized_params)`` for a batch of inputs."""
    cache = _forward(params, np.asarray(inputs, dtype=np.float64), config)
    logits = cache["logits"]
    shifted = logits - logits.max(axis=2, keepdims=True)
    exp = np.exp(shifted)
    probs = exp / exp.sum(axis=2, keepdims=True)
    return probs, cache["raw"]


def normalize_params(families: np.ndarray, params: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Map label parameters into the network's ``[-1, 1]`` space.

    ``families`` is ``(N, K)``, ``params`` and ``mask`` are ``(N, K, P)``.
    Invalid dimensions stay zero.
    """
    families = np.asarray(families)
    safe = np.clip(families, 0, NUM_FAMILIES - 1)
    centers = PARAM_CENTERS[safe]  # (N, K, P)
    halves = PARAM_HALF_RANGES[safe]
    normalized = (np.asarray(params, dtype=np.float64) - centers) / halves
    return np.where(mask, normalized, 0.0)


def _huber(residual: np.ndarray, delta: float = HUBER_DELTA) -> np.ndarray:
    absolute = np.abs(residual)
    return np.where(absolute <= delta, 0.5 * residual**2, delta * (absolute - 0.5 * delta))


def _huber_grad(residual: np.ndarray, delta: float = HUBER_DELTA) -> np.ndarray:
    absolute = np.abs(residual)
    return np.where(absolute <= delta, residual, delta * np.sign(residual))


def loss_and_grads(
    params: dict[str, np.ndarray],
    batch: DatasetTensors,
    config: MLPConfig,
) -> tuple[float, dict[str, np.ndarray], dict[str, float]]:
    """WTA loss and analytic gradients for one batch.

    Only labelled rows contribute.  Every label is assigned to the head with
    the lowest ``family CE + param Huber + curve Huber`` cost (parameter and
    curve terms counted only when the head's predicted family matches).
    Gradients are averaged over labels, and weight decay is added to the
    weight matrices.
    """
    inputs = np.asarray(batch.inputs, dtype=np.float64)
    label_mask = np.asarray(batch.label_mask, dtype=bool)
    families = np.asarray(batch.families)
    label_params = normalize_params(families, batch.params, batch.param_mask)
    param_mask = np.asarray(batch.param_mask, dtype=bool)

    cache = _forward(params, inputs, config)
    logits = cache["logits"]
    raw = cache["raw"]
    n, heads, fam_count = logits.shape
    label_count = families.shape[1]

    shifted = logits - logits.max(axis=2, keepdims=True)
    exp = np.exp(shifted)
    probs = exp / exp.sum(axis=2, keepdims=True)
    log_probs = shifted - np.log(exp.sum(axis=2, keepdims=True))

    safe_families = np.clip(families, 0, fam_count - 1)
    ce = -np.take_along_axis(log_probs, safe_families[:, None, :], axis=2)  # (N, K, J)

    diff = raw[:, :, None, :] - label_params[:, None, :, :]  # (N, K, J, P)
    huber = _huber(diff)
    mask4 = param_mask[:, None, :, :]  # (N, 1, J, P)
    count = mask4.sum(axis=3, keepdims=True).astype(np.float64)  # (N, 1, J, 1)
    huber_mean = np.where(
        count > 0, (huber * mask4).sum(axis=3, keepdims=True) / np.maximum(count, 1.0), 0.0
    )[..., 0]  # (N, K, J)
    predicted_family = probs.argmax(axis=2)  # (N, K)
    family_correct = predicted_family[:, :, None] == safe_families[:, None, :]

    cost = ce + config.param_weight * huber_mean * family_correct

    curve_aux = None
    target_aux = None
    curve_mean = None
    target_mean = None
    if config.curve_weight > 0.0 or (
        config.target_weight > 0.0 and batch.hit_mask is not None
    ):
        # Trajectory-level term (plan 5.14).  A coefficient error means very
        # different miss distances depending on the state, so also compare the
        # curves themselves at fixed forward distances; see ``curves.py``.
        y_pred, jac_pred = predicted_curve(predicted_family, raw)
        y_label, label_on_plane = label_curve(safe_families, label_params)
        curve_valid = (
            label_on_plane[:, None, :, :]
            & label_mask[:, None, :, None]
            & family_correct[:, :, :, None]
        )
        curve_resid = y_pred[:, :, None, :] - y_label[:, None, :, :]
        curve_huber = _huber(curve_resid, CURVE_HUBER_DELTA)
        curve_count = curve_valid.sum(axis=3)  # (N, K, J)
        curve_mean = np.where(
            curve_count > 0,
            (curve_huber * curve_valid).sum(axis=3)
            / np.maximum(curve_count, 1.0),
            0.0,
        )  # (N, K, J)
        if config.curve_weight > 0.0:
            curve_aux = (curve_resid, curve_valid, curve_count, jac_pred)

        if config.target_weight > 0.0 and batch.hit_mask is not None:
            # Enemy-region curve loss: weight only the fixed samples within
            # ``target_region_width`` of an enemy this label killed.  The
            # target is still the label's own curve, so a valid label always
            # has zero loss; this is what keeps the family head stable (the
            # earlier direct "curve(dx) == enemy_y" variant did not, because a
            # steep curve can hit an enemy at a slightly different x).
            hit_dx = np.asarray(batch.hit_dx, dtype=np.float64)
            hit_mask = np.asarray(batch.hit_mask, dtype=bool)
            distances = np.abs(
                CURVE_SAMPLES[None, None, :, None] - hit_dx[:, :, None, :]
            )
            near = (distances <= config.target_region_width) & hit_mask[
                :, :, None, :
            ]
            region = near.any(axis=3)  # (N, K, S)
            target_valid = curve_valid & region[:, None, :, :]
            target_count = target_valid.sum(axis=3)  # (N, heads, K)
            target_mean = np.where(
                target_count > 0,
                (curve_huber * target_valid).sum(axis=3)
                / np.maximum(target_count, 1.0),
                0.0,
            )
            target_aux = (
                curve_resid,
                target_valid,
                target_count,
                jac_pred,
                region,
            )
    valid = label_mask[:, None, :]  # (N, 1, J)
    cost = np.where(valid, cost, np.inf)
    chosen = cost.argmin(axis=1)  # (N, J)
    has_label = label_mask.any(axis=1)
    chosen = np.where(label_mask, chosen, 0)
    total_labels = max(int(label_mask.sum()), 1)

    selection = np.zeros((n, heads, label_count), dtype=np.float64)
    np.put_along_axis(selection, chosen[:, None, :], 1.0, axis=1)
    selection *= label_mask[:, None, :]

    per_label = np.take_along_axis(cost, chosen[:, None, :], axis=1)[:, 0, :]
    per_label = np.where(label_mask, per_label, 0.0)
    # Auxiliary terms do NOT participate in head selection: gating them on
    # ``family_correct`` makes heads with the wrong family look cheaper, which
    # used to collapse family accuracy as soon as the weight was meaningful.
    # Select with CE + parameter Huber, then add the auxiliary loss on the
    # selected head.
    aux_per_label = np.zeros_like(per_label)
    if curve_mean is not None and config.curve_weight > 0.0:
        aux_per_label += config.curve_weight * np.take_along_axis(
            curve_mean, chosen[:, None, :], axis=1
        )[:, 0, :]
    if target_mean is not None and config.target_weight > 0.0:
        aux_per_label += config.target_weight * np.take_along_axis(
            target_mean, chosen[:, None, :], axis=1
        )[:, 0, :]
    aux_per_label = np.where(label_mask, aux_per_label, 0.0)
    feature_loss = float((per_label + aux_per_label).sum()) / total_labels

    # --- logits gradient ---
    head_weight = selection.sum(axis=2)  # (N, K)
    d_logits = probs * head_weight[..., None]
    one_hot = np.zeros((n, heads, fam_count), dtype=np.float64)
    np.add.at(
        one_hot,
        (np.arange(n)[:, None, None], np.arange(heads)[None, :, None], safe_families[:, None, :]),
        selection * label_mask[:, None, :],
    )
    d_logits = (d_logits - one_hot) * config.family_weight / total_labels

    # --- parameter gradient (only where the family matches) ---
    d_huber = _huber_grad(diff)
    normalizer = np.maximum(count, 1.0)
    d_param = (
        d_huber
        * mask4
        / normalizer
        * family_correct[:, :, :, None]
    )
    d_param *= config.param_weight / total_labels
    d_param *= selection[:, :, :, None]
    d_raw = d_param.sum(axis=2)  # (N, K, P)

    if curve_aux is not None:
        curve_resid, curve_valid, curve_count, jac_pred = curve_aux
        d_curve = (
            _huber_grad(curve_resid, CURVE_HUBER_DELTA)
            * curve_valid
            / np.maximum(curve_count, 1.0)[..., None]
        )
        d_curve *= (
            config.curve_weight / total_labels
        ) * selection[:, :, :, None]
        d_curve_pred = d_curve.sum(axis=2)  # (N, K, S)
        d_raw = d_raw + np.einsum("nhs,nhsp->nhp", d_curve_pred, jac_pred)

    if target_aux is not None:
        target_resid, target_valid, target_count, target_jac, _region = (
            target_aux
        )
        d_target = (
            _huber_grad(target_resid, CURVE_HUBER_DELTA)
            * target_valid
            / np.maximum(target_count, 1)[..., None]
        )
        d_target *= (
            config.target_weight / total_labels
        ) * selection[:, :, :, None]
        d_target_pred = d_target.sum(axis=2)  # (N, K, S)
        d_raw = d_raw + np.einsum(
            "nhs,nhsp->nhp", d_target_pred, target_jac
        )

    grads: dict[str, np.ndarray] = {}
    grads["wf"] = cache["h2"].T @ d_logits.reshape(n, -1)
    grads["bf"] = d_logits.reshape(n, -1).sum(axis=0)
    grads["wp"] = cache["h2"].T @ d_raw.reshape(n, -1)
    grads["bp"] = d_raw.reshape(n, -1).sum(axis=0)

    d_h2 = d_logits.reshape(n, -1) @ params["wf"].T + d_raw.reshape(n, -1) @ params["wp"].T
    d_pre2 = d_h2 * (cache["pre2"] > 0.0)
    grads["w2"] = cache["h1"].T @ d_pre2
    grads["b2"] = d_pre2.sum(axis=0)
    d_h1 = d_pre2 @ params["w2"].T
    d_pre1 = d_h1 * (cache["pre1"] > 0.0)
    grads["w1"] = inputs.T @ d_pre1
    grads["b1"] = d_pre1.sum(axis=0)

    for name in ("w1", "w2", "wf", "wp"):
        grads[name] = grads[name] + config.weight_decay * params[name]

    chosen_family = np.take_along_axis(predicted_family, chosen, axis=1)
    correct_family = (chosen_family == safe_families) & label_mask
    used_per_state = (selection.sum(axis=2) > 0.5).sum(axis=1)
    stats = {
        "family_accuracy": float(correct_family.sum()) / total_labels,
        "head_usage": float(used_per_state.sum()) / max(int(has_label.sum()), 1),
    }
    if curve_aux is not None:
        chosen_curve = np.take_along_axis(
            curve_mean, chosen[:, None, :], axis=1
        )[:, 0, :]
        chosen_correct = (
            np.take_along_axis(family_correct, chosen[:, None, :], axis=1)[:, 0, :]
            & label_mask
        )
        stats["curve_mae"] = float((chosen_curve * chosen_correct).sum()) / max(
            float(chosen_correct.sum()), 1.0
        )
        covered = (curve_aux[2] > 0).any(axis=1)  # (N, J)
        stats["curve_coverage"] = float(
            (covered & label_mask).sum()
        ) / total_labels
    if target_aux is not None:
        target_resid, target_valid, _count, _jac, region = target_aux
        index = chosen[:, None, :, None]  # (N, 1, K, 1)
        selected_resid = np.take_along_axis(
            target_resid, index, axis=1
        )[:, 0]  # (N, K, S)
        selected_valid = np.take_along_axis(
            target_valid, index, axis=1
        )[:, 0]
        sample_total = max(float(selected_valid.sum()), 1.0)
        absolute = np.abs(selected_resid)
        stats["target_mae"] = float(
            (absolute * selected_valid).sum()
        ) / sample_total
        stats["target_hit_rate"] = float(
            ((absolute <= config.target_hit_radius) * selected_valid).sum()
        ) / sample_total
        stats["target_coverage"] = float(
            (region.any(axis=2) & label_mask).sum()
        ) / total_labels
    return feature_loss, grads, stats


class Adam:
    """Minimal Adam optimiser with decoupled-free L2 handled in the loss."""

    def __init__(self, params: dict[str, np.ndarray], lr: float = 1e-3, beta1: float = 0.9, beta2: float = 0.999, eps: float = 1e-8):
        self.lr = lr
        self.beta1 = beta1
        self.beta2 = beta2
        self.eps = eps
        self.m = {name: np.zeros_like(value) for name, value in params.items()}
        self.v = {name: np.zeros_like(value) for name, value in params.items()}
        self.step = 0

    def update(self, params: dict[str, np.ndarray], grads: dict[str, np.ndarray]) -> None:
        self.step += 1
        bias1 = 1.0 - self.beta1**self.step
        bias2 = 1.0 - self.beta2**self.step
        for name, grad in grads.items():
            self.m[name] = self.beta1 * self.m[name] + (1.0 - self.beta1) * grad
            self.v[name] = self.beta2 * self.v[name] + (1.0 - self.beta2) * grad**2
            m_hat = self.m[name] / bias1
            v_hat = self.v[name] / bias2
            params[name] -= self.lr * m_hat / (np.sqrt(v_hat) + self.eps)


@dataclass
class TrainHistory:
    epochs: list[dict] = field(default_factory=list)

    @property
    def last(self) -> dict:
        return self.epochs[-1] if self.epochs else {}


def _epoch_pass(
    params: dict[str, np.ndarray],
    batch: DatasetTensors,
    config: MLPConfig,
) -> tuple[float, dict[str, float]]:
    loss, _, stats = loss_and_grads(params, batch, config)
    return loss, stats


def fit(
    params: dict[str, np.ndarray],
    train: DatasetTensors,
    config: MLPConfig,
    *,
    val: DatasetTensors | None = None,
    epochs: int = 50,
    batch_size: int = 64,
    lr: float = 1e-3,
    seed: int | None = None,
    log: Callable[[dict], None] | None = None,
) -> TrainHistory:
    """Mini-batch Adam training; returns per-epoch loss and family accuracy."""
    rng = np.random.default_rng(config.seed if seed is None else seed)
    optimizer = Adam(params, lr=lr)
    history = TrainHistory()
    order = np.arange(train.size)
    for epoch in range(1, epochs + 1):
        rng.shuffle(order)
        total_loss = 0.0
        total_labels = 0
        correct = 0
        for start in range(0, train.size, batch_size):
            indices = order[start : start + batch_size]
            batch = train.subset(indices)
            loss, grads, stats = loss_and_grads(params, batch, config)
            optimizer.update(params, grads)
            labels = int(batch.label_mask.sum())
            total_loss += loss * max(labels, 1)
            total_labels += max(labels, 1)
            correct += int(round(stats["family_accuracy"] * max(labels, 1)))
        entry = {
            "epoch": epoch,
            "train_loss": total_loss / max(total_labels, 1),
            "train_family_accuracy": correct / max(total_labels, 1),
        }
        if val is not None and val.size:
            val_loss, val_stats = _epoch_pass(params, val, config)
            entry["val_loss"] = val_loss
            entry["val_family_accuracy"] = val_stats["family_accuracy"]
            if "curve_mae" in val_stats:
                entry["val_curve_mae"] = val_stats["curve_mae"]
        history.epochs.append(entry)
        if log is not None:
            log(entry)
    return history


# ---------------------------------------------------------------------------
# Model card and persistence


@dataclass(frozen=True)
class ModelCard:
    config: MLPConfig
    encoding: str
    families: tuple[str, ...]
    param_centers: tuple[tuple[float, ...], ...]
    param_half_ranges: tuple[tuple[float, ...], ...]
    created_at: str = ""

    @classmethod
    def from_config(cls, config: MLPConfig, *, created_at: str = "") -> "ModelCard":
        return cls(
            config=config,
            encoding="relative-32x32-v1",
            families=FAMILY_NAMES,
            param_centers=tuple(tuple(row) for row in PARAM_CENTERS),
            param_half_ranges=tuple(tuple(row) for row in PARAM_HALF_RANGES),
            created_at=created_at,
        )

    def to_dict(self) -> dict:
        return {
            "config": {
                "input_dim": self.config.input_dim,
                "hidden": self.config.hidden,
                "heads": self.config.heads,
                "families": self.config.families,
                "param_dim": self.config.param_dim,
                "family_weight": self.config.family_weight,
                "param_weight": self.config.param_weight,
                "curve_weight": self.config.curve_weight,
                "target_weight": self.config.target_weight,
                "target_region_width": self.config.target_region_width,
                "target_hit_radius": self.config.target_hit_radius,
                "weight_decay": self.config.weight_decay,
                "seed": self.config.seed,
            },
            "encoding": self.encoding,
            "families": list(self.families),
            "param_centers": [list(row) for row in self.param_centers],
            "param_half_ranges": [list(row) for row in self.param_half_ranges],
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "ModelCard":
        config = MLPConfig(**payload["config"])
        return cls(
            config=config,
            encoding=payload["encoding"],
            families=tuple(payload["families"]),
            param_centers=tuple(tuple(row) for row in payload["param_centers"]),
            param_half_ranges=tuple(tuple(row) for row in payload["param_half_ranges"]),
            created_at=payload.get("created_at", ""),
        )


def save_model(
    path: Path | str,
    params: dict[str, np.ndarray],
    card: ModelCard,
    *,
    extra: dict | None = None,
) -> None:
    """Write weights (``.npz``) and a JSON model card next to them."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {name: value.astype(np.float64) for name, value in params.items()}
    payload["card"] = np.array(json.dumps(card.to_dict(), sort_keys=True))
    if extra:
        payload["extra"] = np.array(json.dumps(extra, sort_keys=True))
    np.savez_compressed(path, **payload)


def load_model(path: Path | str) -> tuple[dict[str, np.ndarray], ModelCard]:
    with np.load(Path(path), allow_pickle=False) as archive:
        params = {
            name: archive[name].astype(np.float64)
            for name in ("w1", "b1", "w2", "b2", "wf", "bf", "wp", "bp")
        }
        card = ModelCard.from_dict(json.loads(str(archive["card"])))
    return params, card


# ---------------------------------------------------------------------------
# Decoding predictions into solver genomes


@dataclass(frozen=True)
class Suggestion:
    head: int
    family: str
    confidence: float
    genome: Genome


def decode_suggestions(
    family_probs: np.ndarray,
    normalized: np.ndarray,
    *,
    top_k: int | None = None,
) -> list[Suggestion]:
    """Turn one state's head outputs into repaired genomes.

    ``family_probs`` is ``(heads, families)``, ``normalized`` is
    ``(heads, param_dim)``.  Parameters are de-normalised with the *predicted*
    family's bounds and passed through :func:`gwbot.solver.families.repair`.
    """
    family_probs = np.asarray(family_probs, dtype=np.float64)
    normalized = np.asarray(normalized, dtype=np.float64)
    suggestions: list[Suggestion] = []
    for head in range(family_probs.shape[0]):
        family_index = int(family_probs[head].argmax())
        family_name = FAMILY_NAMES[family_index]
        bounds = _family_bounds(family_name)
        values = []
        for dim, (lo, hi) in enumerate(bounds):
            norm = float(np.clip(normalized[head, dim], -1.0, 1.0))
            value = PARAM_CENTERS[family_index, dim] + PARAM_HALF_RANGES[family_index, dim] * norm
            values.append(min(hi, max(lo, value)))
        genome = repair(
            Genome(
                Family(family_name),
                tuple(values),
                degree=len(values) if family_name == "poly" else 0,
            )
        )
        suggestions.append(
            Suggestion(
                head=head,
                family=family_name,
                confidence=float(family_probs[head, family_index]),
                genome=genome,
            )
        )
    suggestions.sort(key=lambda item: item.confidence, reverse=True)
    if top_k is not None:
        suggestions = suggestions[:top_k]
    return suggestions
