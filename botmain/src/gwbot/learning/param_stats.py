"""Data-driven parameter normalisation shared by the MLP and the curve loss.

Normalising by the legal bounds wastes precision: poly coefficients live in
about [-1.4, 1.4] but the repair bound is +-8, and a 7 px hit needs slope
accuracy far below one bound unit.  Centers are medians and half-ranges are the
90th percentile of the absolute deviation on the training split of
``mlp-dataset-v1``; outliers clip at decode.  These constants are part of the
model card and must not be recomputed per state.

Kept in its own module so ``mlp`` and ``curves`` can both import them without a
cycle; ``mlp`` re-exports the arrays for backward compatibility.
"""

from __future__ import annotations

import numpy as np

from .tensors import FAMILY_INDEX, MAX_PARAM_DIM, NUM_FAMILIES

_PARAM_STATS = {
    "poly": ((0.0, 0.0, 0.0, 0.0, 0.0), (1.4, 0.075, 0.05, 0.05, 0.05)),
    "sin": ((1.04, 0.40, 0.0), (8.77, 0.80, 0.35)),
    "exp": ((0.0, 0.10, 0.0), (6.90, 0.35, 0.50)),
    "abs": ((0.56, 5.68), (3.71, 6.11)),
}

PARAM_CENTERS = np.zeros((NUM_FAMILIES, MAX_PARAM_DIM), dtype=np.float64)
PARAM_HALF_RANGES = np.ones((NUM_FAMILIES, MAX_PARAM_DIM), dtype=np.float64)
for _name, _index in FAMILY_INDEX.items():
    _centers, _scales = _PARAM_STATS[_name]
    for _dim, _center in enumerate(_centers):
        PARAM_CENTERS[_index, _dim] = _center
        PARAM_HALF_RANGES[_index, _dim] = _scales[_dim]
