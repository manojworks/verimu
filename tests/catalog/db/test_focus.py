"""Slice 6b against PostgreSQL: focus set and baseline draws (design §14.2, §14; spec
FR-05, FR-06, FR-60, AC-13)."""

from collections import Counter

import pytest
from sqlalchemy import func, select

from verimu.catalog import stages
from verimu.catalog.model.tables import (
    baseline_member,
    baseline_sample,
    focus_member,
    focus_set,
    review_item,
)
from verimu.catalog.popularity import focus as F
from verimu.catalog.registry.parameters import add_parameter_set, current_parameter_set
from verimu.catalog.registry.sources import add_source

from . import popularity_fixture as PF
from .test_lists import catalog, originals, recording_of  # noqa: F401  (fixture)


def small_parameters(engine, **over):
    with engine.begin() as conn:
        _, values = current_parameter_set(conn)
        add_parameter_set(conn, {**values, "P-11": 100,
                                 "P-10": {"total": 20, "popular": 10, "long_tail": 10},
                                 **over}, "test: a small focus set and baseline")


@pytest.fixture
def segmented(catalog, tmp_path):  # noqa: F811
    stages.ingest_lists(catalog, PF.write_lists(tmp_path / "lists.csv"))
    stages.lists_match(catalog)
    small_parameters(catalog)
    stages.segment(catalog)
    return catalog


def members_of(conn, version: int) -> dict[int, str]:
    set_id = conn.execute(select(focus_set.c.id).where(focus_set.c.version == version)
                          ).scalar_one()
    return stages.focus_members(conn, set_id)


def test_focus_draw_needs_segments_and_an_approval(catalog):  # noqa: F811
    with pytest.raises(stages.StageError, match="approval"):
        stages.focus_draw(catalog, 7, " ")
    with pytest.raises(stages.StageError, match="run `verimu catalog segment` first"):
        stages.focus_draw(catalog, 7, "product owner, test")


def test_focus_draw(segmented):
    """§14.2: originals only; every popular original; a seeded long-tail draw up to P-11;
    the stored rules and seed rebuild the same members (AC-13); never redrawn."""
    report = stages.focus_draw(segmented, 7, "product owner, test")
    assert (report["members"], report["popular"], report["drawn"]) == (100, 34, 66)
    assert sum(report["quotas"].values()) == 66
    with segmented.connect() as conn:
        members = members_of(conn, 1)
        orig = originals(conn)
        assert set(members) <= set(orig)                       # no remix or re-release
        assert {orig[r] for r, why in members.items() if why == "popular"} == PF.POPULAR
        row = conn.execute(select(focus_set)).one()
        assert row.rules["approval"] == "product owner, test" and row.seed == 7
        rebuilt = F.draw_focus(stages._focus_candidates(conn, row.rules["segment_run"]),
                               row.rules["P-11"], row.seed)
        assert rebuilt.members == members
    with pytest.raises(stages.StageError, match="never redrawn"):
        stages.focus_draw(segmented, 7, "product owner, test")


def test_focus_draw_stops_when_popular_exceeds_p11(catalog, tmp_path):  # noqa: F811
    stages.ingest_lists(catalog, PF.write_lists(tmp_path / "lists.csv"))
    stages.lists_match(catalog)
    small_parameters(catalog, **{"P-11": 20})
    stages.segment(catalog)
    with pytest.raises(stages.StageError, match="34 popular originals exceed P-11 \\(20\\)"):
        stages.focus_draw(catalog, 7, "product owner, test")
    with catalog.connect() as conn:
        assert conn.execute(select(func.count()).select_from(focus_set)).scalar_one() == 0


def test_focus_grows_without_removing_members(segmented, tmp_path):
    """FR-06: a new list makes songs popular; the new version adds them and keeps all."""
    stages.focus_draw(segmented, 7, "product owner, test")
    assert stages.focus_grow(segmented, "nothing new")["unchanged"]
    with segmented.begin() as conn:
        add_source(conn, name="list_aap_ki_farmaish", tier=None,
                   independence_group="vividh_bharati", usage_notes="Popularity only: test.",
                   evidence="test", changed_by="test")
    stages.ingest_lists(segmented, PF.write_lists(tmp_path / "new.csv", [
        PF._entry("Aap Ki Farmaish", 1, 15), PF._entry("Aap Ki Farmaish", 2, 20)]))
    stages.lists_match(segmented)
    stages.segment(segmented)
    with segmented.connect() as conn:
        v1 = members_of(conn, 1)
        new = {recording_of(conn, "o015"), recording_of(conn, "o020")}
    report = stages.focus_grow(segmented, "Aap Ki Farmaish added")
    assert report["version"] == 2 and report["added"] == len(new - set(v1))
    with segmented.connect() as conn:
        v2 = members_of(conn, 2)
        reason = conn.execute(select(focus_set.c.reason).where(focus_set.c.version == 2)
                              ).scalar_one()
    assert set(v1) <= set(v2) and new <= set(v2) and reason == "Aap Ki Farmaish added"


def test_baseline_draw(segmented):
    """§14 baseline workflow: P-10 split exactly; one band-3 item per record; members carry
    their frozen record and draw-time segment; same seed, same sample; never redrawn."""
    with pytest.raises(stages.StageError, match="focus draw"):
        stages.baseline_draw(segmented, 11)
    stages.focus_draw(segmented, 7, "product owner, test")
    report = stages.baseline_draw(segmented, 11)
    assert report["records"] == 20
    with segmented.connect() as conn:
        rows = conn.execute(select(baseline_member)).all()
        assert Counter(r.segment for r in rows) == {"popular": 10, "long_tail": 10}
        assert set(r.recording_id for r in rows) <= set(members_of(conn, 1))
        items = conn.execute(select(review_item).where(review_item.c.kind == "baseline")).all()
        assert len(items) == 20 and {i.band for i in items} == {3}
        assert {i.id for i in items} == {r.review_item_id for r in rows}
        assert all(i.target["sample_id"] == report["sample"] for i in items)
        assert conn.execute(select(baseline_sample.c.seed)).scalar_one() == 11
        segs = {r.recording_id: r.segment for r in stages._segment_rows(
            conn, report["segment_run"], set(members_of(conn, 1)))}
        again = F.draw_baseline(
            [F.Candidate(r.recording_id, r.segment, r.decade) for r in stages._segment_rows(
                conn, report["segment_run"], set(members_of(conn, 1)))],
            {"popular": 10, "long_tail": 10}, 11)
        assert {c.recording for c in again} == {r.recording_id for r in rows}
        assert all(segs[r.recording_id] == r.segment for r in rows)
        assert conn.execute(select(func.count()).select_from(focus_member)).scalar_one() == 100
    with pytest.raises(stages.StageError, match="never redrawn"):
        stages.baseline_draw(segmented, 11)
