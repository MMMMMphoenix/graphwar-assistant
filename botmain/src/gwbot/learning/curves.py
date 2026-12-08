"""Curve-level auxiliary targets for the MLP shot generator (plan 5.14).

The parameter regression loss compares coefficients in a normalised space, so
its error is not proportional to how far the drawn trajectory misses.  A small
error in the linear coefficient of a polynomial can move the curve by many
pixels at the enemy, while a large error in a high-order coefficient may barely
matter; two genomes can be close in parameter space and still miss, or far
apart and both hit.

This module maps a genome to the vertical offsets of its curve at a fixed set
of forward distances, so training can compare trajectories where it matters:
along the flight path and near the enemies.  ``Genome.evaluate`` is exact here
because the curve is shooter-relative and anchored at ``y(0) = 0``; the game's
vertical offset cancels additive constants, so no context is needed.

Gradients are analytic.  Samples where a label curve leaves the play area are
ignored, and predicted curves are clipped at a generous vertical limit so a
blown-up exponential cannot produce unbounded gradients.
"""

from __future__ import annotations

import numpy as np

from .param_stats import PARAM_CENTERS, PARAM_HALF_RANGES
from .tensors import FAMILY_INDEX

# Forward distances (shooter-relative world units).  Targets are usually 5-35
# units away, so the samples are denser there than at the edge of the plane.
CURVE_SAMPLES = np.array(
    (
        0.5,
        1.0,
        1.5,
        2.0,
        3.0,
        4.0,
        5.0,
        6.0,
        8.0,
        10.0,
        12.0,
        15.0,
        18.0,
        22.0,
        26.0,
        30.0,
        35.0,
        40.0,
    ),
    dtype=np.float64,
)
# The play area is 450 px high, i.e. about +-14.61 world units.
CURVE_PLANE_Y = 14.7
# Predicted curves beyond this height can never hit; clipping them keeps the
# exponential families from dominating the gradient.
CURVE_Y_LIMIT = 20.0
CURVE_HUBER_DELTA = 0.5
# High powers at large x have enormous d(y)/d(coeff).  Without a trust region
# those samples back-propagate million-scale gradients through the shared
# trunk and drown the family classifier, so the trajectory Jacobian is clipped
# per element.  This is a bounded surrogate for the exact derivative; the
# curve loss is still a genuine objective, it is just differentiated with a
# trust region around the current parameters.
CURVE_JAC_LIMIT = 50.0

_POLY = FAMILY_INDEX["poly"]
_SIN = FAMILY_INDEX["sin"]
_ABS = FAMILY_INDEX["abs"]
_EXP = FAMILY_INDEX["exp"]


def curve_at(
    family: int, params: np.ndarray, x
) -> tuple[np.ndarray, np.ndarray]:
    """Curve values and Jacobian at arbitrary forward distances ``x``.

    ``params`` has shape ``(..., param_dim)``; ``x`` is broadcastable against
    ``params.shape[:-1]``.  The return is ``broadcast_shape`` and
    ``broadcast_shape + (param_dim,)``.  Used by the target-point loss, where
    the sample positions are the enemies' forward distances rather than a
    fixed grid.
    """
    x = np.asarray(x, dtype=np.float64)
    shape = np.broadcast_shapes(params.shape[:-1], x.shape)
    y = np.zeros(shape, dtype=np.float64)
    jac = np.zeros(shape + (params.shape[-1],), dtype=np.float64)

    if family == _POLY:  # y = sum p_i x^(i+1)
        for dim in range(params.shape[-1]):
            power = np.broadcast_to(x ** (dim + 1), shape)
            y = y + np.broadcast_to(params[..., dim], shape) * power
            jac[..., dim] = power
        return y, jac

    if family == _SIN:  # y = a sin(b x + c) - a sin(c)
        a = np.broadcast_to(params[..., 0], shape)
        b = np.broadcast_to(params[..., 1], shape)
        c = np.broadcast_to(params[..., 2], shape)
        arg = b * x + c
        y = a * np.sin(arg) - a * np.sin(c)
        jac[..., 0] = np.sin(arg) - np.sin(c)
        jac[..., 1] = a * x * np.cos(arg)
        jac[..., 2] = a * np.cos(arg) - a * np.cos(c)
        return y, jac

    if family == _ABS:  # y = a |x - b| - a |b|
        a = np.broadcast_to(params[..., 0], shape)
        b = np.broadcast_to(params[..., 1], shape)
        delta = x - b
        abs_delta = np.abs(delta)
        y = a * abs_delta - a * np.abs(b)
        jac[..., 0] = abs_delta - np.abs(b)
        jac[..., 1] = -a * np.sign(delta) - a * np.sign(b)
        return y, jac

    if family != _EXP:
        raise ValueError(f"unknown family index {family}")

    a = np.broadcast_to(params[..., 0], shape)
    b = np.broadcast_to(params[..., 1], shape)
    c = np.broadcast_to(params[..., 2], shape)
    forward = np.exp(np.clip(b * (x - c), -50.0, 50.0))
    anchor = np.exp(np.clip(-b * c, -50.0, 50.0))
    y = a * forward - a * anchor
    jac[..., 0] = forward - anchor
    jac[..., 1] = a * (x - c) * forward + a * c * anchor
    jac[..., 2] = -a * b * forward + a * b * anchor
    return y, jac


def _family_curve(family: int, params: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Curve values and d(y)/d(params) for physical parameters.

    ``params`` has shape ``(..., param_dim)``; the return is ``(..., S)`` and
    ``(..., S, param_dim)``.  Only the dimensions of that family's arity are
    read.
    """
    x = CURVE_SAMPLES
    shape = params.shape[:-1]
    jac = np.zeros(shape + (x.size, params.shape[-1]), dtype=np.float64)

    if family == _POLY:  # y = sum p_i x^(i+1)
        y = np.zeros(shape + (x.size,), dtype=np.float64)
        for dim in range(params.shape[-1]):
            power = x ** (dim + 1)
            y = y + params[..., dim, None] * power
            jac[..., dim] = power
        return y, jac

    if family == _SIN:  # y = a sin(b x + c) - a sin(c)
        a = params[..., 0, None]
        b = params[..., 1, None]
        c = params[..., 2, None]
        arg = b * x + c
        sin_arg = np.sin(arg)
        cos_arg = np.cos(arg)
        y = a * sin_arg - a * np.sin(c)
        jac[..., 0] = sin_arg - np.sin(c)
        jac[..., 1] = a * x * cos_arg
        jac[..., 2] = a * cos_arg - a * np.cos(c)
        return y, jac

    if family == _ABS:  # y = a |x - b| - a |b|
        a = params[..., 0, None]
        b = params[..., 1, None]
        delta = x - b
        abs_delta = np.abs(delta)
        y = a * abs_delta - a * np.abs(b)
        jac[..., 0] = abs_delta - np.abs(b)
        jac[..., 1] = -a * np.sign(delta) - a * np.sign(b)
        return y, jac

    if family != _EXP:
        raise ValueError(f"unknown family index {family}")

    # y = a exp(b (x - c)) - a exp(-b c)
    a = params[..., 0, None]
    b = params[..., 1, None]
    c = params[..., 2, None]
    forward = np.exp(np.clip(b * (x - c), -50.0, 50.0))
    anchor = np.exp(np.clip(-b * c, -50.0, 50.0))
    y = a * forward - a * anchor
    jac[..., 0] = forward - anchor
    jac[..., 1] = a * (x - c) * forward + a * c * anchor
    jac[..., 2] = -a * b * forward + a * b * anchor
    return y, jac


def _denormalize(
    family: int, normalized: np.ndarray, *, clip: bool = True
) -> tuple[np.ndarray, np.ndarray]:
    """Map network-space parameters to physical ones and d(param)/d(raw).

    For predictions clipping matches :func:`decode_suggestions`: outputs
    outside the trained range decode to the edge, so the curve derivative is
    zero there too.  Labels are *not* clipped: the target must be the curve
    the GA actually produced, even when one coefficient is an outlier.
    """
    values = np.clip(normalized, -1.0, 1.0) if clip else normalized
    physical = PARAM_CENTERS[family] + PARAM_HALF_RANGES[family] * values
    slope = np.where(
        np.abs(normalized) <= 1.0, PARAM_HALF_RANGES[family], 0.0
    )
    return physical, slope


def predicted_curve_at(
    families: np.ndarray, raw: np.ndarray, xs: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Predicted curve at per-state sample positions.

    ``families`` is ``(N, heads)`` and ``raw`` is ``(N, heads, param_dim)``.
    ``xs`` is ``(N, ...)`` and broadcasts over heads.  The return is
    ``(N, heads, ...)`` plus the Jacobian ``(N, heads, ..., param_dim)``,
    already including the de-normalisation slope and the same clipping and
    trust region as :func:`predicted_curve`.
    """
    families = np.asarray(families, dtype=np.int64)
    raw = np.asarray(raw, dtype=np.float64)
    xs = np.asarray(xs, dtype=np.float64)
    if families.ndim != 2 or raw.ndim != 3:
        raise ValueError("families must be (N, heads) and raw (N, heads, P)")
    n, heads = families.shape
    if xs.ndim < 1 or xs.shape[0] != n:
        raise ValueError("xs must start with the batch dimension N")

    extra = xs.shape[1:]
    expand = (1,) * len(extra)  # sample axes between heads and params
    xs_b = xs.reshape((n,) + (1,) * (families.ndim - 1) + extra)
    values = np.zeros((n, heads) + extra, dtype=np.float64)
    jacobians = np.zeros(
        (n, heads) + extra + (raw.shape[-1],), dtype=np.float64
    )
    slope_shape = (n, heads) + (1,) * len(extra) + (raw.shape[-1],)
    mask_shape = (n, heads) + (1,) * len(extra)

    for family in np.unique(families):
        if family < 0:
            continue
        physical, slope = _denormalize(int(family), raw)
        params_b = physical.reshape((n, heads) + expand + (raw.shape[-1],))
        y, jac = curve_at(int(family), params_b, xs_b)
        inside = np.abs(y) <= CURVE_Y_LIMIT
        y = np.clip(y, -CURVE_Y_LIMIT, CURVE_Y_LIMIT)
        jac = jac * inside[..., None] * slope.reshape(slope_shape)
        jac = np.clip(jac, -CURVE_JAC_LIMIT, CURVE_JAC_LIMIT)
        mask = (families == family).reshape(mask_shape)
        values += y * mask
        jacobians += jac * mask[..., None]
    return values, jacobians


def predicted_curve(
    families: np.ndarray, raw: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Curve of the per-head predicted family.

    ``families`` is ``(...,)`` and ``raw`` is ``(..., param_dim)`` in network
    space.  Returns ``(y, dy/draw)`` with shapes ``(..., S)`` and
    ``(..., S, param_dim)``; the Jacobian already includes the de-normalisation
    slope, so it can be chained directly into the network gradient.
    """
    families = np.asarray(families, dtype=np.int64)
    raw = np.asarray(raw, dtype=np.float64)
    shape = families.shape
    values = np.zeros(shape + (CURVE_SAMPLES.size,), dtype=np.float64)
    jacobians = np.zeros(
        shape + (CURVE_SAMPLES.size, raw.shape[-1]), dtype=np.float64
    )
    # Only the families actually predicted by some head are evaluated; a
    # five-head model usually spans two or three families, not all four.
    for family in np.unique(families):
        if family < 0:  # padding
            continue
        physical, slope = _denormalize(int(family), raw)
        y, jac = _family_curve(int(family), physical)
        inside = np.abs(y) <= CURVE_Y_LIMIT
        y = np.clip(y, -CURVE_Y_LIMIT, CURVE_Y_LIMIT)
        jac = jac * inside[..., None] * slope[..., None, :]
        jac = np.clip(jac, -CURVE_JAC_LIMIT, CURVE_JAC_LIMIT)
        mask = (families == family)[..., None]
        values += y * mask
        jacobians += jac * mask[..., None]
    return values, jacobians


def label_curve(
    families: np.ndarray, normalized: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Curve and on-plane mask of label genomes (already normalised).

    Returns ``(y, valid)`` with shape ``(..., S)``.  A sample is invalid when
    the label curve has left the play area there; supervising a prediction
    against an off-screen point says nothing about the drawn shot.
    """
    families = np.asarray(families, dtype=np.int64)
    normalized = np.asarray(normalized, dtype=np.float64)
    y = np.zeros(families.shape + (CURVE_SAMPLES.size,), dtype=np.float64)
    for family in np.unique(families):
        if family < 0:  # padding
            continue
        physical, _ = _denormalize(int(family), normalized, clip=False)
        curve, _ = _family_curve(int(family), physical)
        y += curve * (families == family)[..., None]
    return y, np.abs(y) <= CURVE_PLANE_Y
