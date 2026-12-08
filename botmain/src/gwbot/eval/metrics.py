"""Metrics for the GA method comparison (plan E1).

The first version reports what can be measured without a trained MLP:
top-1 hit rate, multi-kill rate, friendly-fire rate, legality, hit count and
latency.  Regret and method/perception/selection decomposition need labels
from the exact solver and are added when E1 runs.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class EvalRecord:
    state_id: str
    split: str
    map_seed: int
    budget_ms: int
    expression: str = ""
    family: str = ""
    subset: tuple[int, ...] | None = None
    hits: tuple[int, ...] = ()
    friendly_hits: int = 0
    score: float = 0.0
    elapsed_ms: float = 0.0
    legal: bool = False
    problems: tuple[str, ...] = field(default_factory=tuple)
    enemies: int = 0
    friends: int = 0
    obstacles: int = 0

    @property
    def hit_count(self) -> int:
        return len(self.hits)


def summarize(records: list[EvalRecord]) -> dict[str, float | int]:
    if not records:
        return {"count": 0}
    hits = np.asarray([record.hit_count for record in records], dtype=float)
    friendly = np.asarray([record.friendly_hits for record in records], dtype=float)
    legal = np.asarray([1.0 if record.legal else 0.0 for record in records])
    elapsed = np.asarray([record.elapsed_ms for record in records], dtype=float)
    scores = np.asarray([record.score for record in records], dtype=float)
    return {
        "count": len(records),
        "hit_rate": float(np.mean(hits >= 1)),
        "multi_hit_rate": float(np.mean(hits >= 2)),
        "friendly_fire_rate": float(np.mean(friendly >= 1)),
        "legal_rate": float(np.mean(legal)),
        "mean_hits": float(np.mean(hits)),
        "mean_score": float(np.mean(scores)),
        "median_ms": float(np.median(elapsed)),
        "p95_ms": float(np.percentile(elapsed, 95)),
    }


def format_summary(summary: dict[str, float | int]) -> str:
    if not summary.get("count"):
        return "count=0"
    return (
        f"count={summary['count']} "
        f"hit={summary['hit_rate']:.3f} "
        f"multi={summary['multi_hit_rate']:.3f} "
        f"friendly={summary['friendly_fire_rate']:.3f} "
        f"legal={summary['legal_rate']:.3f} "
        f"hits={summary['mean_hits']:.2f} "
        f"p50={summary['median_ms']:.0f}ms "
        f"p95={summary['p95_ms']:.0f}ms"
    )
