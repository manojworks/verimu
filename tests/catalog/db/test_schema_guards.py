"""Append-only guards, snapshot rules and the freeze-before-decision rule.

Design §4 and §5.2; gap resolutions G-6 and G-9.
"""

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import inspect

from verimu.catalog.model.tables import DERIVED_TABLES, HISTORY_TABLES, WORKING_TABLES, metadata

FIRST_COLUMN = {t.name: next(iter(t.columns)).name for t in metadata.sorted_tables}


def populate(conn, sql) -> dict[str, int]:
    """Insert one row into every table, through the given connection. Returns key ids."""
    ids: dict[str, int] = {}
    one = lambda statement, **p: sql(conn, statement, **p).scalar_one()  # noqa: E731
    ids["run"] = one("INSERT INTO pipeline_run (stage, code_sha, parameter_set_id) "
                     "VALUES ('test', 'abc123', 1) RETURNING id")
    ids["snapshot"] = one("INSERT INTO source_snapshot (source_id, adapter_version, run_id) "
                          "VALUES (1, 'test-1', :run) RETURNING id", run=ids["run"])
    ids["record"] = one("INSERT INTO source_record (snapshot_id, source_record_key, payload, "
                        "content_hash) VALUES (:s, 'songs:1', '{\"title\": \"x\"}', 'h1') "
                        "RETURNING id", s=ids["snapshot"])
    sql(conn, "UPDATE source_snapshot SET record_count = 1, content_hash = 'h', "
              "closed_at = now() WHERE id = :s", s=ids["snapshot"])
    sql(conn, "INSERT INTO snapshot_freeze (snapshot_id, run_id) VALUES (:s, :r)",
        s=ids["snapshot"], r=ids["run"])
    ids["curator"] = one("INSERT INTO curator (name, password_hash) "
                         "VALUES ('test curator', 'x') RETURNING id")
    ids["item"] = one("INSERT INTO review_item (kind, band, target, created_by_run) "
                      "VALUES ('baseline', 3, '{}', :r) RETURNING id", r=ids["run"])
    ids["decision"] = one(
        "INSERT INTO decision (review_item_id, curator_id, action, evidence_kind, citation) "
        "VALUES (:i, :c, 'enter', 'citation', 'Film credits') RETURNING id",
        i=ids["item"], c=ids["curator"])
    for entity in ("recording", "work", "album", "person"):
        ids[entity] = one(f"INSERT INTO {entity} (run_id) VALUES (:r) RETURNING id",
                          r=ids["run"])
    ids["value"] = one(
        "INSERT INTO field_value (entity_type, entity_id, field, value, status, method, "
        "method_version, run_id) VALUES ('recording', :e, 'title_roman', '\"Ek pyar\"', "
        "'proposed', 'source_seed', 'm1', :r) RETURNING id", e=ids["recording"], r=ids["run"])
    sql(conn, "INSERT INTO field_value_source VALUES (:v, :s, 'supports')",
        v=ids["value"], s=ids["record"])
    sql(conn, "INSERT INTO field_value_check (field_value_id, check_name, result) "
              "VALUES (:v, 'lyrics_text', 'pass')", v=ids["value"])
    sql(conn, "INSERT INTO merge_event (entity_type, kind, survivor_id, merged_ids, decision_id) "
              "VALUES ('person', 'merge', :p, ARRAY[:p]::bigint[], :d)",
        p=ids["person"], d=ids["decision"])
    sql(conn, "INSERT INTO grade (recording_id, grade, run_id) VALUES (:e, 'not_golden', :r)",
        e=ids["recording"], r=ids["run"])
    ids["sample"] = one("INSERT INTO baseline_sample (kind, seed, parameter_set_id) "
                        "VALUES ('initial', 42, 1) RETURNING id")
    sql(conn, "INSERT INTO baseline_member VALUES (:s, :e, :rec, 'popular', 1970, :i)",
        s=ids["sample"], e=ids["recording"], rec=ids["record"], i=ids["item"])
    sql(conn, "INSERT INTO baseline_label (sample_id, recording_id, field, value, decision_id) "
              "VALUES (:s, :e, 'release_year', '1971', :d)",
        s=ids["sample"], e=ids["recording"], d=ids["decision"])
    sql(conn, "INSERT INTO popularity_match (list_entry_record_id, recording_id, score, run_id) "
              "VALUES (:rec, :e, 1, :r)", rec=ids["record"], e=ids["recording"], r=ids["run"])
    sql(conn, "INSERT INTO entity_origin (entity_type, natural_key, entity_id, run_id) "
              "VALUES ('recording', 'songs:1', :e, :r)", e=ids["recording"], r=ids["run"])
    sql(conn, "INSERT INTO comparison_key (field_value_id, key_version, key) "
              "VALUES (:v, 'keys-1', 'ek pyar')", v=ids["value"])
    sql(conn, "INSERT INTO view_check (review_item_id, recording_id, automated_views, "
              "automated_uploads, verdict, decision_id) VALUES (:i, :e, 5, '[]', 'confirmed', :d)",
        i=ids["item"], e=ids["recording"], d=ids["decision"])
    sql(conn, "INSERT INTO popularity (run_id, recording_id, song_id, is_original, decade, "
              "views, list_score, lists, popular_by_views, popular_by_lists, segment) "
              "VALUES (:r, :e, :e, true, '1970s', 5, 2, '{list_a,list_b}', false, true, "
              "'popular')", r=ids["run"], e=ids["recording"])
    sql(conn, "INSERT INTO name_link (review_item_id, recording_id, field, name, name_key, "
              "outcome, person_id, decision_id) VALUES (:i, :e, 'singers', 'Lata', 'lat', "
              "'same', :p, :d)", i=ids["item"], e=ids["recording"], p=ids["person"],
        d=ids["decision"])
    ids["focus"] = one("INSERT INTO focus_set (version, rules, seed, parameter_set_id, reason, "
                       "run_id) VALUES (1, '{}', 7, 2, 'initial', :r) RETURNING id",
                       r=ids["run"])
    sql(conn, "INSERT INTO focus_member VALUES (:f, :e, 'popular')",
        f=ids["focus"], e=ids["recording"])
    sql(conn, "INSERT INTO song_priority (recording_id, readiness, popularity, audio, score, "
              "parameter_set_id, run_id) VALUES (:e, 0.3, 0.2, 0, 0.21, 1, :r)",
        e=ids["recording"], r=ids["run"])
    return ids


def test_model_matches_database(app_conn):
    """tables.py mirrors the migrations: same tables, same columns."""
    insp = inspect(app_conn)
    in_db = set(insp.get_table_names(schema="catalog")) - {"alembic_version"}
    assert in_db == {t.name for t in metadata.sorted_tables}
    for table in metadata.sorted_tables:
        db_columns = {c["name"] for c in insp.get_columns(table.name, schema="catalog")}
        assert db_columns == set(table.columns.keys()), table.name


def test_every_table_is_classified():
    classes = (set(HISTORY_TABLES), set(WORKING_TABLES), set(DERIVED_TABLES))
    assert set().union(*classes) == {t.name for t in metadata.sorted_tables}
    assert sum(len(c) for c in classes) == len(set().union(*classes))


def test_derived_rows_can_be_rebuilt(app_conn, sql):
    """Design §13 (migration 0014): song_priority is rebuilt by the grader."""
    ids = populate(app_conn, sql)
    sql(app_conn, "UPDATE song_priority SET score = 0.5 WHERE recording_id = :e",
        e=ids["recording"])
    sql(app_conn, "DELETE FROM song_priority")


def test_grade_buckets_are_golden_or_not(app_conn, sql, rejected):
    """Spec FR-50 (migration 0014): gold, silver and bronze are gone."""
    ids = populate(app_conn, sql)
    with rejected(app_conn, "grade_grade_check"):
        sql(app_conn, "INSERT INTO grade (recording_id, grade, run_id) VALUES (:e, 'gold', :r)",
            e=ids["recording"], r=ids["run"])


def test_person_check_and_song_review_are_review_kinds(app_conn, sql, rejected):
    """Design §11.1 (migration 0015; slice 10): two new kinds, and no others."""
    for kind, band in (("person_check", 2), ("song_review", 1)):
        sql(app_conn, "INSERT INTO review_item (kind, band, target) VALUES (:k, :b, '{}')",
            k=kind, b=band)
    with rejected(app_conn, "review_item_kind_check"):
        sql(app_conn, "INSERT INTO review_item (kind, band, target) "
                      "VALUES ('person_review', 2, '{}')")


def test_app_role_can_write_every_table(app_conn, sql):
    populate(app_conn, sql)


@pytest.mark.parametrize("table", HISTORY_TABLES)
@pytest.mark.parametrize("operation", ["UPDATE", "DELETE"])
def test_app_role_has_no_update_or_delete_on_history(app_conn, sql, rejected, table, operation):
    populate(app_conn, sql)
    col = FIRST_COLUMN[table]
    statement = (f"UPDATE {table} SET {col} = {col}" if operation == "UPDATE"
                 else f"DELETE FROM {table}")
    with rejected(app_conn, "permission denied"):
        sql(app_conn, statement)


@pytest.mark.parametrize("table", HISTORY_TABLES)
@pytest.mark.parametrize("operation", ["UPDATE", "DELETE", "TRUNCATE"])
def test_trigger_blocks_history_changes_even_for_owner(owner_conn, sql, rejected, table,
                                                       operation):
    populate(owner_conn, sql)
    col = FIRST_COLUMN[table]
    statement = {
        "UPDATE": f"UPDATE {table} SET {col} = {col}",
        "DELETE": f"DELETE FROM {table}",
        "TRUNCATE": f"TRUNCATE {table} CASCADE",
    }[operation]
    with rejected(owner_conn, "append-only"):
        sql(owner_conn, statement)


def test_app_role_cannot_delete_working_rows(app_conn, sql, rejected):
    populate(app_conn, sql)
    for table in WORKING_TABLES:
        with rejected(app_conn, "permission denied"):
            sql(app_conn, f"DELETE FROM {table}")


def test_review_item_state_can_change(app_conn, sql):
    ids = populate(app_conn, sql)
    sql(app_conn, "UPDATE review_item SET state = 'done', closed_at = now() WHERE id = :i",
        i=ids["item"])


def test_closed_snapshot_is_immutable(app_conn, sql, rejected):
    ids = populate(app_conn, sql)
    with rejected(app_conn, "is closed and cannot change"):
        sql(app_conn, "UPDATE source_snapshot SET adapter_version = 'x' WHERE id = :s",
            s=ids["snapshot"])
    with rejected(app_conn, "closed: no records can be added"):
        sql(app_conn, "INSERT INTO source_record (snapshot_id, source_record_key, payload, "
                      "content_hash) VALUES (:s, 'songs:2', '{}', 'h2')", s=ids["snapshot"])


def test_snapshot_cannot_close_without_count_and_hash(app_conn, sql, rejected):
    snap = sql(app_conn, "INSERT INTO source_snapshot (source_id, adapter_version) "
                         "VALUES (1, 'test-1') RETURNING id").scalar_one()
    with rejected(app_conn, "source_snapshot_check"):
        sql(app_conn, "UPDATE source_snapshot SET closed_at = now() WHERE id = :s", s=snap)


def test_only_closed_snapshots_can_be_frozen(app_conn, sql, rejected):
    snap = sql(app_conn, "INSERT INTO source_snapshot (source_id, adapter_version) "
                         "VALUES (1, 'test-1') RETURNING id").scalar_one()
    with rejected(app_conn, "not closed and cannot be frozen"):
        sql(app_conn, "INSERT INTO snapshot_freeze (snapshot_id) VALUES (:s)", s=snap)


def _item_and_curator(conn, sql) -> tuple[int, int]:
    item = sql(conn, "INSERT INTO review_item (kind, band, target) "
                     "VALUES ('curator_raised', 1, '{}') RETURNING id").scalar_one()
    cur = sql(conn, "INSERT INTO curator (name, password_hash) VALUES ('c', 'x') "
                    "RETURNING id").scalar_one()
    return item, cur


def test_decision_rejected_before_frozen_baseline(app_conn, sql, rejected):
    item, cur = _item_and_curator(app_conn, sql)
    with rejected(app_conn, "no frozen baseline"):
        sql(app_conn, "INSERT INTO decision (review_item_id, curator_id, action, evidence_kind, "
                      "citation) VALUES (:i, :c, 'accept', 'citation', 'LP sleeve')",
            i=item, c=cur)


def test_decision_needs_evidence(app_conn, sql, rejected):
    populate(app_conn, sql)  # creates the frozen baseline
    item, cur = _item_and_curator(app_conn, sql)
    base = ("INSERT INTO decision (review_item_id, curator_id, action, evidence_kind, citation, "
            "justification) VALUES (:i, :c, 'accept', :k, :cit, :just)")
    with rejected(app_conn, "decision_check"):
        sql(app_conn, base, i=item, c=cur, k="citation", cit="", just=None)
    with rejected(app_conn, "decision_check"):
        sql(app_conn, base, i=item, c=cur, k="assertion", cit=None, just=" ".strip())
    sql(app_conn, base, i=item, c=cur, k="assertion", cit=None, just="I know this song well.")


def _insert_value(conn, sql, recording: int, run: int, field: str, value: str,
                  supersedes: int | None):
    return sql(
        conn,
        "INSERT INTO field_value (entity_type, entity_id, field, value, status, method, "
        "method_version, run_id, supersedes_id) VALUES ('recording', :e, :f, "
        "to_jsonb(CAST(:v AS text)), 'proposed', 'test', '1', :r, :s) RETURNING id",
        e=recording, f=field, v=value, r=run, s=supersedes,
    ).scalar_one()


def test_one_chain_per_attribute(app_conn, sql, rejected):
    ids = populate(app_conn, sql)
    rec, run, first = ids["recording"], ids["run"], ids["value"]
    with rejected(app_conn, "field_value_root_idx"):
        _insert_value(app_conn, sql, rec, run, "title_roman", "second root", None)
    with rejected(app_conn, "same attribute"):
        _insert_value(app_conn, sql, rec, run, "lyricist", "wrong chain", first)
    _insert_value(app_conn, sql, rec, run, "title_roman", "v2", first)
    with rejected(app_conn, "field_value_supersedes_id_key"):
        _insert_value(app_conn, sql, rec, run, "title_roman", "fork", first)


FIELDS = ["title_roman", "title_devanagari", "release_year"]


@settings(max_examples=25, deadline=None,
          suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.lists(st.sampled_from(FIELDS), min_size=1, max_size=15))
def test_current_view_shows_latest_version_per_attribute(app_conn, sql, fields):
    """For any sequence of new versions, the current view has exactly the latest of each."""
    savepoint = app_conn.begin_nested()
    try:
        run = sql(app_conn, "INSERT INTO pipeline_run (stage, code_sha, parameter_set_id) "
                            "VALUES ('test', 'x', 1) RETURNING id").scalar_one()
        rec = sql(app_conn, "INSERT INTO recording (run_id) VALUES (:r) RETURNING id",
                  r=run).scalar_one()
        latest: dict[str, int] = {}
        for n, field in enumerate(fields):
            latest[field] = _insert_value(app_conn, sql, rec, run, field, f"v{n}",
                                          latest.get(field))
        current = dict(sql(app_conn, "SELECT field, id FROM field_value_current "
                                     "WHERE entity_type = 'recording' AND entity_id = :e",
                           e=rec).all())
        assert current == latest
    finally:
        savepoint.rollback()


def test_app_role_cannot_insert_through_current_view(app_conn, sql, rejected):
    with rejected(app_conn, "permission denied"):
        sql(app_conn, "INSERT INTO field_value_current (entity_type, entity_id, field, status, "
                      "method, method_version, run_id) VALUES ('recording', 1, 'x', 'proposed', "
                      "'m', '1', 1)")


def test_popularity_segment_must_follow_its_signals(app_conn, sql, rejected):
    """Design §14.1 step 5: popular exactly when popular by views or by lists."""
    ids = populate(app_conn, sql)
    with rejected(app_conn, "popularity_check"):
        sql(app_conn, "INSERT INTO popularity (run_id, recording_id, song_id, is_original, "
                      "decade, list_score, lists, popular_by_views, popular_by_lists, segment) "
                      "VALUES (:r, :e, :e, true, '1970s', 0, '{}', false, false, 'popular')",
            r=ids["run"], e=ids["recording"])


def test_parameter_set_2_holds_the_signed_off_p08(app_conn, sql):
    """D-1 step 2 (product owner, 2026-12-17): set 2 has the new P-08 and P-11; set 1 keeps
    the old proposal."""
    rows = dict(sql(app_conn, 'SELECT id, "values" FROM parameter_set ORDER BY id').all())
    assert rows[1]["P-08"]["share"] == 0.10
    assert rows[2]["P-08"]["views"] == 1_000_000 and rows[2]["P-08"]["lists"] == 2
    assert rows[2]["P-11"] == 10_000 and rows[2]["P-05"] == rows[1]["P-05"]


def test_day_1_lists_are_registered_as_popularity_only(app_conn, sql):
    """Rule 7: list sources are popularity only and have no tier."""
    rows = sql(app_conn, "SELECT name, tier, usage_notes FROM source "
                         "WHERE name LIKE 'list\\_%' ORDER BY name").all()
    assert [r.name for r in rows] == ["list_bhoole_bisre_geet", "list_binaca_geetmala",
                                      "list_chhaya_geet", "list_purani_filmon_ka_sangeet"]
    assert all(r.tier is None and r.usage_notes.startswith("Popularity only") for r in rows)


# The published schema (migration 0011; music player plan §5.1, §5.5) ------------------

def populate_published(conn, sql) -> dict[str, int]:
    ids = populate(conn, sql)
    one = lambda statement, **p: sql(conn, statement, **p).scalar_one()  # noqa: E731
    ids["film"] = one("INSERT INTO published.film (name_key, name_en, linked) "
                      "VALUES ('vo kon thi', 'Woh Kaun Thi', false) RETURNING id")
    ids["pperson"] = one("INSERT INTO published.person (catalog_person_id, name_key, name_en, "
                         "linked) VALUES (:p, 'lata', 'Lata', true) RETURNING id",
                         p=ids["person"])
    ids["category"] = one("INSERT INTO published.category (name, kind, position) "
                          "VALUES ('Love Songs', 'category', 1) RETURNING id")
    sql(conn, "INSERT INTO published.song (id, title_en, film_id, status, reviewed_at, "
              "publish_run) VALUES (:s, 'Lag Ja Gale', :f, 'reviewed', now(), :r)",
        s=ids["recording"], f=ids["film"], r=ids["run"])
    sql(conn, "INSERT INTO published.song_credit VALUES (:s, 'singer', 1, :p)",
        s=ids["recording"], p=ids["pperson"])
    sql(conn, "INSERT INTO published.song_category VALUES (:s, :c)",
        s=ids["recording"], c=ids["category"])
    sql(conn, "INSERT INTO published.song_lyrics (song_id, script, text, verdict) "
              "VALUES (:s, 'roman', 'lag ja gale', 'right')", s=ids["recording"])
    sql(conn, "INSERT INTO published.song_search (song_id, keys) VALUES (:s, 'lag ja gal')",
        s=ids["recording"])
    sql(conn, "INSERT INTO published.song_attribute (song_id, attribute, origin) "
              "VALUES (:s, 'title', 'label')", s=ids["recording"])
    sql(conn, "INSERT INTO published.song_change (song_id, attribute, reason, run_id) "
              "VALUES (:s, 'title', 'new_song', :r)", s=ids["recording"], r=ids["run"])
    return ids


def test_published_model_matches_database(app_conn):
    from verimu.catalog.model import published as P

    insp = inspect(app_conn)
    assert set(insp.get_table_names(schema="published")) == {
        t.name for t in P.metadata.sorted_tables}
    assert set(P.PROJECTION_TABLES) | set(P.HISTORY_TABLES) == {
        t.name for t in P.metadata.sorted_tables}
    for table in P.metadata.sorted_tables:
        db_columns = {c["name"] for c in insp.get_columns(table.name, schema="published")}
        assert db_columns == set(table.columns.keys()), table.name


def test_the_sync_may_delete_songs_but_never_people_films_or_categories(app_conn, sql,
                                                                        rejected):
    from verimu.catalog.model import published as P

    populate_published(app_conn, sql)
    for table in ("film", "person", "category"):
        sql(app_conn, f"UPDATE published.{table} SET id = id")
        with rejected(app_conn, "permission denied"):
            sql(app_conn, f"DELETE FROM published.{table}")
    for table in ("song_credit", "song_category", "song_lyrics", "song_search",
                  "song_attribute", "song"):
        assert table in P.DELETABLE_TABLES
        sql(app_conn, f"DELETE FROM published.{table}")


@pytest.mark.parametrize("operation", ["UPDATE", "DELETE"])
def test_the_app_cannot_change_the_change_log(app_conn, sql, rejected, operation):
    populate_published(app_conn, sql)
    with rejected(app_conn, "permission denied"):
        sql(app_conn, "UPDATE published.song_change SET id = id" if operation == "UPDATE"
            else "DELETE FROM published.song_change")


@pytest.mark.parametrize("operation", ["UPDATE", "DELETE", "TRUNCATE"])
def test_the_change_log_is_append_only_even_for_owner(owner_conn, sql, rejected, operation):
    populate_published(owner_conn, sql)
    statement = {"UPDATE": "UPDATE published.song_change SET id = id",
                 "DELETE": "DELETE FROM published.song_change",
                 "TRUNCATE": "TRUNCATE published.song_change"}[operation]
    with rejected(owner_conn, "append-only"):
        sql(owner_conn, statement)
