"""Unit tests for the function-family genetic solver.

These tests use ``ToyEvaluator`` (a sampled-curve stand-in) and a fixed numpy
grid.  They prove that the representation, repair, and search loop behave
consistently; they say nothing about real Graphwar trajectories.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from gwbot.solver import (
    Family,
    GAConfig,
    GeneticSolver,
    Genome,
    Obstacle,
    Target,
    ToyEvaluator,
    algebraic_seeds,
    generate_ga,
    repair,
)


def make_solver(evaluator: ToyEvaluator, **overrides) -> GeneticSolver:
    values = dict(
        population_size=40,
        generations=25,
        time_budget_s=None,
        max_evaluations=2000,
        top_k=5,
        seed=3,
    )
    values.update(overrides)
    config = GAConfig(**values)
    return GeneticSolver(evaluator, config=config, seeds=algebraic_seeds(evaluator.targets))


def test_every_family_passes_through_origin() -> None:
    genomes = [
        Genome(Family.POLY, (0.7, -0.02), 2),
        Genome(Family.SIN, (4.0, 0.9, 0.4)),
        Genome(Family.ABS, (-2.0, 3.0)),
        Genome(Family.EXP, (3.0, 0.2, 1.0)),
    ]
    for genome in genomes:
        value = float(np.asarray(genome.evaluate(np.array([0.0])))[0])
        assert value == pytest.approx(0.0, abs=1e-9), genome.expression()


def test_algebraic_seeds_include_exact_line() -> None:
    target = Target(dx=10.0, dy=4.0)
    seeds = algebraic_seeds([target])
    evaluator = ToyEvaluator([target])
    hits = [seed for seed in seeds if evaluator.evaluate(seed).hit_set == (0,)]
    assert hits, [seed.expression() for seed in seeds]
    assert any(seed.family is Family.POLY and seed.degree == 1 for seed in hits)


def test_ga_hits_a_simple_target() -> None:
    evaluator = ToyEvaluator([Target(dx=12.0, dy=6.0, radius=0.7)])
    result = make_solver(evaluator).run()

    assert result.best is not None
    assert result.best_eval is not None
    assert 0 in result.best_eval.hit_set
    assert result.best_eval.friendly_hits == 0
    assert result.best_eval.score > 0.0
    assert result.stop_reason == "generations"


def test_ga_is_deterministic_with_fixed_seed() -> None:
    evaluator = ToyEvaluator([Target(dx=10.0, dy=5.0, radius=0.6)])
    first = make_solver(evaluator, generations=8, max_evaluations=800).run()
    second = make_solver(evaluator, generations=8, max_evaluations=800).run()

    assert first.best is not None and second.best is not None
    assert first.best.key() == second.best.key()
    assert first.evaluations == second.evaluations
    assert first.history == second.history


def test_max_evaluations_is_respected() -> None:
    evaluator = ToyEvaluator([Target(dx=8.0, dy=3.0)])
    result = make_solver(
        evaluator,
        population_size=20,
        generations=50,
        max_evaluations=25,
    ).run()

    assert result.stop_reason == "max_evaluations"
    assert result.evaluations <= 25
    assert result.evaluations >= 20


def test_time_budget_stops_the_loop() -> None:
    evaluator = ToyEvaluator([Target(dx=9.0, dy=4.0)])
    result = make_solver(
        evaluator,
        population_size=20,
        generations=1000,
        max_evaluations=100000,
        time_budget_s=0.001,
    ).run()

    assert result.stop_reason == "time_budget"
    assert result.best is not None


def test_repair_clips_degrees_and_coefficients() -> None:
    broken = Genome(Family.POLY, tuple([50.0, math.nan, -99.0, 2.0, 3.0, 4.0, 5.0]), 99)
    fixed = repair(broken)

    assert fixed.family is Family.POLY
    assert fixed.degree == 5
    assert len(fixed.params) == 5
    assert all(math.isfinite(value) and abs(value) <= 8.0 for value in fixed.params)

    sin_fixed = repair(Genome(Family.SIN, (2.0, 0.0, 0.0)))
    assert abs(sin_fixed.params[1]) >= 0.01

    exp_fixed = repair(Genome(Family.EXP, (1.0, 0.0, 0.0)))
    assert abs(exp_fixed.params[1]) >= 0.01

    abs_fixed = repair(Genome(Family.ABS, (1.0, 2.0, 3.0)))
    assert len(abs_fixed.params) == 2


def test_obstacle_on_the_path_lowers_the_score() -> None:
    target = Target(dx=10.0, dy=5.0, radius=0.5)
    genome = Genome(Family.POLY, (0.5,), 1)

    clear = ToyEvaluator([target]).evaluate(genome)
    blocked = ToyEvaluator([target], [Obstacle(dx=5.0, dy=2.5, radius=0.8)]).evaluate(genome)

    assert clear.obstacle_hits == 0
    assert blocked.obstacle_hits == 1
    assert blocked.score < clear.score


def test_friendly_on_the_path_lowers_the_score() -> None:
    enemy = Target(dx=10.0, dy=5.0, radius=0.5)
    genome = Genome(Family.POLY, (0.5,), 1)

    clear = ToyEvaluator([enemy]).evaluate(genome)
    blocked = ToyEvaluator(
        [enemy, Target(dx=5.0, dy=2.5, radius=0.6, friendly=True)]
    ).evaluate(genome)

    assert clear.friendly_hits == 0
    assert blocked.friendly_hits == 1
    assert blocked.score < clear.score


def test_top_k_is_unique_and_sorted() -> None:
    evaluator = ToyEvaluator([Target(dx=11.0, dy=4.0, radius=0.6)])
    result = make_solver(evaluator, top_k=5).run()

    assert 1 <= len(result.top) <= 5
    expressions = [genome.expression() for genome, _ in result.top]
    assert len(expressions) == len(set(expressions))
    scores = [evaluation.score for _, evaluation in result.top]
    assert scores == sorted(scores, reverse=True)

    grid = np.linspace(0.0, 20.0, 41)
    shapes = [np.asarray(genome.evaluate(grid), dtype=float) for genome, _ in result.top]
    for index, left in enumerate(shapes):
        for right in shapes[index + 1:]:
            assert float(np.max(np.abs(left - right))) >= 1.0 - 1e-9


def test_solver_runs_without_seeds() -> None:
    evaluator = ToyEvaluator([Target(dx=7.0, dy=2.0)])
    config = GAConfig(
        population_size=20,
        generations=3,
        time_budget_s=None,
        max_evaluations=500,
        seed=5,
    )
    result = generate_ga(evaluator, config=config)

    assert result.best is not None
    assert result.evaluations >= config.population_size
    assert result.history


def test_invalid_config_is_rejected() -> None:
    with pytest.raises(ValueError):
        GAConfig(population_size=1).validate()
    with pytest.raises(ValueError):
        GAConfig(max_evaluations=10, population_size=20).validate()
    with pytest.raises(ValueError):
        GAConfig(mutation_rate=1.5).validate()
