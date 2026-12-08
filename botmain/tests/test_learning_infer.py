"""Verified MLP inference helpers."""

from __future__ import annotations

from gwbot.learning.infer import infer_context, rank_genomes
from gwbot.learning.mlp import MLPConfig, init_params
from gwbot.sim import ShotContext, ShotTarget
from gwbot.solver import Family, Genome


def test_rank_genomes_refines_a_near_miss() -> None:
    context = ShotContext(
        shooter_px=(400.0, 240.0),
        origin_px=(400.0, 240.0),
        facing=1,
        targets=(ShotTarget(400.0 + 10.0 * 15.4, 240.0),),
    )
    genome = Genome(Family.POLY, (0.05,), 1)
    ranked = rank_genomes([(0.9, genome)], context, refine=True)
    assert ranked
    assert ranked[0].kills > 0
    assert ranked[0].source == "mlp"
    assert ranked[0].expression


def test_infer_context_runs_the_live_path() -> None:
    context = ShotContext(
        shooter_px=(400.0, 240.0),
        origin_px=(400.0, 240.0),
        facing=1,
        targets=(ShotTarget(400.0 + 10.0 * 15.4, 240.0),),
    )
    config = MLPConfig()
    params = init_params(config)
    ranked = infer_context(
        context, params, config, top_k=2, refine=False
    )
    assert len(ranked) == 2
    assert all(row.expression for row in ranked)


def test_rank_genomes_keeps_confidence_order_for_equal_hits() -> None:
    context = ShotContext(
        shooter_px=(400.0, 240.0),
        origin_px=(400.0, 240.0),
        facing=1,
        targets=(ShotTarget(400.0 + 10.0 * 15.4, 240.0),),
    )
    first = Genome(Family.POLY, (0.01,), 1)
    second = Genome(Family.POLY, (-0.01,), 1)
    ranked = rank_genomes(
        [(0.2, first), (0.8, second)],
        context,
        refine=False,
        target_fits=0,
    )
    assert len(ranked) == 2
    assert ranked[0].confidence == 0.8


def test_fallback_on_single_respects_the_flag(monkeypatch) -> None:
    import gwbot.learning.infer as infer_module
    from gwbot.learning.infer import Recommendation
    from gwbot.solver import SolutionSet

    context = ShotContext(
        shooter_px=(400.0, 240.0),
        origin_px=(400.0, 240.0),
        facing=1,
        targets=(
            ShotTarget(400.0 + 10.0 * 15.4, 240.0),
            ShotTarget(400.0 + 20.0 * 15.4, 260.0),
        ),
    )
    config = MLPConfig()
    params = init_params(config)
    calls: list[int] = []

    def fake_rank(*_args, **_kwargs):
        return [
            Recommendation(
                rank=1,
                family="poly",
                expression="0",
                kills=1,
                friendly=0,
                confidence=1.0,
                source="mlp",
                stop_reason="bounds",
            )
        ]

    def fake_solve(_context, _config):
        calls.append(1)
        return SolutionSet(candidates=[], stop_reason="no_targets")

    monkeypatch.setattr(infer_module, "rank_genomes", fake_rank)
    monkeypatch.setattr(infer_module, "solve_shots", fake_solve)

    infer_context(
        context,
        params,
        config,
        refine=False,
        ga_fallback=True,
        fallback_on_single=False,
        use_cascade=False,
    )
    assert calls == []
    infer_context(
        context,
        params,
        config,
        refine=False,
        ga_fallback=True,
        fallback_on_single=True,
        use_cascade=False,
    )
    assert len(calls) == 1

    # With Stage 2 cascade enabled, the 2-kill algebraic/path solution is found
    # deterministically without invoking the expensive GA fallback.
    calls.clear()
    rows = infer_context(
        context,
        params,
        config,
        refine=False,
        ga_fallback=True,
        fallback_on_single=True,
        use_cascade=True,
    )
    assert rows and rows[0].kills == 2
    assert calls == []


def test_rank_genomes_target_fit_turns_a_miss_into_a_hit() -> None:
    context = ShotContext(
        shooter_px=(400.0, 240.0),
        origin_px=(400.0, 240.0),
        facing=1,
        targets=(ShotTarget(400.0 + 10.0 * 15.4, 240.0),),
    )
    # Deliberately wrong slope: without the target fit this is a clean miss.
    genome = Genome(Family.POLY, (-0.6,), 1)
    ranked = rank_genomes(
        [(0.9, genome)], context, refine=False, target_fits=1
    )
    assert ranked
    assert ranked[0].kills > 0
