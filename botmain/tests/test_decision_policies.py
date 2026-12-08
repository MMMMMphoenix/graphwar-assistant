"""D0-D3 selection policy ordering."""

from __future__ import annotations

import types

import numpy as np

from gwbot.decision.policies import (
    DecisionConfig,
    DecisionEntry,
    select,
)


def _entry(
    name: str,
    *,
    kills: int,
    threat: float,
    exposure: int,
    nearest_px: float,
    complexity: int = 3,
) -> DecisionEntry:
    candidate = types.SimpleNamespace(
        evaluation=types.SimpleNamespace(complexity=complexity),
        expression=name,
    )
    return DecisionEntry(
        candidate=candidate,
        kills=kills,
        friendly=0,
        threat=threat,
        exposure=exposure,
        nearest_px=nearest_px,
    )


def test_d0_is_seeded_and_repeatable() -> None:
    entries = [
        _entry("a", kills=1, threat=1.0, exposure=0, nearest_px=300),
        _entry("b", kills=1, threat=1.0, exposure=0, nearest_px=200),
    ]
    first = select("d0", entries, rng=np.random.default_rng(7))
    second = select("d0", entries, rng=np.random.default_rng(7))
    assert first is not None and second is not None
    assert first.candidate.expression == second.candidate.expression


def test_d1_prefers_the_nearest_kill() -> None:
    near = _entry("near", kills=1, threat=1.0, exposure=0, nearest_px=100)
    far = _entry("far", kills=2, threat=2.0, exposure=0, nearest_px=400)
    assert select("d1", [far, near]).candidate.expression == "near"


def test_d2_prefers_threat_over_distance() -> None:
    near = _entry("near", kills=1, threat=1.0, exposure=0, nearest_px=100)
    far = _entry("far", kills=2, threat=2.0, exposure=0, nearest_px=400)
    assert select("d2", [near, far]).candidate.expression == "far"


def test_d3_trades_threat_for_exposure() -> None:
    risky = _entry("risky", kills=2, threat=2.0, exposure=3, nearest_px=200)
    safe = _entry("safe", kills=2, threat=2.0, exposure=0, nearest_px=300)
    config = DecisionConfig(exposure_penalty=1.0)
    assert select("d3", [risky, safe], config=config).candidate.expression == "safe"
    # With no exposure penalty D3 falls back to the D2 ordering.
    no_penalty = DecisionConfig(exposure_penalty=0.0)
    assert (
        select("d3", [risky, safe], config=no_penalty).candidate.expression
        == "risky"
    )


def test_d4_trades_threat_for_one_step_safety() -> None:
    risky = _entry("risky", kills=2, threat=2.0, exposure=0, nearest_px=100)
    risky = DecisionEntry(
        candidate=risky.candidate,
        kills=risky.kills,
        friendly=0,
        threat=risky.threat,
        exposure=0,
        nearest_px=risky.nearest_px,
        response_risk=2,
    )
    safe = _entry("safe", kills=1, threat=1.0, exposure=0, nearest_px=200)
    config = DecisionConfig(response_risk_weight=1.0, exposure_penalty=0.0)
    assert select("d4", [risky, safe], config=config).candidate.expression == "safe"
    # With no risk weight D4 falls back to D2 (highest threat).
    no_risk = DecisionConfig(response_risk_weight=0.0, exposure_penalty=0.0)
    assert select("d4", [risky, safe], config=no_risk).candidate.expression == "risky"


def test_build_entries_dedupes_identical_hit_sets() -> None:
    from gwbot.sim import ShotContext, ShotTarget
    from gwbot.decision.policies import build_entries

    context = ShotContext(
        shooter_px=(0.0, 0.0),
        origin_px=(400.0, 240.0),
        facing=1,
        targets=(ShotTarget(100.0, 240.0),),
    )
    better = types.SimpleNamespace(
        evaluation=types.SimpleNamespace(
            hit_set=(0,), friendly_hits=0, score=10.0, complexity=2
        ),
        trajectory=None,
    )
    worse = types.SimpleNamespace(
        evaluation=types.SimpleNamespace(
            hit_set=(0,), friendly_hits=0, score=5.0, complexity=3
        ),
        trajectory=None,
    )
    entries = build_entries(context, [worse, better])
    assert len(entries) == 1
    assert entries[0].candidate is better


def test_empty_pool_returns_none() -> None:
    for policy in ("d0", "d1", "d2", "d3", "d4"):
        assert select(policy, []) is None
