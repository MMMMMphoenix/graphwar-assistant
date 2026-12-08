"""Candidate pool shared by the per-subset GA runs.

Each target subset is searched by its own GA run.  The runs return different
curves, and several of them are often the same shape found from different
seeds; feeding all of them to the exact verifier wastes time and makes the
MLP label set repetitive.  The pool keeps one candidate per expression and
one per trajectory shape, ranked by the evaluator's score.

Shape distance uses a fixed forward grid in shooter-relative world units.
The grid spans the whole 770 px plane (50 units) plus a margin, so a curve is
not treated as identical to another merely because both have not reached
their targets on a short grid.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np

from .families import Genome
from .objective import Evaluation

POOL_SHAPE_GRID = np.linspace(0.0, 55.0, 111)


@dataclass
class PoolCandidate:
    genome: Genome
    evaluation: Evaluation
    subset: tuple[int, ...] | None = None
    source: str = "ga"


class CandidatePool:
    """Top-K container with expression and trajectory-shape de-duplication."""

    def __init__(self, shape_tolerance: float = 1.0) -> None:
        self.shape_tolerance = shape_tolerance
        self._candidates: list[PoolCandidate] = []
        self._shapes: list[np.ndarray] = []

    def __len__(self) -> int:
        return len(self._candidates)

    def add(
        self,
        genome: Genome,
        evaluation: Evaluation,
        *,
        subset: tuple[int, ...] | None = None,
        source: str = "ga",
    ) -> None:
        candidate = PoolCandidate(genome, evaluation, subset, source)
        shape = self._shape(genome)

        for index, existing in enumerate(self._candidates):
            if existing.genome.key() == genome.key():
                if evaluation.score > existing.evaluation.score:
                    self._candidates[index] = candidate
                    self._shapes[index] = shape
                return
            if (
                self.shape_tolerance > 0.0
                and float(np.max(np.abs(shape - self._shapes[index])))
                < self.shape_tolerance
            ):
                # Same trajectory from a different genome: keep the better
                # score, but do not add a duplicate.
                if evaluation.score > existing.evaluation.score:
                    self._candidates[index] = candidate
                    self._shapes[index] = shape
                return

        self._candidates.append(candidate)
        self._shapes.append(shape)

    def extend(
        self,
        scored: Sequence[tuple[Genome, Evaluation]],
        *,
        subset: tuple[int, ...] | None = None,
        source: str = "ga",
    ) -> None:
        for genome, evaluation in scored:
            self.add(genome, evaluation, subset=subset, source=source)

    def top(self, count: int) -> list[PoolCandidate]:
        limit = max(0, count)
        if limit == 0 or not self._candidates:
            return []
        ranked = sorted(
            self._candidates,
            key=lambda candidate: (
                -candidate.evaluation.score,
                candidate.genome.expression(),
            ),
        )
        # Quality-Diversity selection: guarantee at least one top candidate
        # per distinct non-empty hit_set so multi-kill or alternative-target
        # trajectories are not crowded out by near-duplicate variants.
        selected: list[PoolCandidate] = []
        selected_ids: set[int] = set()
        seen_hit_sets: set[frozenset[int]] = set()
        for idx, candidate in enumerate(ranked):
            hits = candidate.evaluation.hit_set
            if hits and hits not in seen_hit_sets:
                seen_hit_sets.add(hits)
                selected.append(candidate)
                selected_ids.add(idx)
                if len(selected) >= limit:
                    return selected
        for idx, candidate in enumerate(ranked):
            if idx in selected_ids:
                continue
            selected.append(candidate)
            if len(selected) >= limit:
                break
        selected.sort(
            key=lambda candidate: (
                -candidate.evaluation.score,
                candidate.genome.expression(),
            )
        )
        return selected

    @staticmethod
    def _shape(genome: Genome) -> np.ndarray:
        shape = np.asarray(genome.evaluate(POOL_SHAPE_GRID), dtype=float)
        return np.nan_to_num(shape, nan=1e9, posinf=1e9, neginf=-1e9)
