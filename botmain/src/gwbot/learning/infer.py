"""Verified MLP inference: proposals -> local refinement -> exact replay.

The network is a proposal generator, not the final authority.  Every decoded
genome is optionally refined with the solver's coordinate search, then replayed
exactly; friendly-fire candidates are ranked last.  If the MLP produces no
hit and ``ga_fallback`` is enabled, the same ShotContext is handed to
``solve_shots`` so the caller never gets an unverified recommendation.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from gwbot.sim import ShotContext
from gwbot.sim.trajectory import clearance_map, trajectory_safety_tier
from gwbot.solver import (
    GameEvaluator,
    Genome,
    SolveConfig,
    coordinate_refine,
    path_candidates,
    solve_shots,
)
from gwbot.solver.legality import genome_problems, trajectory_problems
from gwbot.solver.refine import target_repairs
from gwbot.solver.seeds import (
    pair_arc_seeds,
    poly_through,
    terrain_clearance_seeds,
)

from .encoding import context_from_record, encode_context, encode_record
from .mlp import MLPConfig, decode_suggestions, predict


@dataclass(frozen=True)
class Recommendation:
    rank: int
    family: str
    expression: str
    kills: int
    friendly: int
    confidence: float
    source: str
    stop_reason: str
    hits: tuple[int, ...] = ()
    angle: float = 0.0
    score: float = 0.0
    trajectory: object | None = None


def _sort_rows(
    rows: list[Recommendation],
    context: ShotContext | None = None,
) -> list[Recommendation]:
    dist_map = clearance_map(context) if context is not None else None

    def _safety_key(row: Recommendation) -> tuple[int, int]:
        if context is None or row.trajectory is None:
            return (0, 0)
        return trajectory_safety_tier(row.trajectory, context, dist_map)

    rows.sort(
        key=lambda row: (
            -row.kills,
            row.friendly,
            -_safety_key(row)[0],
            _safety_key(row)[1],
            -row.confidence,
            len(row.expression),
            row.expression,
        )
    )
    return [
        Recommendation(
            rank=index,
            family=row.family,
            expression=row.expression,
            kills=row.kills,
            friendly=row.friendly,
            confidence=row.confidence,
            source=row.source,
            stop_reason=row.stop_reason,
            hits=row.hits,
            angle=row.angle,
            score=row.score,
            trajectory=row.trajectory,
        )
        for index, row in enumerate(rows, start=1)
    ]


def rank_genomes(
    proposals: list[tuple[float, Genome]],
    context: ShotContext,
    *,
    refine: bool = True,
    rounds: int = 3,
    target_fits: int = 2,
) -> list[Recommendation]:
    """Refine and exact-replay proposals, sorted by kills then confidence.

    The network is only a *proposal*: a coefficient that misses by two world
    units is worth nothing in the game.  For every proposal we also fit a
    family-compatible variant through each of the nearest enemies (the same
    ``target_repairs`` snap the GA verification phase uses), so a proposal
    that has the right shape but the wrong amplitude still becomes a hit.
    Repaired variants are exact-replayed and ranked on the same rules; they
    inherit a discounted confidence so an equally good raw proposal wins.
    """
    fast = GameEvaluator(context, exact=False) if refine else None
    exact = GameEvaluator(context, exact=True)
    variants: list[tuple[float, Genome]] = []
    seen: set[tuple] = set()
    for confidence, genome in proposals:
        for variant, factor in [(genome, 1.0)] + [
            (repaired, 0.5)
            for repaired in target_repairs(
                genome, exact.targets, max_targets=target_fits
            )
        ]:
            key = variant.key()
            if key in seen:
                continue
            seen.add(key)
            variants.append((float(confidence) * factor, variant))

    rows: list[Recommendation] = []
    for confidence, genome in variants:
        candidate = genome
        if fast is not None:
            candidate = coordinate_refine(fast, candidate, rounds=rounds)
        evaluation, trajectory = exact.evaluate_with_trajectory(candidate)
        hits = tuple(int(index) for index in evaluation.hit_set)
        rows.append(
            Recommendation(
                rank=0,
                family=candidate.family.value,
                expression=candidate.expression_at(
                    context.shooter_facing_x
                ),
                kills=len(hits),
                friendly=int(evaluation.friendly_hits),
                confidence=float(confidence),
                source="mlp",
                stop_reason=str(trajectory.stop_reason),
                hits=hits,
                angle=float(np.degrees(trajectory.start_angle)),
                score=float(evaluation.score),
                trajectory=trajectory,
            )
        )
    return _sort_rows(rows, context)


def _evaluate_extra_genomes(
    genomes: list[tuple[str, Genome]],
    context: ShotContext,
    exact: GameEvaluator,
    seen_expressions: set[str],
    *,
    max_chars: int = 240,
) -> list[Recommendation]:
    """Exact-verify deterministic cascade candidates (path / clearance seeds)."""
    rows: list[Recommendation] = []
    for source, genome in genomes:
        expr = genome.expression_at(context.shooter_facing_x)
        if expr in seen_expressions:
            continue
        seen_expressions.add(expr)
        if genome_problems(genome, context, max_chars=max_chars):
            continue
        evaluation, trajectory = exact.evaluate_with_trajectory(genome)
        hits = tuple(int(index) for index in evaluation.hit_set)
        if not hits or evaluation.friendly_hits > 0:
            continue
        if trajectory_problems(
            trajectory,
            friendly_hits=evaluation.friendly_hits,
            allow_friendly=False,
        ):
            continue
        rows.append(
            Recommendation(
                rank=0,
                family=genome.family.value,
                expression=expr,
                kills=len(hits),
                friendly=int(evaluation.friendly_hits),
                confidence=0.25,
                source=source,
                stop_reason=str(trajectory.stop_reason),
                hits=hits,
                angle=float(np.degrees(trajectory.start_angle)),
                score=float(evaluation.score),
                trajectory=trajectory,
            )
        )
    return rows


def _infer_features(
    features: np.ndarray,
    context: ShotContext,
    params: dict[str, np.ndarray],
    config: MLPConfig,
    *,
    top_k: int,
    refine: bool,
    ga_fallback: bool,
    ga_budget_s: float,
    refine_rounds: int = 3,
    target_fits: int = 2,
    fallback_on_single: bool = True,
    use_cascade: bool = True,
) -> list[Recommendation]:
    probs, raw = predict(params, features[np.newaxis, :], config)
    suggestions = decode_suggestions(probs[0], raw[0], top_k=top_k)
    ranked = rank_genomes(
        [
            (suggestion.confidence, suggestion.genome)
            for suggestion in suggestions
        ],
        context,
        refine=refine,
        rounds=refine_rounds,
        target_fits=target_fits,
    )
    alive_enemies = sum(1 for target in context.targets if not target.friendly)
    best_kills = max(
        (row.kills for row in ranked if row.friendly == 0), default=0
    )

    # Stage 2 (~15-40 ms): deterministic path planner + terrain clearance &
    # multi-target algebraic seeds.  Solves complex obstacle detours and
    # upgrades 1-kill shots to multi-kills without paying full GA latency.
    needs_stage2 = best_kills == 0 or (
        best_kills == 1 and alive_enemies > 1
    )
    if use_cascade and needs_stage2:
        exact = GameEvaluator(context, exact=True)
        seen_expr = {row.expression for row in ranked}
        cascade_genomes: list[tuple[str, Genome]] = []
        through = poly_through(exact.targets)
        if through is not None:
            cascade_genomes.append(("mlp+seed", through))
        for g in pair_arc_seeds(exact.targets):
            cascade_genomes.append(("mlp+pair", g))
        for g in path_candidates(context):
            cascade_genomes.append(("mlp+path", g))
        for g in terrain_clearance_seeds(exact.targets, context):
            cascade_genomes.append(("mlp+seed", g))
        extra_rows = _evaluate_extra_genomes(
            cascade_genomes, context, exact, seen_expr
        )
        if extra_rows:
            ranked.extend(extra_rows)
            ranked = _sort_rows(ranked, context)
            best_kills = max(
                (row.kills for row in ranked if row.friendly == 0), default=0
            )

    # Stage 3: GA fallback only when Stage 1 + Stage 2 still have 0 hits (or
    # 1 hit with multiple enemies remaining and fallback_on_single=True).
    needs_fallback = best_kills == 0 or (
        fallback_on_single and best_kills == 1 and alive_enemies > 1
    )
    if ga_fallback and needs_fallback:
        solution = solve_shots(
            context,
            SolveConfig(
                time_budget_s=max(0.05, float(ga_budget_s)),
                top_k=top_k,
                seeds=tuple(suggestion.genome for suggestion in suggestions),
                # Skip redundant path_candidates inside GA if Stage 2 already ran them.
                use_path=not use_cascade,
            ),
        )
        seen_expr = {row.expression for row in ranked}
        for candidate in solution.candidates:
            if candidate.expression in seen_expr:
                continue
            seen_expr.add(candidate.expression)
            evaluation = candidate.evaluation
            hits = tuple(int(index) for index in evaluation.hit_set)
            ranked.append(
                Recommendation(
                    rank=0,
                    family=candidate.genome.family.value,
                    expression=candidate.expression,
                    kills=len(hits),
                    friendly=int(evaluation.friendly_hits),
                    confidence=0.0,
                    source="ga",
                    stop_reason=str(candidate.trajectory.stop_reason),
                    hits=hits,
                    angle=float(
                        np.degrees(candidate.trajectory.start_angle)
                    ),
                    score=float(evaluation.score),
                    trajectory=candidate.trajectory,
                )
            )
        ranked = _sort_rows(ranked, context)
    return ranked[:top_k]


def infer_record(
    record: dict,
    params: dict[str, np.ndarray],
    config: MLPConfig,
    *,
    top_k: int = 5,
    refine: bool = True,
    ga_fallback: bool = False,
    ga_budget_s: float = 1.5,
    refine_rounds: int = 3,
    target_fits: int = 2,
    fallback_on_single: bool = True,
    use_cascade: bool = True,
) -> list[Recommendation]:
    """Full verified inference for one JSONL record."""
    return _infer_features(
        encode_record(record).vector,
        context_from_record(record),
        params,
        config,
        top_k=top_k,
        refine=refine,
        ga_fallback=ga_fallback,
        ga_budget_s=ga_budget_s,
        refine_rounds=refine_rounds,
        target_fits=target_fits,
        fallback_on_single=fallback_on_single,
        use_cascade=use_cascade,
    )


def infer_context(
    context: ShotContext,
    params: dict[str, np.ndarray],
    config: MLPConfig,
    *,
    top_k: int = 5,
    refine: bool = True,
    ga_fallback: bool = False,
    ga_budget_s: float = 1.5,
    turn: int = 0,
    time_budget_s: float = 1.0,
    refine_rounds: int = 3,
    target_fits: int = 2,
    fallback_on_single: bool = True,
    use_cascade: bool = True,
) -> list[Recommendation]:
    """Same verified inference for a live ``ShotContext`` (overlay/CLI)."""
    return _infer_features(
        encode_context(
            context,
            turn=turn,
            time_budget_s=time_budget_s,
        ).vector,
        context,
        params,
        config,
        top_k=top_k,
        refine=refine,
        ga_fallback=ga_fallback,
        ga_budget_s=ga_budget_s,
        refine_rounds=refine_rounds,
        target_fits=target_fits,
        fallback_on_single=fallback_on_single,
        use_cascade=use_cascade,
    )
