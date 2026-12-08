"""Fitness interface and a development-only evaluator.

The real project evaluates candidates with the calibrated simulator in
``gwbot.sim``.  That simulator does not exist yet, so ``ToyEvaluator`` provides
a small, deterministic stand-in for tests and for the GA demo.  It treats the
graph as a sampled curve and measures Euclidean distance to target circles.
It does not model penetration order, explosions, or terrain removal.  Do not
use its scores to choose a real shot.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, Sequence

import numpy as np

from .families import Genome


@dataclass(frozen=True)
class Target:
    dx: float
    dy: float
    radius: float = 0.45
    weight: float = 1.0
    friendly: bool = False


@dataclass(frozen=True)
class Obstacle:
    dx: float
    dy: float
    radius: float


@dataclass
class Evaluation:
    score: float
    hit_set: tuple[int, ...] = ()
    friendly_hits: int = 0
    obstacle_hits: int = 0
    out_of_bounds: float = 0.0
    finite: bool = True
    complexity: int = 0
    detail: dict[str, float] = field(default_factory=dict)


class Evaluator(Protocol):
    def evaluate(self, genome: Genome) -> Evaluation:
        ...


@dataclass(frozen=True)
class ToyConfig:
    # The projectile only travels forward from the shooter.  Sampling behind
    # the origin would penalize harmless parts of the drawn graph.
    x_min: float = 0.0
    x_max: float = 25.0
    samples: int = 1200
    max_abs_y: float = 20.0
    kill_value: float = 100.0
    multi_kill_bonus: float = 40.0
    friendly_penalty: float = 200.0
    obstacle_penalty: float = 60.0
    out_of_bounds_penalty: float = 80.0
    complexity_penalty: float = 0.5


class ToyEvaluator:
    """Sample a genome on a fixed x grid and score proximity to circles."""

    def __init__(
        self,
        targets: Sequence[Target],
        obstacles: Sequence[Obstacle] = (),
        config: ToyConfig | None = None,
    ) -> None:
        self.targets = tuple(targets)
        self.obstacles = tuple(obstacles)
        self.config = config or ToyConfig()
        self.xs = np.linspace(self.config.x_min, self.config.x_max, self.config.samples)

    def evaluate(self, genome: Genome) -> Evaluation:
        cfg = self.config
        ys = np.asarray(genome.evaluate(self.xs), dtype=float)

        finite_mask = np.isfinite(ys)
        in_bounds = finite_mask & (np.abs(ys) <= cfg.max_abs_y)
        out_of_bounds = 1.0 - float(in_bounds.mean())

        safe_ys = np.where(finite_mask, ys, np.inf)

        enemy_hits: list[int] = []
        friendly_hits = 0
        for index, target in enumerate(self.targets):
            distance = np.hypot(self.xs - target.dx, safe_ys - target.dy)
            if float(distance.min()) <= target.radius:
                if target.friendly:
                    friendly_hits += 1
                else:
                    enemy_hits.append(index)

        obstacle_hits = 0
        for obstacle in self.obstacles:
            distance = np.hypot(self.xs - obstacle.dx, safe_ys - obstacle.dy)
            if float(distance.min()) <= obstacle.radius:
                obstacle_hits += 1

        kill_value = sum(self.targets[i].weight for i in enemy_hits) * cfg.kill_value
        multi_bonus = cfg.multi_kill_bonus * max(0, len(enemy_hits) - 1)
        score = (
            kill_value
            + multi_bonus
            - cfg.friendly_penalty * friendly_hits
            - cfg.obstacle_penalty * obstacle_hits
            - cfg.out_of_bounds_penalty * out_of_bounds
            - cfg.complexity_penalty * genome.complexity
        )

        return Evaluation(
            score=float(score),
            hit_set=tuple(enemy_hits),
            friendly_hits=friendly_hits,
            obstacle_hits=obstacle_hits,
            out_of_bounds=out_of_bounds,
            finite=bool(finite_mask.all()),
            complexity=genome.complexity,
            detail={
                "kill_value": float(kill_value),
                "multi_bonus": float(multi_bonus),
                "out_of_bounds_penalty": float(cfg.out_of_bounds_penalty * out_of_bounds),
            },
        )
