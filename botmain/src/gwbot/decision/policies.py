"""D0-D3 candidate-selection baselines (plan 5.11 / 9.10 decision layer).

These policies do not generate shots; they choose from the solver's verified
candidate pool.  That makes the comparison a pure *selection* experiment:

* D0 random          - uniform over the pool, seeded;
* D1 nearest target  - shot whose nearest killed enemy is closest to us;
* D2 highest threat  - maximise the threat value of the killed enemies;
* D3 threat+exposure - D2 minus a penalty for open enemy->us lanes after the
  shot (the crater and removed soldiers are applied with ``sim.engine``).

Threat is still the plan-5.11 product, but the skill posterior and turn
urgency are not calibrated yet, so this first version treats both as 1.0 and
uses the target weight as value.  Exposure is a geometric proxy (count of open
lanes), not the final discovery-probability delta.  The policy layer is ready
to take a calibrated threat model later; the numbers from this module are
selection baselines, not full-game win rates.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from gwbot.sim import ShotContext, ShotTarget
from gwbot.sim.engine import advance
from gwbot.solver import SolutionCandidate, SolveConfig, solve_shots
from gwbot.solver.terrain_shot import LaneBaseline

POLICIES = ("d0", "d1", "d2", "d3", "d4")


@dataclass(frozen=True)
class DecisionConfig:
    # Threat = skill * value * urgency.  Skill/urgency are placeholders here.
    skill_prior: float = 1.0
    urgency: float = 1.0
    exposure_penalty: float = 1.0
    # D4 one-step safety: for each surviving enemy, ask the solver whether it
    # has a kill on us after this shot.  Zero disables the probe.
    response_budget_s: float = 0.15
    response_risk_weight: float = 1.0
    max_response_enemies: int = 4


@dataclass(frozen=True)
class DecisionEntry:
    candidate: SolutionCandidate
    kills: int
    friendly: int
    threat: float
    exposure: int
    nearest_px: float
    # Expected losses in the enemy's best reply: sum over surviving enemies of
    # (their best kill count x their value).  Zero when the probe is off.
    response_risk: float = 0.0


def open_lanes_after(context: ShotContext, candidate: SolutionCandidate) -> int:
    """Count open enemy -> our-soldier lanes after this shot.

    Uses the same lane probe as the terrain channel: apply the shot with
    ``advance`` (crater + removed soldiers), then count open exposure lanes.
    A shot that kicks open several lanes is risky in the discovery-probability
    model, even when it kills more.  Failures degrade to 0 rather than making
    selection crash.
    """
    try:
        outcome = advance(context, candidate.trajectory)
        baseline = LaneBaseline(outcome.context)
    except Exception:  # noqa: BLE001 - decision layer must stay robust
        return 0
    return sum(1 for opened, _solid in baseline.exposure.values() if opened)


def _our_soldiers_after(context: ShotContext) -> list[tuple[float, float, float]]:
    """Shooter plus surviving friendly targets, in capture pixels."""
    soldiers = [
        (
            float(context.shooter_px[0]),
            float(context.shooter_px[1]),
            float(context.rules.soldier_radius_px),
        )
    ]
    soldiers.extend(
        (float(target.x), float(target.y), float(target.radius_px))
        for target in context.targets
        if target.friendly
    )
    return soldiers


def enemy_response_risk(
    context: ShotContext,
    candidate: SolutionCandidate,
    config: DecisionConfig | None = None,
) -> float:
    """Count surviving enemies that can kill one of us on their next turn.

    This is the first D4 proxy: apply our shot with ``advance`` (crater and
    deaths), then for each surviving enemy build the enemy's ShotContext and
    ask ``solve_shots`` for a legal kill with a small budget.  It is
    conservative (the solver is stronger than the built-in bot) and assumes
    the enemy fires toward our soldiers' centroid.  Returns 0 on any probe
    failure rather than crashing selection.
    """
    cfg = config or DecisionConfig()
    if cfg.response_budget_s <= 0.0:
        return 0
    try:
        post = advance(context, candidate.trajectory).context
        ours = _our_soldiers_after(post)
        if not ours:
            return 0.0
        centroid_x = sum(item[0] for item in ours) / len(ours)
        enemies = [target for target in post.targets if not target.friendly]
        risk = 0.0
        for enemy in enemies[: cfg.max_response_enemies]:
            facing = 1 if centroid_x >= enemy.x else -1
            enemy_context = ShotContext(
                shooter_px=(float(enemy.x), float(enemy.y)),
                origin_px=context.origin_px,
                facing=facing,
                targets=tuple(
                    ShotTarget(
                        x=x,
                        y=y,
                        radius_px=radius,
                        friendly=False,
                    )
                    for x, y, radius in ours
                ),
                obstacles=post.obstacles,
                rules=context.rules,
                terrain_mask=post.terrain_mask,
            )
            solution = solve_shots(
                enemy_context,
                SolveConfig(
                    time_budget_s=cfg.response_budget_s,
                    top_k=1,
                    use_path=True,
                ),
            )
            if solution.candidates:
                best = solution.candidates[0].evaluation
                kills = len(best.hit_set)
                risk += float(kills) * float(getattr(enemy, "weight", 1.0))
        return risk
    except Exception:  # noqa: BLE001 - decision layer must stay robust
        return 0.0


def build_entries(
    context: ShotContext,
    candidates: list[SolutionCandidate],
    config: DecisionConfig | None = None,
    *,
    need_response_risk: bool = False,
    dedupe: bool = True,
) -> list[DecisionEntry]:
    cfg = config or DecisionConfig()
    if dedupe:
        # The solver pool often holds several near-identical curves hitting the
        # same targets.  A decision comparison must choose between distinct
        # outcomes, so keep the best-scoring candidate per hit set.
        best: dict[frozenset[int], SolutionCandidate] = {}
        for candidate in candidates:
            key = frozenset(candidate.evaluation.hit_set)
            current = best.get(key)
            if current is None or candidate.evaluation.score > current.evaluation.score:
                best[key] = candidate
        candidates = list(best.values())
    entries: list[DecisionEntry] = []
    shooter_x, shooter_y = context.shooter_px
    for candidate in candidates:
        hit_set = tuple(candidate.evaluation.hit_set)
        enemy_hits = [
            index
            for index in hit_set
            if not context.targets[index].friendly
        ]
        friendly = int(candidate.evaluation.friendly_hits)
        threat = cfg.skill_prior * cfg.urgency * sum(
            context.targets[index].weight for index in enemy_hits
        )
        nearest = min(
            (
                float(
                    np.hypot(
                        context.targets[index].x - shooter_x,
                        context.targets[index].y - shooter_y,
                    )
                )
                for index in enemy_hits
            ),
            default=float("inf"),
        )
        entries.append(
            DecisionEntry(
                candidate=candidate,
                kills=len(enemy_hits),
                friendly=friendly,
                threat=float(threat),
                exposure=open_lanes_after(context, candidate),
                nearest_px=nearest,
                response_risk=(
                    enemy_response_risk(context, candidate, cfg)
                    if need_response_risk
                    else 0
                ),
            )
        )
    return entries


def _d1_key(entry: DecisionEntry) -> tuple:
    return (entry.nearest_px, -entry.kills, -entry.threat)


def _d2_key(entry: DecisionEntry) -> tuple:
    return (entry.threat, entry.kills, -entry.candidate.evaluation.complexity)


def _d3_key(entry: DecisionEntry, penalty: float) -> tuple:
    return (
        entry.threat - penalty * entry.exposure,
        entry.kills,
        -entry.candidate.evaluation.complexity,
    )


def _d4_key(entry: DecisionEntry, config: DecisionConfig) -> tuple:
    return (
        entry.threat
        - config.exposure_penalty * entry.exposure
        - config.response_risk_weight * entry.response_risk,
        entry.kills,
        -entry.candidate.evaluation.complexity,
    )


def select(
    policy: str,
    entries: list[DecisionEntry],
    *,
    config: DecisionConfig | None = None,
    rng: np.random.Generator | None = None,
) -> DecisionEntry | None:
    """Choose one entry for a policy; returns ``None`` for an empty pool."""
    if policy not in POLICIES:
        raise ValueError(f"unknown policy {policy!r}; expected one of {POLICIES}")
    if not entries:
        return None
    cfg = config or DecisionConfig()
    if policy == "d0":
        generator = rng if rng is not None else np.random.default_rng(0)
        return entries[int(generator.integers(0, len(entries)))]
    if policy == "d1":
        return min(entries, key=_d1_key)
    if policy == "d2":
        return max(entries, key=_d2_key)
    if policy == "d3":
        return max(entries, key=lambda entry: _d3_key(entry, cfg.exposure_penalty))
    return max(entries, key=lambda entry: _d4_key(entry, cfg))


def expected_metrics(entries: list[DecisionEntry]) -> dict:
    """Uniform expectation over the pool, used as the D0 theoretical value."""
    if not entries:
        return {}
    return {
        "kills": float(np.mean([entry.kills for entry in entries])),
        "threat": float(np.mean([entry.threat for entry in entries])),
        "exposure": float(np.mean([entry.exposure for entry in entries])),
        "friendly": float(np.mean([entry.friendly for entry in entries])),
    }
