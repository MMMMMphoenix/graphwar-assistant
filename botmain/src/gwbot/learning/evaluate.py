"""Score MLP suggestions with the calibrated simulator (plan 5.16 / 9.10 step 2).

The network outputs K candidate genomes per state.  This module replays every
candidate through the exact simulator and reports the metrics that plan 5.17
asks for: top-1 hit rate, top-K hit rate, friendly fire, family accuracy and
inference latency.  A candidate is never trusted from the network alone.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np

from gwbot.sim import ShotContext, simulate
from gwbot.solver import GameEvaluator, coordinate_refine

from .encoding import context_from_record, encode_record
from .mlp import MLPConfig, decode_suggestions, predict
from .tensors import FAMILY_NAMES


@dataclass(frozen=True)
class ShotScore:
    genome_family: str
    confidence: float
    kills: int
    friendly_hits: int
    stop_reason: str
    steps: int
    finite: bool


@dataclass(frozen=True)
class StateScore:
    state_id: str
    shots: tuple[ShotScore, ...]
    top1_hit: bool
    topk_hit: bool
    top1_kills: int
    best_kills: int
    friendly_fire: bool
    label_families: tuple[str, ...]
    top1_family_match: bool


def score_genome(genome, context: ShotContext) -> tuple[int, int, str, int, bool]:
    """Exact-replay one genome; returns ``(enemy kills, friendly hits, reason, steps, finite)``."""
    try:
        trajectory = simulate(
            genome.evaluate, context, exact=True, scalar=genome.evaluate_scalar
        )
    except (OverflowError, ValueError, ZeroDivisionError):
        return 0, 0, "error", 0, False
    enemy = 0
    friendly = 0
    for hit in trajectory.hits:
        target = context.targets[hit.target]
        if target.friendly:
            friendly += 1
        else:
            enemy += 1
    finite = bool(np.all(np.isfinite(trajectory.points)))
    return enemy, friendly, trajectory.stop_reason, trajectory.steps, finite


def evaluate_record(
    record: dict,
    params: dict[str, np.ndarray],
    config: MLPConfig,
    *,
    top_k: int | None = None,
    refine: bool = False,
) -> StateScore:
    features = encode_record(record).vector[np.newaxis, :]
    probs, raw = predict(params, features, config)
    suggestions = decode_suggestions(probs[0], raw[0])
    if top_k is not None:
        suggestions = suggestions[:top_k]
    context = context_from_record(record)
    evaluator = (
        GameEvaluator(context, exact=False) if refine else None
    )
    shots: list[ShotScore] = []
    for suggestion in suggestions:
        genome = suggestion.genome
        if evaluator is not None:
            genome = coordinate_refine(evaluator, genome, rounds=3)
        kills, friendly, reason, steps, finite = score_genome(
            genome, context
        )
        shots.append(
            ShotScore(
                genome_family=suggestion.family,
                confidence=suggestion.confidence,
                kills=kills,
                friendly_hits=friendly,
                stop_reason=reason,
                steps=steps,
                finite=finite,
            )
        )
    label_families: list[str] = []
    for label in record.get("labels", []):
        family = label.get("family", "?")
        if family not in label_families:
            label_families.append(family)
    top1_family_match = bool(shots) and shots[0].genome_family in label_families
    return StateScore(
        state_id=record.get("state_id", "?"),
        shots=tuple(shots),
        top1_hit=bool(shots) and shots[0].kills > 0,
        topk_hit=any(shot.kills > 0 for shot in shots),
        top1_kills=shots[0].kills if shots else 0,
        best_kills=max((shot.kills for shot in shots), default=0),
        friendly_fire=any(shot.friendly_hits > 0 for shot in shots),
        label_families=tuple(label_families),
        top1_family_match=top1_family_match,
    )


def evaluate_record_verified(
    record: dict,
    params: dict[str, np.ndarray],
    config: MLPConfig,
    *,
    top_k: int | None = None,
    target_fits: int = 2,
    refine_rounds: int = 3,
    ga_fallback: bool = False,
    ga_budget_s: float = 1.5,
) -> StateScore:
    """Score the live inference path (target fits + exact ranking).

    This is what the overlay and ``infer_context`` actually run.  The older
    :func:`evaluate_record` ranks by network confidence and under-reports the
    verified path by a wide margin on synthetic states.
    """
    from .infer import infer_record

    rows = infer_record(
        record,
        params,
        config,
        top_k=top_k,
        refine=True,
        ga_fallback=ga_fallback,
        ga_budget_s=ga_budget_s,
        refine_rounds=refine_rounds,
        target_fits=target_fits,
    )
    shots = tuple(
        ShotScore(
            genome_family=row.family,
            confidence=row.confidence,
            kills=row.kills,
            friendly_hits=row.friendly,
            stop_reason=row.stop_reason,
            steps=0,
            finite=True,
        )
        for row in rows
    )
    label_families: list[str] = []
    for label in record.get("labels", []):
        family = label.get("family", "?")
        if family not in label_families:
            label_families.append(family)
    top1_family_match = bool(shots) and shots[0].genome_family in label_families
    return StateScore(
        state_id=record.get("state_id", "?"),
        shots=shots,
        top1_hit=bool(shots) and shots[0].kills > 0,
        topk_hit=any(shot.kills > 0 for shot in shots),
        top1_kills=shots[0].kills if shots else 0,
        best_kills=max((shot.kills for shot in shots), default=0),
        friendly_fire=any(shot.friendly_hits > 0 for shot in shots),
        label_families=tuple(label_families),
        top1_family_match=top1_family_match,
    )


def summarize(scores: list[StateScore], *, elapsed_s: float = 0.0) -> dict:
    """Aggregate state scores into the report used by ``eval_mlp.py``."""
    count = len(scores)
    if count == 0:
        return {
            "states": 0,
            "top1_hit_rate": 0.0,
            "topk_hit_rate": 0.0,
            "friendly_fire_rate": 0.0,
            "mean_top1_kills": 0.0,
            "mean_best_kills": 0.0,
            "top1_family_accuracy": 0.0,
            "elapsed_s": round(elapsed_s, 3),
        }
    families: dict[str, int] = {}
    for score in scores:
        for shot in score.shots:
            families[shot.genome_family] = families.get(shot.genome_family, 0) + 1
    return {
        "states": count,
        "top1_hit_rate": sum(score.top1_hit for score in scores) / count,
        "topk_hit_rate": sum(score.topk_hit for score in scores) / count,
        "friendly_fire_rate": sum(score.friendly_fire for score in scores) / count,
        "mean_top1_kills": sum(score.top1_kills for score in scores) / count,
        "mean_best_kills": sum(score.best_kills for score in scores) / count,
        "top1_family_accuracy": sum(score.top1_family_match for score in scores) / count,
        "predicted_families": dict(sorted(families.items())),
        "known_families": list(FAMILY_NAMES),
        "elapsed_s": round(elapsed_s, 3),
    }


def evaluate_split(
    records: list[dict],
    params: dict[str, np.ndarray],
    config: MLPConfig,
    *,
    top_k: int | None = None,
    measure_latency: bool = True,
    refine: bool = False,
    verified: bool = False,
    target_fits: int = 2,
    refine_rounds: int = 3,
) -> tuple[list[StateScore], dict]:
    """Evaluate records; timing covers encoding, forward pass, decode and replay."""
    started = time.perf_counter()
    scores = []
    forward_s = 0.0
    for record in records:
        if measure_latency:
            features = encode_record(record).vector[np.newaxis, :]
            tick = time.perf_counter()
            predict(params, features, config)
            forward_s += time.perf_counter() - tick
        if verified:
            scores.append(
                evaluate_record_verified(
                    record,
                    params,
                    config,
                    top_k=top_k,
                    target_fits=target_fits,
                    refine_rounds=refine_rounds,
                )
            )
        else:
            scores.append(
                evaluate_record(
                    record, params, config, top_k=top_k, refine=refine
                )
            )
    elapsed = time.perf_counter() - started
    summary = summarize(scores, elapsed_s=elapsed)
    if measure_latency and records:
        summary["forward_ms_per_state"] = round(1000.0 * forward_s / len(records), 3)
    return scores, summary
