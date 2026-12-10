"""Survey, ingest and freeze against a synthetic source database (design §4; WP3 to WP5)."""

import base64
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from sqlalchemy import Engine, create_engine, exc, select, text
from typer.testing import CliRunner

from verimu.catalog import stages
from verimu.catalog.adapters import pg_source, survey
from verimu.catalog.config import get_settings
from verimu.catalog.history.snapshots import SnapshotError, frozen_snapshots
from verimu.catalog.model.tables import pipeline_run, source_record
from verimu.cli import app

SOURCE_PASSWORD = "reader-test"

# A cut-down copy of the real source table's shape (design §1).
SOURCE_SQL = """
CREATE TABLE public.songs (
    song_id varchar PRIMARY KEY,
    song_title_en varchar,
    song_title_dn varchar,
    singers varchar[],
    music_directors varchar[],
    lyricist varchar[],
    actors varchar[],
    album varchar,
    release_year smallint,
    categories varchar[],
    lyrics_text_en text,
    lyrics_text_dn text,
    updated_at timestamptz
);
INSERT INTO public.songs VALUES
 ('a1', 'Lag Ja Gale', 'लग जा गले', '{Lata Mangeshkar}', '{Madan Mohan}',
  '{Raja Mehdi Ali Khan}', '{Sadhana}', 'Woh Kaun Thi', 1964, '{Romantic Songs}',
  'Lag ja gale ki phir ye haseen raat ho na ho', 'लग जा गले कि फिर ये हसीं रात हो न हो',
  '2024-01-02 03:04:05+00'),
 ('a2', 'Mere Sapnon Ki Rani', 'मेरे सपनों की रानी', '{Kishore Kumar}', '{R. D. Burman}',
  '{Anand Bakshi}', NULL, 'Aradhana', 1969, NULL, 'Mere sapnon ki rani kab aayegi tu', NULL,
  NULL),
 ('a3', 'Untitled', NULL, '{}', NULL, NULL, NULL, '', NULL, NULL, NULL, NULL, NULL);
CREATE TABLE public.notes (id int PRIMARY KEY, note text);
INSERT INTO public.notes VALUES (1, 'not a song table');
"""


@pytest.fixture(scope="module")
def source_url(admin_url) -> str:
    """A source database with a read-only account, like the real one."""
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.exec_driver_sql("CREATE DATABASE verimu_source")
        conn.exec_driver_sql(f"CREATE ROLE source_reader LOGIN PASSWORD '{SOURCE_PASSWORD}'")
    admin.dispose()
    owner = create_engine(admin_url.set(database="verimu_source"), isolation_level="AUTOCOMMIT")
    with owner.connect() as conn:
        conn.connection.driver_connection.execute(SOURCE_SQL)
        conn.exec_driver_sql("GRANT SELECT ON ALL TABLES IN SCHEMA public TO source_reader")
    owner.dispose()
    return admin_url.set(database="verimu_source", username="source_reader",
                         password=SOURCE_PASSWORD).render_as_string(hide_password=False)


@pytest.fixture
def source(source_url) -> Iterator[Engine]:
    engine = pg_source.make_source_engine(source_url)
    yield engine
    engine.dispose()


@pytest.fixture
def mapping(source) -> dict:
    with source.connect() as conn:
        songs = survey.survey_table(conn, pg_source.TableName("public", "songs"))
    drafted, _ = survey.draft_mapping(songs)
    return drafted


def lyrics_folders(tmp_path: Path) -> tuple[Path, Path]:
    roman, deva = tmp_path / "roman", tmp_path / "devanagari"
    roman.mkdir()
    deva.mkdir()
    (roman / "a1.txt").write_text("Lag ja gale ki phir ye haseen raat ho na ho\n")
    (roman / "a1.lyrics").write_text("a second copy with another suffix\n")
    (roman / "a2.txt").write_bytes(b"Mere sapnon ki rani \xff\xfe kab aayegi tu\n")
    (roman / "a3.txt").write_text("   \n")
    (roman / "zz99.txt").write_text("a song the database does not have\n")
    (roman / ".DS_Store").write_bytes(b"\x00\x01")
    (deva / "a1.txt").write_text("\ufeffलग जा गले कि फिर ये हसीं रात हो न हो\n", encoding="utf-8")
    return roman, deva


# Survey ----------------------------------------------------------------------------------

def test_survey_drafts_the_mapping(source):
    with source.connect() as conn:
        tables = [survey.survey_table(conn, t) for t in survey.list_tables(conn)]
        facts = survey.server_facts(conn)
    songs = next(t for t in tables if t.table.name == "songs")
    assert songs.rows == 3 and songs.primary_key == ["song_id"]
    filled = {c.name: c.filled for c in songs.columns}
    assert filled["song_title_dn"] == 2 and filled["singers"] == 2 and filled["album"] == 2

    mapping, warnings = survey.draft_mapping(songs)
    assert mapping["reviewed"] is False and mapping["tables"] == ["public.songs"]
    columns = {f: spec["column"] for f, spec in mapping["fields"].items()}
    assert columns == {
        "title_roman": "song_title_en", "title_devanagari": "song_title_dn",
        "album": "album", "release_year": "release_year", "singers": "singers",
        "music_director": "music_directors", "lyricist": "lyricist",
        "on_screen_performers": "actors", "lyrics_roman": "lyrics_text_en",
        "lyrics_devanagari": "lyrics_text_dn", "categories": "categories",
    }
    assert mapping["fields"]["singers"]["type"] == "list"
    assert mapping["unmapped"] == ["updated_at"]
    assert warnings == []
    assert facts["Read-only session"] == "on"
    assert "| song_title_dn | character varying | 2 (67%)" in survey.report_markdown(
        facts, tables, warnings)


# Ingest of the source database ----------------------------------------------------------------

def test_ingest_pg_snapshots_every_row(fresh_catalog, source, mapping):
    first = stages.ingest_pg(fresh_catalog, source, mapping)
    assert first.record_count == 3
    with fresh_catalog.connect() as conn:
        rows = conn.execute(select(source_record.c.source_record_key, source_record.c.payload)
                            .where(source_record.c.snapshot_id == first.id)
                            .order_by(source_record.c.id)).all()
        run = conn.execute(select(pipeline_run).order_by(pipeline_run.c.id.desc())).first()
    assert [r[0] for r in rows] == ["public.songs:a1", "public.songs:a2", "public.songs:a3"]
    a1 = rows[0][1]
    assert a1["singers"] == ["Lata Mangeshkar"] and a1["release_year"] == 1964
    assert a1["song_title_dn"] == "लग जा गले"
    assert a1["updated_at"].startswith("2024-01-02T03:04:05")
    assert run.stage == "ingest_pg" and run.status == "succeeded"
    assert run.snapshot_ids == [first.id] and run.report["records"] == 3

    second = stages.ingest_pg(fresh_catalog, source, mapping)
    assert second.id != first.id
    assert second.content_hash == first.content_hash  # same data, same hash


def test_source_session_is_read_only(source):
    conn = pg_source.read_only_snapshot_connection(source)
    try:
        with pytest.raises(exc.DBAPIError, match="read-only transaction"):
            conn.execute(text("CREATE TABLE public.should_fail (x int)"))
    finally:
        conn.rollback()
        conn.close()


def test_failed_ingest_leaves_no_snapshot_and_a_failed_run(fresh_catalog, source):
    with pytest.raises(exc.DBAPIError):
        stages.ingest_pg(fresh_catalog, source, {"tables": ["public.missing"]})
    with fresh_catalog.connect() as conn:
        run = conn.execute(select(pipeline_run).order_by(pipeline_run.c.id.desc())).first()
        snapshots = conn.execute(text("SELECT count(*) FROM source_snapshot")).scalar_one()
    assert run.status == "failed" and "missing" in run.report["error"]
    assert snapshots == 0


# Ingest of the lyrics folders --------------------------------------------------------------

def test_ingest_lyrics_records_problems(fresh_catalog, source, mapping, tmp_path):
    stages.ingest_pg(fresh_catalog, source, mapping)
    known = stages.song_keys(fresh_catalog, mapping["song_table"])
    assert known == {"a1", "a2", "a3"}
    roman, deva = lyrics_folders(tmp_path)

    summary, report = stages.ingest_lyrics(fresh_catalog, "roman", roman, known)
    assert summary.record_count == 5
    assert report["skipped_hidden"]["examples"] == [".DS_Store"]
    assert report["unexpected_suffix"]["examples"] == ["a1.lyrics"]
    assert report["invalid_utf8"]["examples"] == ["a2.txt"]
    assert report["empty"]["examples"] == ["a3.txt"]
    assert report["orphans"]["examples"] == ["zz99.txt"]
    assert report["duplicate_keys"]["examples"] == {"a1": ["a1.lyrics", "a1.txt"]}

    with fresh_catalog.connect() as conn:
        payloads = dict(conn.execute(
            select(source_record.c.source_record_key, source_record.c.payload)
            .where(source_record.c.snapshot_id == summary.id)).all())
    bad = payloads["a2.txt"]
    assert bad["utf8_valid"] is False and bad["song_key"] == "a2"
    assert base64.b64decode(bad["raw_base64"]) == (roman / "a2.txt").read_bytes()

    deva_summary, deva_report = stages.ingest_lyrics(fresh_catalog, "devanagari", deva, known)
    with fresh_catalog.connect() as conn:
        payload = conn.execute(select(source_record.c.payload)
                               .where(source_record.c.snapshot_id == deva_summary.id)).scalar_one()
    assert payload["had_bom"] is True and payload["text"].startswith("लग")
    assert deva_report["orphans"]["count"] == 0


def test_ingest_lyrics_refuses_a_missing_folder(fresh_catalog, tmp_path):
    with pytest.raises(stages.StageError, match="not a folder"):
        stages.ingest_lyrics(fresh_catalog, "roman", tmp_path / "nope", None)


# Freeze -----------------------------------------------------------------------------------

def test_freeze_needs_every_baseline_source_and_happens_once(fresh_catalog, source, mapping,
                                                              tmp_path):
    stages.ingest_pg(fresh_catalog, source, mapping)
    with pytest.raises(SnapshotError, match="lyrics_files_roman"):
        stages.freeze(fresh_catalog)

    roman, deva = lyrics_folders(tmp_path)
    stages.ingest_lyrics(fresh_catalog, "roman", roman, None)
    stages.ingest_lyrics(fresh_catalog, "devanagari", deva, None)
    frozen = stages.freeze(fresh_catalog)
    assert [s.source for s in frozen] == ["source_postgresql", "lyrics_files_roman",
                                          "lyrics_files_devanagari"]
    with fresh_catalog.connect() as conn:
        assert [s.id for s in frozen_snapshots(conn)] == [s.id for s in frozen]

    with pytest.raises(SnapshotError, match="already exists"):
        stages.freeze(fresh_catalog)

    # A decision is accepted once the baseline is frozen (G-9).
    with fresh_catalog.begin() as conn:
        item = conn.execute(text("INSERT INTO review_item (kind, band, target) "
                                 "VALUES ('curator_raised', 1, '{}') RETURNING id")).scalar_one()
        cur = conn.execute(text("INSERT INTO curator (name, password_hash) VALUES ('c', 'x') "
                                "RETURNING id")).scalar_one()
        conn.execute(text("INSERT INTO decision (review_item_id, curator_id, action, "
                          "evidence_kind, citation) VALUES (:i, :c, 'accept', 'citation', "
                          "'Film credits')"), {"i": item, "c": cur})


# Commands ---------------------------------------------------------------------------------

def test_commands_end_to_end(fresh_catalog, source_url, tmp_path, monkeypatch):
    mapping_path = tmp_path / "config" / "source_mapping.yaml"
    monkeypatch.setenv("VERIMU_CATALOG_DB_URL",
                       fresh_catalog.url.render_as_string(hide_password=False))
    monkeypatch.setenv("VERIMU_SOURCE_DB_URL", source_url)
    monkeypatch.setenv("VERIMU_MAPPING_PATH", str(mapping_path))
    roman, deva = lyrics_folders(tmp_path)
    get_settings.cache_clear()
    runner = CliRunner()
    try:
        result = runner.invoke(app, ["catalog", "survey", "pg", "--report-dir",
                                     str(tmp_path / "reports")])
        assert result.exit_code == 0, result.output
        assert "song table public.songs, 3 rows" in result.output
        drafted = yaml.safe_load(mapping_path.read_text())
        assert drafted["fields"]["title_devanagari"]["column"] == "song_title_dn"

        result = runner.invoke(app, ["catalog", "survey", "pg"])
        assert result.exit_code == 1 and "--force" in result.output

        result = runner.invoke(app, ["catalog", "ingest", "pg"])
        assert result.exit_code == 0 and "3 records" in result.output, result.output
        result = runner.invoke(app, ["catalog", "ingest", "lyrics", "--roman", str(roman),
                                     "--devanagari", str(deva)])
        assert result.exit_code == 0, result.output
        assert "orphans: 1" in result.output

        result = runner.invoke(app, ["catalog", "snapshot", "freeze"])
        assert result.exit_code == 0 and result.output.count("Frozen:") == 3, result.output
        result = runner.invoke(app, ["catalog", "snapshot", "freeze"])
        assert result.exit_code == 1 and "already exists" in result.output
    finally:
        get_settings.cache_clear()
