"""Turn JSONL records into padded training tensors.

The model is multimodal: each state carries up to ``max_labels`` GA solutions of
possibly different function families.  This loader keeps that structure instead
of collapsing it to one target:

* ``inputs``   (N, 1082) float32, the ``relative-32x32-v1`` vector;
* ``families`` (N, K) int64, family id per label, -1 for padding;
* ``params``   (N, K, 5) float32, family parameters padded to the longest
  family (polynomial degree 5), zeros when unused;
* ``param_mask`` (N, K, 5) bool, true for the dimensions the label trains.
  For sin/abs/exp that is the family's fixed arity; for poly it is all five
  dimensions, with the padded coefficients supervised toward zero because the
  decoder always emits degree 5;
* ``label_mask`` (N, K) bool, true where a label exists;
* ``target_mask`` (N, 8) bool, copied out of the state encoding so the loss
  can ignore padded target slots.

The family order is the solver registry order (poly, sin, abs, exp).  The
mapping lives here and in the model card; do not reorder it after training.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .dataset import read_jsonl
from .encoding import INPUT_DIM, MAX_TARGETS, encode_record

FAMILY_NAMES = ("poly", "sin", "abs", "exp")
FAMILY_INDEX = {name: index for index, name in enumerate(FAMILY_NAMES)}
NUM_FAMILIES = len(FAMILY_NAMES)
MAX_PARAM_DIM = 5


@dataclass(frozen=True)
class DatasetTensors:
    inputs: np.ndarray
    target_mask: np.ndarray
    families: np.ndarray
    params: np.ndarray
    param_mask: np.ndarray
    label_mask: np.ndarray
    state_ids: tuple[str, ...]
    # Target-point supervision: the (dx, dy) of the enemies each label killed,
    # up to ``MAX_TARGETS`` per label.  ``hit_mask`` is false for padding.
    # Optional so hand-built test batches keep working.
    hit_dx: np.ndarray | None = None
    hit_dy: np.ndarray | None = None
    hit_mask: np.ndarray | None = None

    def subset(self, indices) -> "DatasetTensors":
        indices = np.asarray(indices)
        return DatasetTensors(
            inputs=self.inputs[indices],
            target_mask=self.target_mask[indices],
            families=self.families[indices],
            params=self.params[indices],
            param_mask=self.param_mask[indices],
            label_mask=self.label_mask[indices],
            state_ids=tuple(self.state_ids[i] for i in indices),
            hit_dx=None if self.hit_dx is None else self.hit_dx[indices],
            hit_dy=None if self.hit_dy is None else self.hit_dy[indices],
            hit_mask=None if self.hit_mask is None else self.hit_mask[indices],
        )

    @property
    def size(self) -> int:
        return int(self.inputs.shape[0])


def records_to_tensors(
    records: list[dict], *, max_labels: int = 5
) -> DatasetTensors:
    """Stack records, padding labels to ``max_labels``."""
    if max_labels < 1:
        raise ValueError("max_labels must be at least 1")
    count = len(records)
    inputs = np.zeros((count, INPUT_DIM), dtype=np.float32)
    target_mask = np.zeros((count, MAX_TARGETS), dtype=bool)
    families = np.full((count, max_labels), -1, dtype=np.int64)
    params = np.zeros((count, max_labels, MAX_PARAM_DIM), dtype=np.float32)
    param_mask = np.zeros((count, max_labels, MAX_PARAM_DIM), dtype=bool)
    label_mask = np.zeros((count, max_labels), dtype=bool)
    hit_dx = np.zeros((count, max_labels, MAX_TARGETS), dtype=np.float32)
    hit_dy = np.zeros((count, max_labels, MAX_TARGETS), dtype=np.float32)
    hit_mask = np.zeros((count, max_labels, MAX_TARGETS), dtype=bool)

    for row, record in enumerate(records):
        features = encode_record(record)
        inputs[row] = features.vector
        target_mask[row] = features.target_mask
        labels = record.get("labels", [])
        if len(labels) > max_labels:
            raise ValueError(
                f"{record.get('state_id')}: {len(labels)} labels > max_labels={max_labels}"
            )
        for column, label in enumerate(labels):
            family = FAMILY_INDEX.get(label["family"])
            if family is None:
                raise ValueError(
                    f"{record.get('state_id')}: unknown family {label['family']!r}"
                )
            values = np.asarray(label["params"], dtype=np.float32)
            if values.size > MAX_PARAM_DIM:
                raise ValueError(
                    f"{record.get('state_id')}: {values.size} params > {MAX_PARAM_DIM}"
                )
            families[row, column] = family
            params[row, column, : values.size] = values
            # Polynomial degree is part of the action but is not predicted by
            # this first version; the decoder always uses degree 5.  Train the
            # padded coefficients toward zero so the output degree matches the
            # label instead of leaving those dims unsupervised.
            if label["family"] == "poly":
                param_mask[row, column, :] = True
            else:
                param_mask[row, column, : values.size] = True
            label_mask[row, column] = True

            # Target-point loss: record where this label actually killed an
            # enemy, in shooter-forward world units.
            targets = record.get("targets", [])
            hits = list(label.get("hit_set", []))[:MAX_TARGETS]
            for slot, target_index in enumerate(hits):
                if not 0 <= target_index < len(targets):
                    continue
                target = targets[target_index]
                if not target.get("alive", True):
                    continue
                if int(target.get("team", 1)) != 1:
                    continue
                hit_dx[row, column, slot] = float(target["dx"])
                hit_dy[row, column, slot] = float(target["dy"])
                hit_mask[row, column, slot] = True

    return DatasetTensors(
        inputs=inputs,
        target_mask=target_mask,
        families=families,
        params=params,
        param_mask=param_mask,
        label_mask=label_mask,
        state_ids=tuple(record.get("state_id", "?") for record in records),
        hit_dx=hit_dx,
        hit_dy=hit_dy,
        hit_mask=hit_mask,
    )


def load_split(
    data: Path | str,
    split: str,
    *,
    limit: int | None = None,
    max_labels: int = 5,
) -> DatasetTensors:
    """Read one split directory and build tensors (first ``limit`` records)."""
    return load_split_many(
        data, split, limit=limit, max_labels=max_labels
    )


def load_split_many(
    data: Path | str,
    split: str,
    *,
    extra: tuple[Path | str, ...] = (),
    limit: int | None = None,
    max_labels: int = 5,
) -> DatasetTensors:
    """Read ``data/split`` plus every ``extra/split`` directory.

    DAgger records live in a separate dataset directory; training on the
    original set plus those records should not require copying JSONL files.
    Duplicate state ids across directories are the caller's responsibility.
    """
    directories = [Path(data)] + [Path(item) for item in extra]
    records: list[dict] = []
    for directory in directories:
        split_dir = directory / split
        records.extend(
            record
            for path in sorted(split_dir.glob("*.jsonl"))
            for record in read_jsonl(path)
        )
    if limit is not None:
        records = records[:limit]
    return records_to_tensors(records, max_labels=max_labels)
