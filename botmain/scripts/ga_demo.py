"""Run the genetic shot solver on a toy scenario and print the top candidates.

Usage examples (run from the botmain directory):

    py -3 scripts/ga_demo.py
    py -3 scripts/ga_demo.py --simple --seed 7 --top 8
    py -3 scripts/ga_demo.py --budget-ms 500 --generations 50

This demo uses ``ToyEvaluator``, a sampled-curve stand-in.  Its scores are not
calibrated against the real game; do not act on the printed expressions.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from gwbot.solver import (  # noqa: E402
    GAConfig,
    GeneticSolver,
    Obstacle,
    Target,
    ToyEvaluator,
    algebraic_seeds,
)


def simple_scenario() -> ToyEvaluator:
    return ToyEvaluator([Target(dx=12.0, dy=6.0, radius=0.7)])


def blocked_scenario() -> ToyEvaluator:
    # The straight line y = 2x / 3 passes through both the obstacle and the
    # target, so a clean hit needs a curved expression.
    return ToyEvaluator(
        targets=[Target(dx=12.0, dy=8.0, radius=0.7)],
        obstacles=[Obstacle(dx=6.0, dy=4.0, radius=1.0)],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--simple", action="store_true", help="use one unobstructed target")
    parser.add_argument("--budget-ms", type=int, default=2000, help="wall-clock budget in ms")
    parser.add_argument("--generations", type=int, default=30)
    parser.add_argument("--population", type=int, default=60)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--top", type=int, default=5)
    parser.add_argument("--no-time-limit", action="store_true")
    args = parser.parse_args()

    evaluator = simple_scenario() if args.simple else blocked_scenario()
    budget_s = None if args.no_time_limit else max(args.budget_ms, 1) / 1000.0
    config = GAConfig(
        population_size=args.population,
        generations=args.generations,
        time_budget_s=budget_s,
        top_k=args.top,
        seed=args.seed,
    )

    seeds = algebraic_seeds(evaluator.targets)
    solver = GeneticSolver(evaluator, config=config, seeds=seeds)
    result = solver.run()

    print(f"scenario         : {'simple' if args.simple else 'blocked'}")
    print(f"enemy targets    : {sum(not t.friendly for t in evaluator.targets)}")
    print(f"friendly targets : {sum(t.friendly for t in evaluator.targets)}")
    print(f"obstacles        : {len(evaluator.obstacles)}")
    print(f"algebraic seeds  : {len(seeds)}")
    print(f"stop reason      : {result.stop_reason}")
    print(f"generations      : {result.generations}")
    print(f"evaluations      : {result.evaluations}")
    print(f"elapsed          : {result.elapsed_s * 1000:.0f} ms")
    print()

    if not result.top:
        print("no candidates")
        return 1

    print(f"top {len(result.top)}:")
    for rank, (genome, evaluation) in enumerate(result.top, start=1):
        print(
            f"{rank:>2}. score={evaluation.score:8.2f} "
            f"family={genome.family.value:<4} degree={genome.degree} "
            f"hits={evaluation.hit_set} friendly={evaluation.friendly_hits} "
            f"obstacle={evaluation.obstacle_hits}"
        )
        print(f"    {genome.expression()}")

    best = result.best_eval
    assert best is not None
    print()
    print(f"best score       : {best.score:.2f}")
    print(f"best expression  : {result.best.expression() if result.best else '-'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
