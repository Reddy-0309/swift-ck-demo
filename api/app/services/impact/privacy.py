"""Hiding small groups, so that no figure says something about one person.

The rule must be safe from a reader who knows it. So what is hidden never depends on how small a
small group is, and hidden groups could always trade places with each other.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Shown[K: Hashable]:
    """``None`` is hidden. Nought is shown: it is about nobody."""

    cells: dict[K, int | None] = field(default_factory=dict)
    total: int | None = 0


def protect[K: Hashable](counts: Mapping[K, int], minimum: int) -> Shown[K]:
    """Hide groups under ``minimum``, and the smallest of the others, so subtracting is no help."""
    total = sum(counts.values())
    if total == 0:
        return Shown(dict(counts), 0)
    large = [n for n in counts.values() if n >= minimum]
    if not large or total == len(counts) * (minimum - 1):
        # Nothing to hide behind. The second case looks the same to a reader as "all groups are
        # one under the minimum", so it must be treated the same.
        return Shown(dict.fromkeys(counts), total if total >= minimum else None)
    if not any(0 < n < minimum for n in counts.values()):
        return Shown(dict(counts), total)
    # Every group of that size goes. To pick one of them would tell which one it was not.
    least = min(large)
    return Shown({k: None if 0 < n <= least else n for k, n in counts.items()}, total)


def enough(n: int, minimum: int) -> int | None:
    """One count by itself."""
    return n if n == 0 or n >= minimum else None
