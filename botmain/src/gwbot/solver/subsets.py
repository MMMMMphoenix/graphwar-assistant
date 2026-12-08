"""Enemy target subsets for multi-kill search.

Plan 5.6 enumerates single targets first, then pairs, then triples that are
geometrically plausible.  The simulator traverses x monotonically in the
firing direction, so a subset is only worth search time when every target is
in front of the shooter; targets behind it can never be hit by this shot.

Feasibility is decided by the evaluator, not here.  This module only produces
a deterministic, value-weighted short list so the GA does not spend its budget
on combinations that are obviously unreachable.  The most valuable pair is
preferred, followed by pairs that are adjacent in x (a single monotone arc can
pass through both).
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

from gwbot.sim import ShotContext


@dataclass(frozen=True)
class TargetSubset:
    indices: tuple[int, ...]  # indices into ShotContext.targets
    kind: str  # "single" | "pair" | "triple"
    priority: float

    @property
    def size(self) -> int:
        return len(self.indices)


def _front_enemies(context: ShotContext) -> list[tuple[int, float, float, float]]:
    """(index, facing dx, world dy, weight) for enemies the shot can reach."""
    rules = context.rules
    shooter_x = context.shooter_px[0]
    shooter_y = context.shooter_px[1]
    rows: list[tuple[int, float, float, float]] = []
    for index, target in enumerate(context.targets):
        if target.friendly:
            continue
        dx = context.facing * (target.x - shooter_x) / rules.px_per_unit
        dy = (shooter_y - target.y) / rules.px_per_unit
        # The projectile starts at the soldier edge and only moves forward.
        if dx <= 0.5:
            continue
        rows.append((index, dx, dy, target.weight))
    rows.sort(key=lambda row: (row[1], row[0]))
    return rows


def enemy_subsets(
    context: ShotContext,
    *,
    max_subsets: int = 8,
    max_size: int = 3,
    pair_cap: int = 4,
    triple_cap: int = 2,
) -> list[TargetSubset]:
    """Return a deterministic short list of target subsets to search.

    Singles for every reachable enemy come first.  Pairs are capped because
    the number grows quadratically; triples are attempted only for x-ordered
    groups with enough separation to be plausible.  The result is trimmed to
    ``max_subsets`` from the least valuable tier upwards.
    """
    if max_subsets < 1:
        return []
    rows = _front_enemies(context)
    if not rows:
        return []

    rank = {row[0]: position for position, row in enumerate(rows)}
    singles: list[TargetSubset] = []
    for index, dx, _dy, weight in rows:
        # Nearer targets win ties; weight dominates.
        singles.append(
            TargetSubset((index,), "single", weight - 0.01 * min(dx, 20.0))
        )
    singles.sort(key=lambda subset: (-subset.priority, subset.indices))

    pairs: list[TargetSubset] = []
    if max_size >= 2:
        for left, right in combinations(rows, 2):
            adjacent = abs(rank[left[0]] - rank[right[0]]) == 1
            priority = left[3] + right[3] + (0.2 if adjacent else 0.0)
            pairs.append(TargetSubset((left[0], right[0]), "pair", priority))
        pairs.sort(key=lambda subset: (-subset.priority, subset.indices))
        pairs = pairs[:pair_cap]

    triples: list[TargetSubset] = []
    if max_size >= 3:
        for group in combinations(rows, 3):
            dxs = [row[1] for row in group]
            if min(b - a for a, b in zip(dxs, dxs[1:])) < 0.8:
                # Too close in x: one arc cannot separate them reliably.
                continue
            adjacent = all(
                abs(rank[group[i][0]] - rank[group[i + 1][0]]) == 1
                for i in range(2)
            )
            priority = sum(row[3] for row in group) + (0.3 if adjacent else 0.0)
            triples.append(
                TargetSubset(tuple(row[0] for row in group), "triple", priority)
            )
        triples.sort(key=lambda subset: (-subset.priority, subset.indices))
        triples = triples[:triple_cap]

    # Fill in tier order, trimming the last tier when the cap binds.  Singles
    # are the reliability layer and are never dropped before pairs/triples.
    selected: list[TargetSubset] = []
    for tier in (singles, pairs, triples):
        for subset in tier:
            if len(selected) >= max_subsets:
                break
            selected.append(subset)
    return selected
