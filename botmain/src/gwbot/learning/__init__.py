"""Supervised data for the MLP shot generator (plan 9.8 / 5.13).

Two layers:

* :mod:`gwbot.learning.encoding` turns a shooter-relative state into the
  ``relative-32x32-v1`` feature vector (8 targets x 6 features, a 32x32
  occupancy grid and 10 global features).
* :mod:`gwbot.learning.dataset` runs the GA on synthetic benchmark states and
  writes JSONL records with top-K labels, a manifest and a failed-state split.
* :mod:`gwbot.learning.tensors` and :mod:`gwbot.learning.mlp` turn those
  records into padded tensors and train the K-head WTA network.
* :mod:`gwbot.learning.curves` adds the optional curve-level auxiliary loss,
  which compares trajectories at fixed forward distances instead of
  coefficients.
* :mod:`gwbot.learning.evaluate` replays the network's suggestions on the
  exact simulator (top-1/top-K hit rate, friendly fire, latency).
"""

from .curves import (
    CURVE_HUBER_DELTA,
    CURVE_JAC_LIMIT,
    CURVE_PLANE_Y,
    CURVE_SAMPLES,
    CURVE_Y_LIMIT,
    label_curve,
    predicted_curve,
)
from .dataset import (
    DATASET_VERSION,
    DEFAULT_SEED_BASES,
    DatasetConfig,
    DatasetReport,
    SplitReport,
    dedupe_key,
    failure_record,
    generate_split,
    label_from_candidate,
    record_from_state,
    replay_label,
    split_seed,
    write_manifest,
)
from .quality import (
    RecordProblem,
    check_record,
    inspect_dataset,
    split_seed_set,
)
from .encoding import (
    CANVAS,
    GRID_SIZE,
    GRID_VERSION,
    GLOBAL_FEATURE_NAMES,
    INPUT_DIM,
    MAX_TARGETS,
    TARGET_FEATURE_NAMES,
    ORIGIN_PX,
    StateFeatures,
    context_from_record,
    encode_context,
    encode_record,
    occupancy_grid,
    relative_state,
)
from .evaluate import (
    ShotScore,
    StateScore,
    evaluate_record,
    evaluate_split,
    score_genome,
    summarize,
)
from .mlp import (
    MLPConfig,
    ModelCard,
    Suggestion,
    decode_suggestions,
    fit,
    init_params,
    load_model,
    loss_and_grads,
    predict,
    save_model,
)
from .tensors import (
    FAMILY_INDEX,
    FAMILY_NAMES,
    MAX_PARAM_DIM,
    NUM_FAMILIES,
    DatasetTensors,
    load_split,
    records_to_tensors,
)

__all__ = [
    "CANVAS",
    "CURVE_HUBER_DELTA",
    "CURVE_JAC_LIMIT",
    "CURVE_PLANE_Y",
    "CURVE_SAMPLES",
    "CURVE_Y_LIMIT",
    "DATASET_VERSION",
    "DEFAULT_SEED_BASES",
    "DatasetConfig",
    "DatasetReport",
    "DatasetTensors",
    "FAMILY_INDEX",
    "FAMILY_NAMES",
    "GRID_SIZE",
    "GRID_VERSION",
    "GLOBAL_FEATURE_NAMES",
    "INPUT_DIM",
    "MAX_PARAM_DIM",
    "MAX_TARGETS",
    "MLPConfig",
    "ModelCard",
    "NUM_FAMILIES",
    "ORIGIN_PX",
    "RecordProblem",
    "ShotScore",
    "SplitReport",
    "StateFeatures",
    "StateScore",
    "Suggestion",
    "TARGET_FEATURE_NAMES",
    "check_record",
    "context_from_record",
    "decode_suggestions",
    "dedupe_key",
    "encode_context",
    "encode_record",
    "evaluate_record",
    "evaluate_split",
    "failure_record",
    "fit",
    "generate_split",
    "init_params",
    "inspect_dataset",
    "label_curve",
    "label_from_candidate",
    "load_model",
    "load_split",
    "loss_and_grads",
    "occupancy_grid",
    "predict",
    "predicted_curve",
    "record_from_state",
    "records_to_tensors",
    "relative_state",
    "replay_label",
    "save_model",
    "score_genome",
    "split_seed",
    "split_seed_set",
    "summarize",
    "write_manifest",
]
