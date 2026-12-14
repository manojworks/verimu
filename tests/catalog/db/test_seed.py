"""The seed (design §5.6, WP7), run with the reviewed mapping in config/source_mapping.yaml."""

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, func, select, text
from typer.testing import CliRunner

from verimu.catalog import stages
from verimu.catalog.config import get_settings
from verimu.catalog.model.tables import (
    comparison_key,
    entity_origin,
    field_value,
    field_value_check,
    field_value_source,
)
from verimu.catalog.normalize import KEY_VERSION
from verimu.catalog.normalize import comparison_key as make_key
from verimu.catalog.seed.mapping import MappingError, load_mapping
from verimu.catalog.seed.seed import SeedError
from verimu.cli import app

from .seed_data import MAPPING_PATH, build_seeded


@pytest.fixture
def mapping():
    return load_mapping(MAPPING_PATH)


@pytest.fixture
def frozen(fresh_catalog, seed_source_url, tmp_path) -> Iterator[Engine]:
    """A catalog holding a frozen baseline of the test source and lyrics."""
    build_seeded(fresh_catalog, seed_source_url, tmp_path, seed=False)
    yield fresh_catalog


def current(conn, song_id: str, fld: str):
    """The current seeded value of a recording field, or None."""
    rec = conn.execute(select(entity_origin.c.entity_id).where(
        entity_origin.c.entity_type == "recording",
        entity_origin.c.natural_key == f"public.songs:{song_id}")).scalar_one()
    return conn.execute(select(field_value).where(
        field_value.c.entity_type == "recording", field_value.c.entity_id == rec,
        field_value.c.field == fld)).one_or_none()


def checks(conn, value_id: int) -> dict[str, tuple[str, dict]]:
    return {r.check_name: (r.result, r.evidence) for r in conn.execute(
        select(field_value_check).where(field_value_check.c.field_value_id == value_id))}


def person_id(conn, name: str) -> int:
    return conn.execute(select(entity_origin.c.entity_id).where(
        entity_origin.c.entity_type == "person",
        entity_origin.c.natural_key == name)).scalar_one()


def counts(conn) -> dict[str, int]:
    tables = ("recording", "person", "album", "field_value", "field_value_source",
              "field_value_check", "comparison_key", "entity_origin")
    return {t: conn.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() for t in tables}


def test_seed_creates_entities_and_proposed_values(frozen, mapping):
    report = stages.seed(frozen, mapping)

    assert report["created"] == {"recording": 6, "person": 11, "album": 5}
    assert report["skipped"]["title_devanagari_roman"]["examples"] == ["s3"]
    assert report["skipped"]["release_year_out_of_range"]["examples"] == ["s6"]
    assert report["checks_failed"] == {"lyrics_roman.db_cross_check": 3,
                                       "lyrics_roman.nul_bytes": 1,
                                       "title_devanagari.title_script": 1}
    assert report["lyrics_orphans"] == {"roman": 1, "devanagari": 0}

    with frozen.connect() as conn:
        # AC-06 fields: every value is proposed, from the seed, with a source.
        rows = conn.execute(select(field_value)).all()
        assert {(r.status, r.method, r.method_version) for r in rows} == {
            ("proposed", "source_seed", "mapping-2")}
        unsourced = conn.execute(
            select(func.count()).select_from(field_value)
            .where(~field_value.c.id.in_(select(field_value_source.c.field_value_id)))
        ).scalar_one()
        assert unsourced == 0

        # Titles: Devanagari proposed; mixed proposed and flagged; Roman-only skipped.
        assert current(conn, "s1", "title_devanagari").value == "लग जा गले"
        mixed = current(conn, "s4", "title_devanagari")
        assert mixed.script == "mixed"
        assert checks(conn, mixed.id)["title_script"][0] == "fail"
        assert current(conn, "s3", "title_devanagari") is None
        assert current(conn, "s2", "title_roman").value == "Naina Barse"  # spaces collapsed

        # Credits: one person per distinct spelling, in source order, never split.
        lata = person_id(conn, "Lata Mangeshkar")
        assert current(conn, "s1", "singers").value == {"persons": [lata],
                                                        "order_status": "unspecified"}
        assert current(conn, "s2", "singers").value["persons"] == [lata]  # trimmed
        assert current(conn, "s4", "singers").value["persons"] == [
            person_id(conn, "Mohammed Rafi"), person_id(conn, "Sushma Shrestha")]
        assert current(conn, "s5", "music_director").value["persons"] == [
            person_id(conn, "Simon & Diamond")]
        assert current(conn, "s5", "singers") is None  # empty list: no value
        lata_name = conn.execute(select(field_value.c.id).where(
            field_value.c.entity_type == "person", field_value.c.entity_id == lata)).scalar_one()
        lata_sources = conn.execute(select(func.count()).where(
            field_value_source.c.field_value_id == lata_name)).scalar_one()
        assert lata_sources == 2

        # Albums: same name and year shared; a different year is a different album.
        assert (current(conn, "s1", "album").value == current(conn, "s2", "album").value)
        assert current(conn, "s5", "album").value != current(conn, "s6", "album").value
        assert current(conn, "s6", "release_year") is None

        # Categories are subjective tags; the scraped page is the origin.
        cats = current(conn, "s1", "categories")
        assert cats.value == ["Romantic Songs", "Sad Songs"]
        assert checks(conn, cats.id)["subjective"][0] == "not_checkable"
        assert current(conn, "s3", "source_page").value.startswith("https://www.hindilyrics4u")
        assert current(conn, "s5", "source_page") is None

        # Lyrics: the files are master; the database is a cross-check.
        s1 = current(conn, "s1", "lyrics_roman")
        assert s1.value == "Lag ja gale\n" and checks(conn, s1.id)["db_cross_check"][0] == "pass"
        deva = current(conn, "s1", "lyrics_devanagari")
        assert deva.script == "devanagari"
        assert checks(conn, deva.id)["db_cross_check"][0] == "pass"  # BOM and CRLF ignored
        s2 = checks(conn, current(conn, "s2", "lyrics_roman").id)["db_cross_check"]
        assert s2[0] == "fail" and s2[1]["reason"] == "differs"
        assert s2[1]["whitespace_only"] is False
        s3 = current(conn, "s3", "lyrics_roman")
        assert s3.value == "Dum maro dum"
        assert checks(conn, s3.id)["db_cross_check"][1]["reason"] == "missing_file"
        s4 = checks(conn, current(conn, "s4", "lyrics_roman").id)["db_cross_check"]
        assert s4[1]["reason"] == "missing_in_db"
        s4_value = current(conn, "s4", "lyrics_roman")
        assert s4_value.value == "Kya hua tera wada\n"
        assert checks(conn, s4_value.id)["nul_bytes"] == ("fail", {"path": "s4.txt",
                                                                   "removed": 1})

        # Comparison keys: stored for titles, albums and names; both scripts meet.
        keys = {r[0]: r[1] for r in conn.execute(
            select(field_value.c.value, comparison_key.c.key)
            .join(comparison_key, comparison_key.c.field_value_id == field_value.c.id)
            .where(comparison_key.c.key_version == KEY_VERSION,
                   field_value.c.field.in_(["title_roman", "title_devanagari"])))}
        assert keys["Lag Ja Gale"] == make_key("Lag Ja Gale") == keys["लग जा गले"]
        assert conn.execute(select(func.count()).select_from(comparison_key)).scalar_one() == (
            6 + 3 + 5 + 11)  # Roman titles, proposed Devanagari titles, albums, persons


def test_seed_is_idempotent(frozen, mapping):
    stages.seed(frozen, mapping)
    with frozen.connect() as conn:
        before = counts(conn)
    report = stages.seed(frozen, mapping)
    assert report["created"] == {} and report["values"] == {}
    assert report["already_present"] == before["field_value"] - 11 - 5  # minus name values
    with frozen.connect() as conn:
        assert counts(conn) == before


def test_seed_needs_a_frozen_baseline(fresh_catalog, mapping):
    with pytest.raises(SeedError, match="frozen baseline"):
        stages.seed(fresh_catalog, mapping)
    with fresh_catalog.connect() as conn:
        status = conn.execute(text("SELECT status FROM pipeline_run")).scalar_one()
    assert status == "failed"


def test_unreviewed_mapping_is_refused(tmp_path):
    draft = tmp_path / "mapping.yaml"
    draft.write_text(MAPPING_PATH.read_text().replace("reviewed: true", "reviewed: false"))
    with pytest.raises(MappingError, match="not been reviewed"):
        load_mapping(draft)
    assert load_mapping(draft, require_reviewed=False).version == 2


def test_seed_command(frozen, monkeypatch):
    monkeypatch.setenv("VERIMU_CATALOG_DB_URL", frozen.url.render_as_string(hide_password=False))
    monkeypatch.setenv("VERIMU_MAPPING_PATH", str(MAPPING_PATH))
    get_settings.cache_clear()
    try:
        result = CliRunner().invoke(app, ["catalog", "seed"])
    finally:
        get_settings.cache_clear()
    assert result.exit_code == 0, result.output
    assert "recording: 6 created" in result.output
    assert "skipped title_devanagari_roman: 1" in result.output
