"""Carrying the trial's popularity data and upload checks to the server (plan-m1 WP10,
slice 7a): a round trip between two catalogs built from the same source."""

import itertools

import pytest
from sqlalchemy import func, select, text, update

from verimu.catalog import db, stages, transfer
from verimu.catalog.model.tables import (
    decision,
    entity_origin,
    review_item,
    review_timer,
    source_snapshot,
    view_check,
)
from verimu.catalog.review import auth, timelog, viewcheck
from verimu.catalog.review.decisions import Evidence

from .conftest import create_catalog_db
from .test_lists import build_fixture_catalog

_n = itertools.count(1)


def new_catalog(admin_url, tmp_path, views: bool):
    n = next(_n)
    tag = f"{tmp_path.name[-8:]}_{n}".lower().replace("-", "_")
    engine = db.make_engine(create_catalog_db(admin_url, f"verimu_catalog_tx_{tag}")["app"])
    return build_fixture_catalog(admin_url, engine, tmp_path / f"c{n}",
                                 f"verimu_source_tx_{tag}", views=views)


def fake_search(query):
    return ["S" + str(abs(hash(query)) % 10**10).zfill(10)]


def fake_fetch(ids):
    return [{"id": i, "snippet": {"title": QUERIES.get(i, "x"), "channelTitle": "fan"},
             "statistics": {"viewCount": "400000"}} for i in ids]


QUERIES: dict[str, str] = {}


def searching(query):
    ids = fake_search(query)
    QUERIES[ids[0]] = query                  # the upload's title names the song and film
    return ids


def keyed_checks(engine):
    with engine.connect() as conn:
        rows = conn.execute(
            select(entity_origin.c.natural_key, view_check.c.verdict,
                   view_check.c.curator_views, decision.c.seconds_spent, decision.c.created_at)
            .join(entity_origin, (entity_origin.c.entity_id == view_check.c.recording_id)
                  & (entity_origin.c.entity_type == "recording"))
            .join(decision, decision.c.id == view_check.c.decision_id)).all()
    return sorted(tuple(r) for r in rows)


def test_trial_round_trip(admin_url, tmp_path):
    trial = new_catalog(admin_url, tmp_path, views=True)
    stages.views_sample(trial, 30, 5)
    stages.views_search(trial, searching, fake_fetch, limit=100)
    assert stages.views_checks(trial, 6) == 6
    with trial.begin() as conn:
        asha = auth.add_curator(conn, "asha", "correct horse").id
        items = conn.execute(select(review_item.c.id).where(review_item.c.kind == "view_check")
                             .order_by(review_item.c.id)).scalars().all()
        timer = timelog.open_timer(conn, items[0], asha)
        conn.execute(update(review_timer).where(review_timer.c.id == timer)
                     .values(last_beat_at=text("now() - interval '200 seconds'")))
        cite = Evidence("citation", "YouTube search")
        viewcheck.decide_views(conn, items[0], asha, "accept", cite, timer_id=timer)
        viewcheck.decide_views(conn, items[1], asha, "enter", cite, "2.5M",
                               "https://www.youtube.com/watch?v=abcdefghijk")
        viewcheck.decide_views(conn, items[2], asha, "unknown", Evidence("none"))
        viewcheck.decide_views(conn, items[3], asha, "accept", cite)

    path = tmp_path / "trial-export.json.gz"
    with trial.connect() as conn:
        exported = transfer.export_trial(conn, path)
        views_hash = conn.execute(select(source_snapshot.c.content_hash).where(
            source_snapshot.c.adapter_version.like("youtube_views-%"))).scalar_one()
    assert exported["checks"] == 4 and exported["seconds"] == 200
    assert exported["sample_songs"] == 30

    server = new_catalog(admin_url, tmp_path, views=False)
    with pytest.raises(transfer.TransferError, match="no active curator account named 'asha'"):
        transfer.import_trial(server, path)
    with server.begin() as conn:
        auth.add_curator(conn, "asha", "another password")
    report = transfer.import_trial(server, path)
    assert report["checks_imported"] == 4 and report["seconds_imported"] == 200
    assert keyed_checks(server) == keyed_checks(trial)          # times kept, keyed by song

    with trial.connect() as t, server.connect() as s:
        mt, ms = viewcheck.as_dict(viewcheck.metrics(t)), viewcheck.as_dict(viewcheck.metrics(s))
        assert {k: v for k, v in mt.items() if k != "open"} == \
            {k: v for k, v in ms.items() if k != "open"}
        assert s.execute(select(source_snapshot.c.content_hash).where(
            source_snapshot.c.adapter_version.like("youtube_views-%"))).scalar_one() == views_hash
        keys_q = select(entity_origin.c.entity_id, entity_origin.c.natural_key)
        keys_t, keys_s = dict(t.execute(keys_q).all()), dict(s.execute(keys_q).all())
        assert sorted(keys_t[e["recording"]] for e in stages.latest_sample(t)) == \
            sorted(keys_s[e["recording"]] for e in stages.latest_sample(s))
        assert set(keys_s[r] for r in stages.trial.searches(s)) == \
            set(keys_t[r] for r in stages.trial.searches(t))

    # Open checks are recreated on the server, never for songs already checked.
    rest_on_trial = stages.views_checks(trial, 100)
    assert stages.views_checks(server, 100) == rest_on_trial + 2

    again = transfer.import_trial(server, path)
    assert again["checks_imported"] == 0 and again["checks_already_imported"] == 4
    assert all(s["unchanged"] for s in again["snapshots"])
    with server.connect() as conn:
        assert conn.execute(select(func.count()).select_from(view_check)).scalar_one() == 4
    trial.dispose()
    server.dispose()


def test_import_needs_a_frozen_seeded_catalog(fresh_catalog, tmp_path):
    path = tmp_path / "x.json.gz"
    import gzip
    import json

    with gzip.open(path, "wt") as f:
        json.dump({"format": transfer.FORMAT, "exported_at": "", "frozen": [],
                   "snapshots": [], "checks": []}, f)
    with pytest.raises(transfer.TransferError, match="No frozen baseline"):
        transfer.import_trial(fresh_catalog, path)
    with gzip.open(path, "wt") as f:
        json.dump({"format": "other"}, f)
    with pytest.raises(transfer.TransferError, match="not a trial export"):
        transfer.import_trial(fresh_catalog, path)
