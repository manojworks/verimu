"""Focus set and baseline draws without a database (design §14.2, §14; AC-13)."""

import pytest

from verimu.catalog.popularity import focus as F

C = F.Candidate


def test_proportional_quotas_add_up_exactly():
    assert F.proportional({"1950s": 50, "1960s": 30, "unknown": 20}, 10) == {
        "1950s": 5, "1960s": 3, "unknown": 2}
    q = F.proportional({"a": 1, "b": 1, "c": 1}, 2)
    assert sum(q.values()) == 2 and q == {"a": 1, "b": 1, "c": 0}     # ties: sorted order
    with pytest.raises(F.DrawError):
        F.proportional({"a": 1}, 2)


def candidates():
    pop = [C(i, "popular", "1960s") for i in range(1, 6)]
    tail = ([C(i, "long_tail", "1950s") for i in range(10, 40)]
            + [C(i, "long_tail", "unknown") for i in range(40, 50)])
    return pop + tail


def test_focus_draw_keeps_every_popular_and_is_reproducible():
    """§14.2 steps 2-4: all popular candidates; the rest a seeded, stratified draw."""
    a = F.draw_focus(candidates(), 13, seed=7)
    assert a == F.draw_focus(candidates(), 13, seed=7)
    assert [r for r, why in a.members.items() if why == "popular"] == [1, 2, 3, 4, 5]
    assert a.drawn == 8 and a.quotas == {"1950s": 6, "unknown": 2}
    assert a.members != F.draw_focus(candidates(), 13, seed=8).members


def test_focus_draw_stops_when_popular_exceeds_p11():
    """FR-05: the product owner decides."""
    with pytest.raises(F.DrawError, match="5 popular originals exceed P-11 \\(4\\)"):
        F.draw_focus(candidates(), 4, seed=1)


def test_growth_never_removes_a_member():
    """FR-06."""
    before = {1: "popular", 10: "drawn"}
    after = F.grow(before, [C(1, "long_tail", "1960s"), C(2, "popular", "1950s"),
                            C(3, "long_tail", "1950s")])
    assert after == {1: "popular", 2: "popular", 10: "drawn"}


def test_growth_removes_only_records_that_are_not_songs():
    """Product owner, 2026-12-25: a record a curator decided is not a song leaves the next
    version and is never added."""
    before = {1: "popular", 10: "drawn"}
    after = F.grow(before, [C(2, "popular", "1950s"), C(3, "popular", "1950s")],
                   frozenset({10, 3}))
    assert after == {1: "popular", 2: "popular"}


def test_baseline_split_is_exact_and_proportional_within_segment():
    members = ([C(i, "popular", "1960s" if i < 70 else "1970s") for i in range(100)]
               + [C(i, "long_tail", "1950s" if i < 150 else "unknown") for i in range(100, 200)])
    s = F.draw_baseline(members, {"popular": 10, "long_tail": 10}, seed=3)
    assert s == F.draw_baseline(members, {"popular": 10, "long_tail": 10}, seed=3)
    count = lambda seg, d: sum(1 for c in s if c.segment == seg and c.decade == d)  # noqa: E731
    assert (count("popular", "1960s"), count("popular", "1970s")) == (7, 3)
    assert (count("long_tail", "1950s"), count("long_tail", "unknown")) == (5, 5)
    with pytest.raises(F.DrawError, match="needs 200"):
        F.draw_baseline(members, {"popular": 200, "long_tail": 10}, seed=3)
    assert F.decade_number("1970s") == 1970 and F.decade_number("unknown") is None
