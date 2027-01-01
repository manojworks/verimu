"""Slice 6a against PostgreSQL: list ingest, matching, segments and the list trial cut
(design §14.1 steps 2-6). Expected counts are worked out by hand in popularity_fixture."""

import csv

import pytest
from sqlalchemy import func, select, text

from verimu.catalog import stages
from verimu.catalog.adapters import pg_source
from verimu.catalog.model.tables import (
    entity_origin,
    popularity,
    popularity_match,
    source_snapshot,
)
from verimu.catalog.registry.parameters import add_parameter_set, current_parameter_set
from verimu.catalog.registry.sources import add_source
from verimu.catalog.seed.mapping import load_mapping

from . import popularity_fixture as F
from .conftest import create_source_db
from .seed_data import MAPPING_PATH


def build_fixture_catalog(admin_url, engine, folder, name: str, views: bool = True):
    """Ingest the fixture source and lyrics, freeze, seed and (by default) ingest the view
    counts."""
    url = create_source_db(admin_url, name, F.source_sql())
    mapping = load_mapping(MAPPING_PATH)
    src = pg_source.make_source_engine(url)
    stages.ingest_pg(engine, src, mapping.raw)
    src.dispose()
    folder.mkdir(parents=True, exist_ok=True)
    roman, deva = F.lyrics_folders(folder)
    stages.ingest_lyrics(engine, "roman", roman, None)
    stages.ingest_lyrics(engine, "devanagari", deva, None)
    stages.freeze(engine)
    stages.seed(engine, mapping)
    if views:
        stages.ingest_views(engine, F.fake_fetch)
    return engine


@pytest.fixture
def catalog(admin_url, fresh_catalog, tmp_path):
    return build_fixture_catalog(admin_url, fresh_catalog, tmp_path, "verimu_source_lists_"
                                 + tmp_path.name[-12:].lower().replace("-", "_"))


def recording_of(conn, song_key: str) -> int:
    return conn.execute(select(entity_origin.c.entity_id).where(
        entity_origin.c.entity_type == "recording",
        entity_origin.c.natural_key == f"public.songs:{song_key}")).scalar_one()


def originals(conn) -> dict[int, int]:
    """Recording id -> fixture index, for the 250 originals."""
    return {recording_of(conn, f"o{i:03d}"): i for i in F.ORIGINALS}


def snapshot_count(conn) -> int:
    return conn.execute(select(func.count()).select_from(source_snapshot)).scalar_one()


def test_ingest_lists_snapshots_each_list_and_keeps_bad_rows(catalog, tmp_path):
    """§14.1 step 2: one snapshot per list; bad rows reported, not dropped; a rerun on the
    same file creates nothing new (rule 10)."""
    path = F.write_lists(tmp_path / "lists.csv")
    report = stages.ingest_lists(catalog, path)
    assert {n: (x["entries"], x["bad_rows"]) for n, x in report["lists"].items()} == {
        n: (x["entries"], x["bad"]) for n, x in F.EXPECTED_ENTRIES.items()}
    assert sorted((b["list"], b["entry_no"]) for b in report["bad_rows"]) == [
        ("Bhoole Bisre Geet", 98), ("Purani Filmon Ka Sangeet", 21)]
    with catalog.connect() as conn:
        before = snapshot_count(conn)
    again = stages.ingest_lists(catalog, path)
    assert all(x["unchanged"] for x in again["lists"].values())
    with catalog.connect() as conn:
        assert snapshot_count(conn) == before


def test_ingest_refuses_an_unregistered_list(catalog, tmp_path):
    path = F.write_lists(tmp_path / "x.csv", [F._entry("Vividh Bharati Special", 1, 0)])
    with pytest.raises(stages.StageError, match="list_vividh_bharati_special"):
        stages.ingest_lists(catalog, path)


def test_ingest_refuses_a_repeated_entry_number(catalog, tmp_path):
    path = F.write_lists(tmp_path / "x.csv", [F._entry("Chhaya Geet", 1, 0),
                                              F._entry("Chhaya Geet", 1, 5)])
    with pytest.raises(stages.StageError, match="entry 1 repeats line 2"):
        stages.ingest_lists(catalog, path)


def test_match_stores_clear_matches_once(catalog, tmp_path):
    """§14.1 step 3: clear matches are stored; ambiguous, weak and bad entries count for
    nothing; a remix entry matches the remix; a Devanagari title matches; a misspelt film
    below P-05 matches by the list rules at P-15 (slice 8b); a rerun stores nothing new."""
    stages.ingest_lists(catalog, F.write_lists(tmp_path / "lists.csv"))
    report = stages.lists_match(catalog)
    assert report["per_list"] == F.EXPECTED_ENTRIES
    assert report["new_matches"] == 27 and len(report["ambiguous"]) == 1
    assert report["list_threshold"] == 0.90 and report["matcher"] == "list-matcher-3"
    with catalog.connect() as conn:
        matched = set(conn.execute(select(popularity_match.c.recording_id)).scalars())
        assert recording_of(conn, "r130") in matched           # the remix entry
        assert recording_of(conn, "o180") in matched           # the Devanagari entry
        assert recording_of(conn, "o140") in matched           # misspelt film, P-15
        assert not {recording_of(conn, "o200"), recording_of(conn, "o201")} & matched
    assert stages.lists_match(catalog)["new_matches"] == 0


def test_dry_run_writes_nothing_and_shows_the_new_matches(catalog, tmp_path):
    """Slice 11a: a dry run stores no match and records no run. It reports what a real run
    would store, with the sample for the spot check, and the same inputs give the same
    report (rule 10)."""
    stages.ingest_lists(catalog, F.write_lists(tmp_path / "lists.csv"))
    with catalog.connect() as conn:
        runs = conn.execute(text("select count(*) from pipeline_run")).scalar_one()
    dry = stages.lists_match(catalog, dry_run=True)
    with catalog.connect() as conn:
        assert conn.execute(select(func.count()).select_from(popularity_match)).scalar_one() == 0
        assert conn.execute(text("select count(*) from pipeline_run")).scalar_one() == runs
    assert dry["dry_run"] and dry["matcher"] == "list-matcher-3"
    assert dry["per_list"] == F.EXPECTED_ENTRIES and dry["new_matches"] == 27
    assert len(dry["sample"]) == min(stages.DRY_RUN_SAMPLE, dry["new_distinct"])
    assert all(m["songs"] and m["songs"][0]["title"] for m in dry["sample"])
    assert stages.lists_match(catalog, dry_run=True) == dry
    assert stages.lists_match(catalog)["new_matches"] == dry["new_matches"]
    assert stages.lists_match(catalog, dry_run=True)["new_matches"] == 0


def latest_rows(conn):
    run = conn.execute(select(func.max(popularity.c.run_id))).scalar_one()
    return conn.execute(select(popularity).where(popularity.c.run_id == run)).all()


def test_segment_writes_the_signed_off_cut(catalog, tmp_path):
    """§14.1 step 5: popular by views or by two or more lists; every recording of a popular
    song is popular; the watch list holds exactly the single-list songs; a rerun on the same
    inputs writes nothing."""
    stages.ingest_lists(catalog, F.write_lists(tmp_path / "lists.csv"))
    stages.lists_match(catalog)
    report = stages.segment(catalog)
    with catalog.connect() as conn:
        orig = originals(conn)
        rows = latest_rows(conn)
        assert len(rows) == 250 + len(F.REMIXES) + len(F.REISSUES)
        by_rec = {r.recording_id: r for r in rows}
        popular = {orig[r.recording_id] for r in rows
                   if r.is_original and r.segment == "popular"}
        assert popular == F.POPULAR
        assert {orig[r.recording_id] for r in rows if r.is_original and r.popular_by_lists} \
            == F.POPULAR_BY_LISTS
        assert {orig[r.recording_id]: r.list_score for r in rows
                if r.is_original and r.list_score} == F.LIST_SCORE
        remix = by_rec[recording_of(conn, "r130")]
        assert remix.segment == "popular" and not remix.is_original
        assert remix.song_id == by_rec[recording_of(conn, "o130")].song_id
        assert by_rec[recording_of(conn, "o130")].views == 1_010_000
        watch = conn.execute(text("SELECT DISTINCT song_id FROM catalog.popularity_watch_list"))
        assert {orig[s] for s in watch.scalars()} == F.WATCH_LIST
        assert sum(r.is_original for r in rows) == 250
    total = report["per_decade"][-1]
    assert (total["songs"], total["popular"], total["long-tail"], total["watch list"]) == (
        250, 34, 216, 8)
    assert report["popular_originals"] == 34 and not report["popular_exceeds_P11"]

    again = stages.segment(catalog)
    assert again["unchanged"] and again["same_as_run"] == rows[0].run_id
    with catalog.connect() as conn:
        assert conn.execute(select(func.count()).select_from(popularity)).scalar_one() \
            == len(rows)


def test_adding_a_list_only_adds_popular_songs(catalog, tmp_path):
    """§14.1 'Adding lists later': watch-list songs a new list confirms become popular;
    no song leaves the popular segment."""
    stages.ingest_lists(catalog, F.write_lists(tmp_path / "lists.csv"))
    stages.lists_match(catalog)
    stages.segment(catalog)
    with catalog.begin() as conn:
        add_source(conn, name="list_aap_ki_farmaish", tier=None,
                   independence_group="vividh_bharati",
                   usage_notes="Popularity only: test list.", evidence="test", changed_by="test")
    stages.ingest_lists(catalog, F.write_lists(tmp_path / "new.csv", [
        F._entry("Aap Ki Farmaish", 1, 15), F._entry("Aap Ki Farmaish", 2, 20)]))
    stages.lists_match(catalog)
    stages.segment(catalog)
    with catalog.connect() as conn:
        orig = originals(conn)
        popular = {orig[r.recording_id] for r in latest_rows(conn)
                   if r.is_original and r.segment == "popular"}
    assert popular == F.POPULAR | {15, 20}


def test_segment_trial_reports_lists_and_writes_nothing(catalog, tmp_path):
    """D-1 §6 trial cut: per decade and per list figures for the product owner; nothing is
    written to the catalog. A popular count above P-11 is flagged (FR-05)."""
    stages.ingest_lists(catalog, F.write_lists(tmp_path / "lists.csv"))
    out = tmp_path / "trial"
    report = stages.segment_trial(catalog, out)["lists"]
    assert report["entries"] == F.EXPECTED_ENTRIES
    assert report["popular_originals"] == 34 and not report["popular_exceeds_P11"]
    with catalog.connect() as conn:
        assert conn.execute(select(func.count()).select_from(popularity)).scalar_one() == 0
        assert conn.execute(select(func.count()).select_from(popularity_match)).scalar_one() == 0
    rows = list(csv.DictReader((out / "lists_per_decade.csv").open(encoding="utf-8")))
    assert [r["decade"] for r in rows] == ["1930s", "1940s", "1950s", "1960s", "1970s",
                                           "1980s", "unknown", "total"]
    assert (rows[-1]["popular"], rows[-1]["long-tail"], rows[-1]["on 1 lists"]) == (
        "34", "216", "8")
    watch = list(csv.DictReader((out / "watch_list.csv").open(encoding="utf-8")))
    assert len(watch) == 8
    ranked = list(csv.DictReader((out / "popular_ranked.csv").open(encoding="utf-8")))
    assert len(ranked) == 34 and ranked[0]["by views"] == ranked[0]["by lists"] == "True"
    unmatched = (out / "unmatched_entries.csv").read_text(encoding="utf-8")
    assert "Koi Aur Geet" in unmatched and "19x5" in unmatched
    assert "Yeh Raat" in (out / "ambiguous_entries.csv").read_text(encoding="utf-8")

    with catalog.begin() as conn:
        _, values = current_parameter_set(conn)
        add_parameter_set(conn, {**values, "P-11": 30}, "test: a small focus set")
    assert stages.segment_trial(catalog, tmp_path / "t2")["lists"]["popular_exceeds_P11"]
