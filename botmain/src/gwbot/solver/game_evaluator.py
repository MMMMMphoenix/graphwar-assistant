"""Fitness on top of the calibrated shot model.

``GameEvaluator`` bridges the solver's :class:`~gwbot.solver.objective.Evaluator`
protocol and :mod:`gwbot.sim`.  Positions are capture pixels; the context's
``origin_px`` must be the coordinate cross (world origin), and ``facing`` must
be +1 for the left team (shoots right) or -1 for the right team.

Unlike ``ToyEvaluator`` this model reproduces the game's start at the soldier
edge, forward-only traversal, terrain collision, and the strict 7 px hit test.
It still depends on perception for the target and obstacle coordinates and on
the calibration margin for the anti-aliased terrain edge, so its verdict is
only as good as the perceived state.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from gwbot.sim import ShotContext, Trajectory, simulate
from gwbot.sim.trajectory import obstacle_mask

from .families import Genome
from .objective import Evaluation, Target


@dataclass(frozen=True)
class GameScoreConfig:
    kill_value: float = 100.0
    multi_kill_bonus: float = 40.0
    friendly_penalty: float = 200.0
    obstacle_penalty: float = 60.0
    complexity_penalty: float = 0.5
    # A shot always ends at the plane border; this stays 0 unless a calibration
    # experiment says otherwise.
    out_of_bounds_penalty: float = 0.0
    # Small shaping term: subtract the closest approach to an enemy, in world
    # units.  A true hit is within 0.45 units, so this vanishes for hits.
    miss_penalty_per_unit: float = 1.0
    steep_penalty: float = 0.0


class GameEvaluator:
    """Evaluate a genome by replaying its shot on the calibrated model."""

    def __init__(
        self,
        context: ShotContext,
        config: GameScoreConfig | None = None,
        *,
        exact: bool = False,
        focus: frozenset[int] | None = None,
    ) -> None:
        self.context = context
        self.config = config or GameScoreConfig()
        self.exact = exact
        # Subset search: only these target indices (into context.targets) earn
        # kill value in this run.  Incidental hits outside the focus are left
        # for the final full-context evaluation and never penalized here.
        self.focus = frozenset(focus) if focus is not None else None
        self._mask = obstacle_mask(context)

    @property
    def targets(self) -> tuple[Target, ...]:
        """Targets in shooter-relative world units, for algebraic seeding."""
        rules = self.context.rules
        sx, sy = self.context.shooter_px
        indices = (
            range(len(self.context.targets))
            if self.focus is None
            else sorted(self.focus)
        )
        return tuple(
            Target(
                dx=self.context.facing
                * (self.context.targets[index].x - sx)
                / rules.px_per_unit,
                dy=(sy - self.context.targets[index].y) / rules.px_per_unit,
                radius=self.context.targets[index].radius_px / rules.px_per_unit,
                weight=self.context.targets[index].weight,
                friendly=self.context.targets[index].friendly,
            )
            for index in indices
        )

    def evaluate(self, genome: Genome) -> Evaluation:
        evaluation, _trajectory = self.evaluate_with_trajectory(genome)
        return evaluation

    def evaluate_with_trajectory(
        self, genome: Genome
    ) -> tuple[Evaluation, Trajectory]:
        """Evaluate once and return ``(Evaluation, Trajectory)``."""
        trajectory = simulate(
            genome.evaluate,
            self.context,
            exact=self.exact,
            mask=self._mask,
            scalar=genome.evaluate_scalar,
        )

        cfg = self.config
        enemy_hits: list[int] = []
        friendly_hits = 0
        for hit in trajectory.hits:
            target = self.context.targets[hit.target]
            if target.friendly:
                friendly_hits += 1
            elif self.focus is None or hit.target in self.focus:
                enemy_hits.append(hit.target)

        kill_value = sum(self.context.targets[i].weight for i in enemy_hits) * cfg.kill_value
        multi_bonus = cfg.multi_kill_bonus * max(0, len(enemy_hits) - 1)
        obstacle_hits = 1 if trajectory.stopped_by_obstacle else 0

        clearance_px = self._min_enemy_clearance(trajectory.points)
        clearance_units = clearance_px / self.context.rules.px_per_unit
        miss_penalty = cfg.miss_penalty_per_unit * clearance_units
        steep_penalty = cfg.steep_penalty if trajectory.steep else 0.0

        score = (
            kill_value
            + multi_bonus
            - cfg.friendly_penalty * friendly_hits
            - cfg.obstacle_penalty * obstacle_hits
            - cfg.out_of_bounds_penalty * (trajectory.stop_reason == "bounds")
            - miss_penalty
            - steep_penalty
            - cfg.complexity_penalty * genome.complexity
        )

        return (
            Evaluation(
                score=float(score),
                hit_set=tuple(enemy_hits),
                friendly_hits=friendly_hits,
                obstacle_hits=obstacle_hits,
                out_of_bounds=1.0 if trajectory.stop_reason == "bounds" else 0.0,
                finite=bool(trajectory.stop_reason != "nan"),
                complexity=genome.complexity,
                detail={
                    "kill_value": float(kill_value),
                    "multi_bonus": float(multi_bonus),
                    "miss_penalty": float(miss_penalty),
                    "clearance_px": float(clearance_px),
                    "stop_reason": trajectory.stop_reason,
                    "steps": float(trajectory.steps),
                    "steep": 1.0 if trajectory.steep else 0.0,
                    "start_angle": trajectory.start_angle,
                },
            ),
            trajectory,
        )

    def _min_enemy_clearance(self, points: np.ndarray) -> float:
        enemies = [
            target
            for index, target in enumerate(self.context.targets)
            if not target.friendly
            and (self.focus is None or index in self.focus)
        ]
        if not enemies or len(points) == 0:
            return 0.0
        best = math.inf
        for target in enemies:
            dx = points[:, 0] - target.x
            dy = points[:, 1] - target.y
            distance = float(np.sqrt(float(np.min(dx * dx + dy * dy))))
            best = min(best, distance)
        return 0.0 if math.isinf(best) else best

    def expression_for(self, genome: Genome) -> str:
        """The formula to type for this context's shooter."""
        return genome.expression_at(self.context.shooter_facing_x)
