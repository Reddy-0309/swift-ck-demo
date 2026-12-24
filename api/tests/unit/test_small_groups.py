"""P6.2: small groups stay hidden, also from somebody who subtracts and knows the rule."""

from __future__ import annotations

from collections import defaultdict
from itertools import product

import pytest

from app.services.impact.privacy import protect


@pytest.mark.parametrize(("groups", "largest"), [(2, 16), (3, 13), (4, 9)])
def test_nobody_can_work_out_a_small_group(groups: int, largest: int) -> None:
    """Every table is tried. Tables that look the same must differ in each hidden small group."""
    minimum = 3
    seen: dict[object, list[tuple[int, ...]]] = defaultdict(list)
    for table in product(range(largest + 1), repeat=groups):
        out = protect(dict(enumerate(table)), minimum)
        for i, n in enumerate(table):
            assert (out.cells[i] is None) if 0 < n < minimum else out.cells[i] in (None, n)
        assert out.total == (None if 0 < sum(table) < minimum else sum(table))
        seen[(tuple(out.cells.values()), out.total)].append(table)
    for (cells, _), tables in seen.items():
        for i, shown in enumerate(cells):
            if shown is None and any(t[i] < minimum for t in tables):
                assert len({t[i] for t in tables}) > 1, (cells, tables)


def test_what_is_large_enough_is_shown() -> None:
    assert protect({"a": 5, "b": 9, "c": 0}, 5).cells == {"a": 5, "b": 9, "c": 0}
    assert protect({}, 5).total == 0
    # The one small group goes, and the smallest other group that hides it.
    out = protect({"a": 2, "b": 40, "c": 30, "d": 0}, 5)
    assert (out.cells, out.total) == ({"a": None, "b": 40, "c": None, "d": 0}, 72)
    # Small groups only: no breakdown at all.
    out = protect({"a": 2, "b": 4, "c": 0}, 5)
    assert (out.cells, out.total) == ({"a": None, "b": None, "c": None}, 6)
    assert protect({"a": 2, "b": 1}, 5).total is None
