"""Function-family genetic solver (GA) for Graphwar.

Public entry points:

    from gwbot.solver import solve_shots, SolveConfig

``solve_shots`` is the game-facing facade: target subsets, per-subset GA runs,
a shared candidate pool, exact verification and hard-constraint filtering.

``ToyEvaluator`` is a development stand-in.  For decisions on the real game use
``GameEvaluator`` with a :class:`gwbot.sim.ShotContext`; it replays the shot on
the calibrated model.
"""

from .families import Family, Genome, repair
from .game_evaluator import GameEvaluator, GameScoreConfig
from .ga import (
    FAMILIES,
    LEGACY_FAMILIES,
    GAConfig,
    GAResult,
    GeneticSolver,
    generate_ga,
)
from .legality import (
    ExpressionError,
    compile_expression,
    evaluate_safely,
    expression_problems,
    genome_problems,
    trajectory_problems,
)
from .objective import Evaluation, Evaluator, Obstacle, Target, ToyEvaluator
from .path import PathGenome, path_candidates
from .pool import CandidatePool, PoolCandidate
from .refine import coordinate_refine, target_repairs
from .seeds import (
    algebraic_seeds,
    poly_through,
    random_seed,
    ripple_seeds,
    subset_seeds,
    terrain_clearance_seeds,
)
from .solve import (
    SolutionCandidate,
    SolutionSet,
    SolveConfig,
    SubsetRunStats,
    solve_shots,
)
from .subsets import TargetSubset, enemy_subsets
from .terrain_shot import (
    OUR_SHOOTER_KEY,
    LaneBaseline,
    TerrainCandidate,
    TerrainConfig,
    TerrainEvaluator,
    TerrainRunStats,
    TerrainSolution,
    TerrainTarget,
    TerrainValue,
    solve_terrain_shots,
    terrain_seeds,
    terrain_targets,
    terrain_value,
)

__all__ = [
    "FAMILIES",
    "LEGACY_FAMILIES",
    "CandidatePool",
    "Evaluation",
    "Evaluator",
    "ExpressionError",
    "Family",
    "GAConfig",
    "GAResult",
    "GameEvaluator",
    "GameScoreConfig",
    "GeneticSolver",
    "Genome",
    "LaneBaseline",
    "OUR_SHOOTER_KEY",
    "Obstacle",
    "PathGenome",
    "PoolCandidate",
    "SolutionCandidate",
    "SolutionSet",
    "SolveConfig",
    "SubsetRunStats",
    "Target",
    "TargetSubset",
    "TerrainCandidate",
    "TerrainConfig",
    "TerrainEvaluator",
    "TerrainRunStats",
    "TerrainSolution",
    "TerrainTarget",
    "TerrainValue",
    "ToyEvaluator",
    "algebraic_seeds",
    "compile_expression",
    "enemy_subsets",
    "evaluate_safely",
    "expression_problems",
    "generate_ga",
    "genome_problems",
    "path_candidates",
    "poly_through",
    "random_seed",
    "repair",
    "ripple_seeds",
    "solve_shots",
    "solve_terrain_shots",
    "subset_seeds",
    "coordinate_refine",
    "target_repairs",
    "terrain_clearance_seeds",
    "terrain_seeds",
    "terrain_targets",
    "terrain_value",
    "trajectory_problems",
]
