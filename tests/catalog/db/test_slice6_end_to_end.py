"""Slice 6 end to end on the fixture: ingest lists, match, segment, focus draw, baseline draw,
then label records. Two catalogs built the same way with the same seeds must give the same
segments, focus set and baseline sample (rule 10, AC-13)."""

import itertools

from sqlalchemy import select

from verimu.catalog import db, stages
from verimu.catalog.model.tables import (
    baseline_label,
    baseline_member,
    entity_origin,
    focus_member,
    popularity,
    review_item,
)
from verimu.catalog.registry.parameters import add_parameter_set, current_parameter_set
from verimu.catalog.review import auth
from verimu.catalog.review import baseline as B

from . import popularity_fixture as F
from .conftest import create_catalog_db
from .test_lists import build_fixture_catalog

_n = itertools.count(1)


def run_pipeline(admin_url, tmp_path):
    n = next(_n)
    urls = create_catalog_db(admin_url, f"verimu_catalog_e2e_{tmp_path.name[-8:]}_{n}"
                             .lower().replace("-", "_"))
    engine = db.make_engine(urls["app"])
    build_fixture_catalog(admin_url, engine, tmp_path / f"run{n}",
                          f"verimu_source_e2e_{tmp_path.name[-8:]}_{n}".lower().replace("-", "_"))
    stages.ingest_lists(engine, F.write_lists(tmp_path / f"lists{n}.csv"))
    stages.lists_match(engine)
    with engine.begin() as conn:
        _, values = current_parameter_set(conn)
        add_parameter_set(conn, {**values, "P-11": 120,
                                 "P-10": {"total": 30, "popular": 15, "long_tail": 15}},
                          "test: fixture-sized focus set and baseline")
    stages.segment(engine)
    stages.focus_draw(engine, 2027, "product owner, test")
    stages.baseline_draw(engine, 42)
    return engine


def keyed(engine):
    """Segments, focus members and baseline members by source key, not catalog id."""
    with engine.connect() as conn:
        key = dict(conn.execute(select(entity_origin.c.entity_id, entity_origin.c.natural_key)
                                .where(entity_origin.c.entity_type == "recording")).all())
        segments = {(key[r.recording_id], r.segment, r.list_score, r.views)
                    for r in conn.execute(select(popularity))}
        focus = {(key[r.recording_id], r.reason) for r in conn.execute(select(focus_member))}
        sample = {(key[r.recording_id], r.segment, r.decade)
                  for r in conn.execute(select(baseline_member))}
    return segments, focus, sample


def test_slice6_end_to_end_is_reproducible(admin_url, tmp_path):
    a = run_pipeline(admin_url, tmp_path)
    b = run_pipeline(admin_url, tmp_path)
    try:
        ka, kb = keyed(a), keyed(b)
        assert ka == kb
        segments, focus, sample = ka
        assert len(focus) == 120 and len(sample) == 30
        assert sum(1 for _, s, _ in sample if s == "popular") == 15

        # Label three records, as a curator would.
        with a.begin() as conn:
            curator = auth.add_curator(conn, "asha", "correct horse").id
            items = conn.execute(select(review_item.c.id).where(review_item.c.kind == "baseline")
                                 .order_by(review_item.c.id).limit(3)).scalars().all()
            for item in items:
                B.decide(conn, item, curator, {
                    **{f"action_{f.name}": "confirm" for f in B.FIELDS},
                    "action_lyricist": "unknown", "action_actors": "absent",
                    "action_categories": "unknown", "action_lyrics_roman": "unknown",
                    "action_lyrics_devanagari": "unknown",
                    "evidence_kind": "citation",
                    "citation": "HFGK"})
        with a.connect() as conn:
            assert len(conn.execute(select(baseline_label)).all()) == 3 * len(B.FIELDS)
    finally:
        a.dispose()
        b.dispose()
