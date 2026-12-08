"""A small genetic algorithm for Graphwar shot expressions.

The algorithm is evaluator-agnostic: it asks an ``Evaluator`` for a score and
keeps the search in shooter-relative function space.  The first version uses
tournament selection, elitism, family-aware crossover, coefficient/term/family
mutation, and an anytime loop bounded by generations, evaluations, or wall
clock time.

Typical use:

    solver = GeneticSolver(evaluator, GAConfig(time_budget_s=2.0))
    result = solver.run()
    print(result.best.expression(), result.best_eval.score)
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Sequence

import numpy as np

from .families import (
    MAX_POLY_DEGREE,
    MIN_POLY_DEGREE,
    Family,
    Genome,
    bounds,
    random_genome,
    repair,
)
from .objective import Evaluation, Evaluator

# Families the GA searches by default.  RIPPLE is a polynomial trend with a
# small sine riding on it; it only helps when its seeds are close, so it sits
# last in the random draw and in the family-mutation roulette.
FAMILIES: tuple[Family, ...] = (
    Family.POLY,
    Family.SIN,
    Family.ABS,
    Family.EXP,
    Family.RIPPLE,
)
# The four families the MLP was trained on.  Label generation and any model
# with the existing four-head layout must keep using this set: the MLP output
# layout is fixed by the model card, not by whatever the GA can now search.
LEGACY_FAMILIES: tuple[Family, ...] = (
    Family.POLY,
    Family.SIN,
    Family.ABS,
    Family.EXP,
)
SHAPE_GRID = np.linspace(0.0, 20.0, 41)


@dataclass(frozen=True)
class GAConfig:
    population_size: int = 60
    generations: int = 30
    elite_fraction: float = 0.05
    tournament_size: int = 3
    crossover_rate: float = 0.7
    mutation_rate: float = 0.35
    family_mutation_rate: float = 0.04
    degree_mutation_rate: float = 0.12
    time_budget_s: float | None = 2.0
    max_evaluations: int = 4000
    top_k: int = 5
    shape_tolerance: float = 1.0
    seed: int = 0

    def validate(self) -> None:
        if self.population_size < 2:
            raise ValueError("population_size must be at least 2")
        if self.generations < 1:
            raise ValueError("generations must be at least 1")
        if not 0.0 <= self.elite_fraction < 1.0:
            raise ValueError("elite_fraction must be in [0, 1)")
        if self.tournament_size < 2:
            raise ValueError("tournament_size must be at least 2")
        if self.max_evaluations < self.population_size:
            raise ValueError("max_evaluations must cover one population")
        if self.top_k < 1:
            raise ValueError("top_k must be at least 1")
        if self.shape_tolerance < 0:
            raise ValueError("shape_tolerance must be non-negative")
        for name in ("crossover_rate", "mutation_rate", "family_mutation_rate", "degree_mutation_rate"):
            value = getattr(self, name)
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be in [0, 1]")
        if self.time_budget_s is not None and self.time_budget_s <= 0:
            raise ValueError("time_budget_s must be positive or None")


@dataclass
class GAResult:
    best: Genome | None
    best_eval: Evaluation | None
    top: list[tuple[Genome, Evaluation]] = field(default_factory=list)
    history: list[float] = field(default_factory=list)
    generations: int = 0
    evaluations: int = 0
    elapsed_s: float = 0.0
    stop_reason: str = ""


class GeneticSolver:
    def __init__(
        self,
        evaluator: Evaluator,
        config: GAConfig | None = None,
        seeds: Sequence[Genome] = (),
        families: Sequence[Family] = FAMILIES,
    ) -> None:
        self.config = config or GAConfig()
        self.config.validate()
        self.evaluator = evaluator
        self.seeds = [repair(seed) for seed in seeds]
        self.families = tuple(families)
        if not self.families:
            raise ValueError("at least one family is required")
        self.rng = np.random.default_rng(self.config.seed)
        self._cache: dict[tuple, Evaluation] = {}
        self._archive: dict[tuple, tuple[Genome, Evaluation]] = {}
        self._evaluations = 0

    def evaluate(self, genome: Genome) -> Evaluation:
        key = genome.key()
        if key not in self._cache:
            self._cache[key] = self.evaluator.evaluate(genome)
            self._evaluations += 1
        evaluation = self._cache[key]
        self._archive.setdefault(key, (genome, evaluation))
        return evaluation

    def run(self) -> GAResult:
        cfg = self.config
        start = time.perf_counter()
        self._cache = {}
        self._archive = {}
        self._evaluations = 0
        self.rng = np.random.default_rng(cfg.seed)

        population = self._initial_population()
        scored: list[tuple[Genome, Evaluation]] = []
        history: list[float] = []
        generations = 0
        stop_reason = "generations"
        best_score = -math.inf
        stall = 0

        # Evaluate at least one candidate, then honor the anytime budget even
        # during initialization.  Expensive evaluators may need many times the
        # nominal budget for a full population.
        for genome in population:
            scored.append((genome, self.evaluate(genome)))
            if self._out_of_time(start):
                stop_reason = "time_budget"
                break

        for generation in range(cfg.generations):
            if self._out_of_time(start):
                stop_reason = "time_budget"
                break
            if self._evaluations >= cfg.max_evaluations:
                stop_reason = "max_evaluations"
                break

            scored.sort(key=lambda item: item[1].score, reverse=True)
            history.append(scored[0][1].score)
            if scored[0][1].score > best_score + 1e-9:
                best_score = scored[0][1].score
                stall = 0
            else:
                stall += 1

            elite_count = max(1, int(round(cfg.population_size * cfg.elite_fraction)))
            elite_count = min(elite_count, cfg.population_size - 1)
            elites = scored[:elite_count]
            children: list[Genome] = []
            target_count = cfg.population_size - elite_count
            family_rate = self._family_rate(stall)

            while len(children) < target_count:
                if self._out_of_time(start):
                    stop_reason = "time_budget"
                    break
                if self._evaluations + len(children) >= cfg.max_evaluations:
                    stop_reason = "max_evaluations"
                    break
                first = self._tournament(scored)
                second = self._tournament(scored)
                child = self._crossover(first, second)
                if self.rng.random() < cfg.mutation_rate:
                    child = self._mutate(child, family_rate)
                children.append(repair(child))

            if not children:
                break

            next_generation = [genome for genome, _ in elites] + children
            while len(next_generation) < cfg.population_size:
                next_generation.append(elites[0][0])
            scored = [(genome, self.evaluate(genome)) for genome in next_generation]
            generations = generation + 1

            if stop_reason != "generations":
                break

        elapsed = time.perf_counter() - start
        # Keep the best-ever archive, not just the final generation.  A good
        # seed can be displaced by crossover and must still be reported.
        top = self._top(list(self._archive.values()), cfg.top_k)
        best, best_eval = top[0] if top else (None, None)
        return GAResult(
            best=best,
            best_eval=best_eval,
            top=top,
            history=history,
            generations=generations,
            evaluations=self._evaluations,
            elapsed_s=elapsed,
            stop_reason=stop_reason,
        )

    def _initial_population(self) -> list[Genome]:
        population: list[Genome] = []
        seen: set[tuple] = set()

        # Preserve high-priority deterministic seeds (e.g. MLP proposals,
        # straight-line / poly_through seeds) in order first so they are never
        # randomly shuffled out when seed count exceeds population_size.
        priority_cap = max(1, (self.config.population_size * 2) // 3)
        priority = list(self.seeds[:priority_cap])
        overflow = list(self.seeds[priority_cap:])
        if overflow:
            self.rng.shuffle(overflow)
        for genome in priority + overflow:
            if genome.key() not in seen:
                population.append(genome)
                seen.add(genome.key())
            if len(population) >= self.config.population_size:
                break

        attempts = 0
        limit = self.config.population_size * 50
        while len(population) < self.config.population_size and attempts < limit:
            family = self.families[int(self.rng.integers(0, len(self.families)))]
            genome = repair(random_genome(family, self.rng))
            attempts += 1
            if genome.key() in seen:
                continue
            population.append(genome)
            seen.add(genome.key())

        while len(population) < self.config.population_size:
            family = self.families[int(self.rng.integers(0, len(self.families)))]
            population.append(repair(random_genome(family, self.rng)))

        return population[: self.config.population_size]

    def _out_of_time(self, start: float) -> bool:
        budget = self.config.time_budget_s
        return budget is not None and (time.perf_counter() - start) >= budget

    def _family_rate(self, stall: int) -> float:
        if stall < 4:
            return self.config.family_mutation_rate
        return min(0.25, self.config.family_mutation_rate * (1.0 + 0.5 * (stall - 3)))

    def _tournament(self, scored: list[tuple[Genome, Evaluation]]) -> Genome:
        size = min(self.config.tournament_size, len(scored))
        indices = self.rng.integers(0, len(scored), size=size)
        candidates = [scored[int(i)] for i in indices]
        return max(candidates, key=lambda item: item[1].score)[0]

    def _crossover(self, first: Genome, second: Genome) -> Genome:
        if self.rng.random() >= self.config.crossover_rate or first.family is not second.family:
            return first if self.rng.random() < 0.5 else second

        if first.family is Family.POLY:
            degree = int(first.degree if self.rng.random() < 0.5 else second.degree)
            degree = int(np.clip(degree, MIN_POLY_DEGREE, MAX_POLY_DEGREE))
            params: list[float] = []
            for index in range(degree):
                left = first.params[index] if index < len(first.params) else 0.0
                right = second.params[index] if index < len(second.params) else 0.0
                draw = self.rng.random()
                if draw < 0.4:
                    params.append(left)
                elif draw < 0.8:
                    params.append(right)
                else:
                    params.append(0.5 * (left + right))
            return repair(Genome(Family.POLY, tuple(params), degree))

        params = tuple(
            left if self.rng.random() < 0.5 else right
            for left, right in zip(first.params, second.params)
        )
        return repair(Genome(first.family, params))

    def _mutate(self, genome: Genome, family_rate: float | None = None) -> Genome:
        rate = self.config.family_mutation_rate if family_rate is None else family_rate
        if self.rng.random() < rate:
            choices = [family for family in self.families if family is not genome.family]
            if not choices:
                choices = list(self.families)
            family = choices[int(self.rng.integers(0, len(choices)))]
            return repair(random_genome(family, self.rng))

        if genome.family is Family.POLY and self.rng.random() < self.config.degree_mutation_rate:
            delta = 1 if self.rng.random() < 0.5 else -1
            degree = int(np.clip(genome.degree + delta, MIN_POLY_DEGREE, MAX_POLY_DEGREE))
            params = list(genome.params[:degree])
            while len(params) < degree:
                params.append(float(self.rng.normal(0.0, 0.05)))
            genome = repair(Genome(Family.POLY, tuple(params), degree))

        param_bounds = bounds(genome)
        params = list(genome.params)
        mutated = [False] * len(params)
        for index, (value, (low, high)) in enumerate(zip(params, param_bounds)):
            if self.rng.random() < 0.5:
                sigma = 0.06 * (high - low)
                params[index] = value + float(self.rng.normal(0.0, sigma))
                mutated[index] = True
        if not any(mutated) and params:
            index = int(self.rng.integers(0, len(params)))
            low, high = param_bounds[index]
            params[index] += float(self.rng.normal(0.0, 0.06 * (high - low)))

        return repair(Genome(genome.family, tuple(params), genome.degree))

    def _top(self, scored: Sequence[tuple[Genome, Evaluation]], count: int) -> list[tuple[Genome, Evaluation]]:
        best_by_expression: dict[str, tuple[Genome, Evaluation]] = {}
        for genome, evaluation in scored:
            text = genome.expression()
            current = best_by_expression.get(text)
            if current is None or evaluation.score > current[1].score:
                best_by_expression[text] = (genome, evaluation)
        ranked = sorted(best_by_expression.values(), key=lambda item: item[1].score, reverse=True)
        tolerance = self.config.shape_tolerance
        if tolerance <= 0.0:
            return ranked[:count]

        # Greedy shape filter: keep the best-scoring curve, then reject curves
        # that stay within ``shape_tolerance`` of an already selected curve on
        # a fixed forward grid.  This keeps top-K useful as MLP labels instead
        # of returning five copies of the same arc.
        selected: list[tuple[Genome, Evaluation]] = []
        shapes: list[np.ndarray] = []
        for genome, evaluation in ranked:
            shape = np.asarray(genome.evaluate(SHAPE_GRID), dtype=float)
            shape = np.nan_to_num(shape, nan=1e9, posinf=1e9, neginf=-1e9)
            if any(float(np.max(np.abs(shape - other))) < tolerance for other in shapes):
                continue
            selected.append((genome, evaluation))
            shapes.append(shape)
            if len(selected) >= count:
                break
        return selected


def generate_ga(
    evaluator: Evaluator,
    config: GAConfig | None = None,
    seeds: Sequence[Genome] = (),
    families: Sequence[Family] = FAMILIES,
) -> GAResult:
    """One-shot convenience wrapper used by the future solver facade."""
    return GeneticSolver(evaluator, config=config, seeds=seeds, families=families).run()
