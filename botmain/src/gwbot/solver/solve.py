"""Anytime multi-subset solver facade.

This is the entry point the game-facing code should use.  It combines the
pieces that were previously assembled by hand in ``scripts/recommend.py``:

1. enumerate enemy target subsets (plan 5.6);
2. run one focused GA per subset with a share of the time budget (5.8);
3. pool the candidates and remove duplicate trajectory shapes;
4. re-evaluate the short list with the exact simulator on the full context;
5. apply the output hard constraints (legal text, finite, no teammate hit);
6. return the best verified candidates with their exact trajectories.

The search evaluator uses ``focus`` so a run aimed at a pair is not distracted
by an incidental third kill; the exact phase scores the whole context, so an
incidental extra kill still improves the final ranking.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from gwbot.sim import ShotContext, Trajectory
from gwbot.sim.trajectory import clearance_map, trajectory_safety_tier

from .families import Family, Genome
from .ga import FAMILIES, GAConfig, GeneticSolver
from .game_evaluator import GameEvaluator
from .legality import genome_problems, trajectory_problems
from .objective import Evaluation
from .path import path_candidates
from .pool import CandidatePool
from .refine import coordinate_refine, target_repairs
from .seeds import pair_arc_seeds, subset_seeds, terrain_clearance_seeds
from .subsets import TargetSubset, enemy_subsets

# Share of the search budget by subset size.  Singles are the reliability
# layer, pairs the main upside, triples are opportunistic.
_TIER_SHARE = {1: 0.5, 2: 0.35, 3: 0.15}
_MIN_SLICE_S = 0.06


@dataclass(frozen=True)
class SolveConfig:
    time_budget_s: float = 2.0
    generations: int = 30
    population_size: int = 60
    top_k: int = 5
    seed: int = 0
    max_subsets: int = 8
    max_size: int = 3
    pair_cap: int = 4
    triple_cap: int = 2
    exact_reserve_s: float = 0.25
    exact_candidates: int = 14
    max_evaluations: int = 4000
    target_repairs: int = 3
    refine_candidates: int = 4
    shape_tolerance: float = 1.0
    max_expression_chars: int = 240
    allow_friendly: bool = False
    # None means the default solver registry (which includes the composite
    # trend+ripple family).  MLP label generation passes LEGACY_FAMILIES so
    # the fixed four-head model layout keeps working.
    families: tuple[Family, ...] | None = None
    # Deterministic grid-DP polyline candidate (solver/path.py).  It is not
    # part of the GA; set False for a pure-GA ablation or a clean E1 comparison.
    use_path: bool = True
    # Extra initial genomes, e.g. the MLP's top proposals.  They are filtered
    # by the allowed families and seeded into every subset run.
    seeds: tuple[Genome, ...] = ()

    def validate(self) -> None:
        if self.time_budget_s <= 0:
            raise ValueError("time_budget_s must be positive")
        if self.generations < 1 or self.population_size < 2:
            raise ValueError("generations and population_size are too small")
        if self.top_k < 1:
            raise ValueError("top_k must be at least 1")
        if self.max_evaluations < self.population_size:
            raise ValueError(
                "max_evaluations must be at least population_size"
            )
        if self.target_repairs < 0:
            raise ValueError("target_repairs must be non-negative")
        if self.refine_candidates < 0:
            raise ValueError("refine_candidates must be non-negative")
        if self.max_subsets < 1:
            raise ValueError("max_subsets must be at least 1")
        if not 1 <= self.max_size <= 3:
            raise ValueError("max_size must be 1, 2 or 3")
        if self.families is not None and not self.families:
            raise ValueError("families must be non-empty when provided")


@dataclass(frozen=True)
class SubsetRunStats:
    subset: tuple[int, ...]
    kind: str
    generations: int
    evaluations: int
    elapsed_s: float
    stop_reason: str


@dataclass
class SolutionCandidate:
    genome: Genome
    evaluation: Evaluation
    trajectory: Trajectory
    subset: tuple[int, ...] | None
    expression: str
    problems: tuple[str, ...] = ()

    @property
    def legal(self) -> bool:
        return not self.problems


@dataclass
class SolutionSet:
    candidates: list[SolutionCandidate] = field(default_factory=list)
    runs: list[SubsetRunStats] = field(default_factory=list)
    elapsed_s: float = 0.0
    evaluations: int = 0
    generations: int = 0
    exact_checked: int = 0
    stop_reason: str = "generations"

    @property
    def best(self) -> SolutionCandidate | None:
        return self.candidates[0] if self.candidates else None


def _trim_to_budget(plan: list[TargetSubset], search_budget_s: float) -> list[TargetSubset]:
    """Drop low-priority subsets so every remaining run gets a usable slice.

    ``plan`` is ordered singles, pairs, triples, so truncation keeps the
    reliable single-target layer first.
    """
    available = max(1, int(search_budget_s / _MIN_SLICE_S))
    return plan[:available]


def _allocations(
    plan: list[TargetSubset], search_budget_s: float
) -> list[float]:
    counts: dict[int, int] = {}
    for subset in plan:
        counts[subset.size] = counts.get(subset.size, 0) + 1
    weight = sum(_TIER_SHARE[size] for size in counts)
    slices: list[float] = []
    for subset in plan:
        share = _TIER_SHARE[subset.size] / weight / counts[subset.size]
        slices.append(search_budget_s * share)
    return slices


def _combine_stop_reason(runs: list[SubsetRunStats]) -> str:
    if not runs:
        return "no_targets"
    reasons = {run.stop_reason for run in runs}
    if reasons == {"generations"}:
        return "generations"
    if "time_budget" in reasons:
        return "time_budget"
    if "max_evaluations" in reasons:
        return "max_evaluations"
    return ",".join(sorted(reasons))


def solve_shots(
    context: ShotContext, config: SolveConfig | None = None
) -> SolutionSet:
    """Search, verify, and return the best legal shots for ``context``."""
    cfg = config or SolveConfig()
    cfg.validate()
    start = time.perf_counter()

    plan = enemy_subsets(
        context,
        max_subsets=cfg.max_subsets,
        max_size=cfg.max_size,
        pair_cap=cfg.pair_cap,
        triple_cap=cfg.triple_cap,
    )
    if not plan:
        return SolutionSet(elapsed_s=time.perf_counter() - start, stop_reason="no_targets")

    # Deterministic insurance: a grid-DP polyline around the terrain, emitted
    # as abs() terms.  This is what makes "obvious" shots reliable even when
    # every seeded arc clips an obstacle.  It is skipped when the caller
    # restricts families (MLP label generation must stay in its four heads).
    path_genomes = (
        path_candidates(context)
        if cfg.use_path
        and (cfg.families is None or Family.PATH in cfg.families)
        else []
    )

    budget = cfg.time_budget_s
    reserve = min(cfg.exact_reserve_s, 0.4 * budget)
    search_budget = max(0.02, budget - reserve)
    plan = _trim_to_budget(plan, search_budget)
    slices = _allocations(plan, search_budget)

    allowed = frozenset(cfg.families or FAMILIES)
    pool = CandidatePool(shape_tolerance=cfg.shape_tolerance)
    runs: list[SubsetRunStats] = []
    for index, (subset, slice_s) in enumerate(zip(plan, slices)):
        evaluator = GameEvaluator(
            context, exact=False, focus=frozenset(subset.indices)
        )
        seeds = [
            genome
            for genome in (*cfg.seeds, *subset_seeds(evaluator.targets))
            if genome.family in allowed
        ]
        seeds += [
            genome
            for genome in terrain_clearance_seeds(evaluator.targets, context)
            if genome.family in allowed
        ]
        ga_config = GAConfig(
            population_size=cfg.population_size,
            generations=cfg.generations,
            time_budget_s=max(0.001, slice_s),
            top_k=cfg.top_k,
            max_evaluations=cfg.max_evaluations,
            shape_tolerance=cfg.shape_tolerance,
            seed=cfg.seed + 1009 * index,
        )
        result = GeneticSolver(
            evaluator,
            config=ga_config,
            seeds=seeds,
            families=cfg.families or FAMILIES,
        ).run()
        pool.extend(result.top, subset=subset.indices)
        runs.append(
            SubsetRunStats(
                subset=subset.indices,
                kind=subset.kind,
                generations=result.generations,
                evaluations=result.evaluations,
                elapsed_s=result.elapsed_s,
                stop_reason=result.stop_reason,
            )
        )

    exact = GameEvaluator(context, exact=True)
    verified: list[SolutionCandidate] = []
    entries: list[tuple[Genome, tuple[int, ...] | None]] = []
    seen_expressions: set[str] = set()
    for pooled in pool.top(cfg.exact_candidates):
        key = pooled.genome.expression()
        if key in seen_expressions:
            continue
        seen_expressions.add(key)
        entries.append((pooled.genome, pooled.subset))
        # Re-fit the family so it passes through the nearest unhit enemies.
        # This turns a near miss from a coarse GA coefficient into an exact
        # target hit; the exact check below is still the final arbiter.
        if cfg.target_repairs <= 0:
            continue
        for repaired in target_repairs(
            pooled.genome,
            exact.targets,
            max_targets=cfg.target_repairs,
        ):
            repair_key = repaired.expression()
            if repair_key in seen_expressions:
                continue
            seen_expressions.add(repair_key)
            entries.append((repaired, None))

    if cfg.refine_candidates > 0 and entries:
        fast = GameEvaluator(context, exact=False)
        for genome, _subset in list(entries[: cfg.refine_candidates]):
            refined = coordinate_refine(fast, genome, rounds=4)
            key = refined.expression()
            if key in seen_expressions:
                continue
            seen_expressions.add(key)
            entries.append((refined, None))

    for genome in path_genomes:
        path_key = genome.expression()
        if path_key in seen_expressions:
            continue
        seen_expressions.add(path_key)
        entries.append((genome, None))

    for genome, subset in entries:
        evaluation, trajectory = exact.evaluate_with_trajectory(genome)
        expression = genome.expression_at(context.shooter_facing_x)
        problems = genome_problems(
            genome,
            context,
            max_chars=cfg.max_expression_chars,
        )
        problems += trajectory_problems(
            trajectory,
            friendly_hits=evaluation.friendly_hits,
            allow_friendly=cfg.allow_friendly,
        )
        verified.append(
            SolutionCandidate(
                genome=genome,
                evaluation=evaluation,
                trajectory=trajectory,
                subset=subset,
                expression=expression,
                problems=tuple(problems),
            )
        )

    # Exact-check terrain clearance seeds AND close-enemy pair arcs directly
    # so a valid multi-kill or over/under arc is never lost to pool truncation.
    seen = {candidate.genome.expression() for candidate in verified}
    direct_seeds = [
        *pair_arc_seeds(exact.targets),
        *terrain_clearance_seeds(exact.targets, context),
    ]
    for genome in direct_seeds:
        if genome.family not in allowed:
            continue
        key = genome.expression()
        if key in seen:
            continue
        evaluation, trajectory = exact.evaluate_with_trajectory(genome)
        expression = genome.expression_at(context.shooter_facing_x)
        problems = genome_problems(
            genome,
            context,
            max_chars=cfg.max_expression_chars,
        )
        problems += trajectory_problems(
            trajectory,
            friendly_hits=evaluation.friendly_hits,
            allow_friendly=cfg.allow_friendly,
        )
        verified.append(
            SolutionCandidate(
                genome=genome,
                evaluation=evaluation,
                trajectory=trajectory,
                subset=None,
                expression=expression,
                problems=tuple(problems),
            )
        )
        seen.add(key)

    elapsed = time.perf_counter() - start
    # A kill solver must not recommend a shot that hits only terrain: when the
    # GA finds no hit, the old code returned zero-hit "legal" candidates and
    # the panel showed a straight line digging into the ground.  Require at
    # least one enemy hit.
    legal = [
        candidate
        for candidate in verified
        if candidate.legal and candidate.evaluation.hit_set
    ]
    if not legal:
        # Returning a teammate-killing or unparsable shot is worse than
        # returning nothing; the caller can fall back to a manual shot.
        if verified and any(candidate.legal for candidate in verified):
            reason = "no_hit_candidate"
        elif verified:
            reason = "no_legal_candidate"
        else:
            reason = "empty_pool"
        return SolutionSet(
            candidates=[],
            runs=runs,
            elapsed_s=elapsed,
            evaluations=sum(run.evaluations for run in runs),
            generations=sum(run.generations for run in runs),
            exact_checked=len(verified),
            stop_reason=reason,
        )

    # Among equal-kill (or equal-weighted-kill) legal shots, prefer:
    # 1) high safety tier (both obstacle clearance AND top/bottom border margin,
    #    penalised for steep-angle sensitivity),
    # 2) moderate launch angle (<= 58 deg) over extreme vertical launches,
    # 3) simpler curves (straight line / quadratic before steep cubic / path),
    # 4) flatter start angle, then raw score.
    dist_map = clearance_map(context)

    def _rank_key(candidate: SolutionCandidate) -> tuple:
        weighted_kills = sum(
            float(context.targets[i].weight)
            for i in candidate.evaluation.hit_set
        )
        kills = len(candidate.evaluation.hit_set)
        safety_tier, steep_risk = trajectory_safety_tier(
            candidate.trajectory, context, dist_map
        )
        return (
            -round(weighted_kills, 4),
            -kills,
            -safety_tier,
            steep_risk,
            candidate.evaluation.complexity,
            round(abs(candidate.trajectory.start_angle), 2),
            -round(candidate.evaluation.score, 2),
            candidate.expression,
        )

    legal.sort(key=_rank_key)
    return SolutionSet(
        candidates=legal[: cfg.top_k],
        runs=runs,
        elapsed_s=elapsed,
        evaluations=sum(run.evaluations for run in runs),
        generations=sum(run.generations for run in runs),
        exact_checked=len(verified),
        stop_reason=_combine_stop_reason(runs),
    )
