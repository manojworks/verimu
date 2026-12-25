"""The category list in the catalog and the curator app (spec FR-25, FR-47, AC-06; design
§6.1, §11.2, §11.6; product owner, 2026-12-25)."""

from sqlalchemy import func, select

from verimu.catalog import stages
from verimu.catalog.model.tables import (
    field_value,
    field_value_check,
    field_value_source,
    pipeline_run,
)
from verimu.catalog.normalize import categories as C
from verimu.catalog.popularity import trial
from verimu.catalog.review.view import current_value, history

from .test_review import client, curator_id, engine, raise_, rec, seeded  # noqa: F401


def test_renaming_supersedes_with_sources_and_reruns_write_nothing(engine):  # noqa: F811
    """AC-06: the new value keeps the old value's sources, with method and list version."""
    with engine.connect() as conn:
        s1 = rec(conn, "s1")
        old = current_value(conn, "recording", s1, "categories")
    assert old.value == ["Romantic Songs", "Sad Songs"]

    r = stages.categories(engine, C.load())
    assert r["renamed"] == 1 and r["vocabulary_version"] == 1
    with engine.connect() as conn:
        new = current_value(conn, "recording", s1, "categories")
        row = conn.execute(select(field_value).where(field_value.c.id == new.id)).one()
        sources = conn.execute(select(field_value_source.c.source_record_id).where(
            field_value_source.c.field_value_id.in_([old.id, new.id]))
            .order_by(field_value_source.c.field_value_id)).scalars().all()
        check = conn.execute(select(field_value_check.c.check_name).where(
            field_value_check.c.field_value_id == new.id)).scalar_one()
        stage = conn.execute(select(pipeline_run.c.stage)
                             .where(pipeline_run.c.id == row.run_id)).scalar_one()
    assert new.value == ["Love Songs", "Sad Songs"]
    assert (row.status, row.method, row.method_version, row.supersedes_id) == (
        "proposed", "category_list", "1", old.id)
    assert len(sources) == 2 and sources[0] == sources[1]
    assert check == "subjective" and stage == "categories"

    with engine.connect() as conn:
        runs = conn.execute(select(func.count()).select_from(pipeline_run)).scalar_one()
    assert stages.categories(engine, C.load())["unchanged"] is True
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(pipeline_run)).scalar_one() == runs


def test_a_curators_categories_are_never_renamed(client, engine, curator_id):  # noqa: F811
    """FR-47: a value set by a decision stays; a new tag the curator typed is reported."""
    item = raise_(engine, curator_id, "s1", "categories")
    r = client.post(f"/items/{item}/decide", data={
        "action": "enter", "evidence_kind": "assertion", "justification": "I know the film",
        "tag_0": "Love Songs", "value": "Wedding Night"}, follow_redirects=False)
    assert r.status_code == 303, r.text
    r = stages.categories(engine, C.load())
    assert r["unchanged"] and r["curator_values_kept"] == 1
    assert r["unknown_curator_tags"] == {"Wedding Night": 1}
    with engine.connect() as conn:
        value = current_value(conn, "recording", rec(conn, "s1"), "categories")
    assert value.value == ["Love Songs", "Wedding Night"] and value.status == "verified"


def test_the_song_page_ticks_the_current_categories(client, engine, curator_id):  # noqa: F811
    """Design §11.6: Flag or correct shows the list as tick boxes, the current ones ticked,
    kept tags in their own group, and a box for a new category."""
    stages.categories(engine, C.load())
    page = client.get(f"/items/{raise_(engine, curator_id, 's1', 'categories')}").text
    assert 'name="tag_0" value="Love Songs"\n    checked' in page
    assert 'name="tag_1" value="Sad Songs"\n    checked' in page
    assert 'value="Sentimental Songs"\n    >' in page
    assert "Other tags" in page and 'value="Remix Songs"' in page
    assert "A category not on the list" in page
    with engine.connect() as conn:
        assert len(history(conn, "recording", rec(conn, "s1"), "categories")) == 2


def test_the_remix_rule_still_finds_remixes_after_renaming(engine):  # noqa: F811
    """Design §14.2: "Remix Songs" is a kept tag, so remix_by_category is unchanged."""
    vocab = C.load()
    assert any("remix" in t.lower() for t in vocab.normalize(["Remix Songs", "Romantic"]))
    with engine.connect() as conn:
        before = trial.remix_by_category(conn)
    stages.categories(engine, vocab)
    with engine.connect() as conn:
        assert trial.remix_by_category(conn) == before
