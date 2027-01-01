"""Applying the baseline labels to the catalog against a real PostgreSQL (spec FR-60 "Label
reuse", FR-43, design §11.2; slice 16; product owner, 2026-12-31)."""

from sqlalchemy import func, select

from verimu.catalog import stages
from verimu.catalog.grade import stage as grade_stage
from verimu.catalog.model.tables import (
    baseline_label,
    curator,
    decision,
    field_value,
    field_value_source,
    grade,
    pipeline_run,
    review_item,
)
from verimu.catalog.review import queue, view
from verimu.catalog.review.decisions import Evidence, decide
from verimu.catalog.review.fields import LABEL_METHOD

from .test_baseline_screen import client, drawn, first_item  # noqa: F401
from .test_focus import segmented  # noqa: F401
from .test_lists import catalog  # noqa: F401
from .test_publish import VOCAB, review, rid_of

CITE = Evidence("citation", "Film credits, HFGK")
EVIDENCE = {"evidence_kind": "citation", "citation": "Film credits, Wikipedia"}


def count(engine, table, *where) -> int:
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(table).where(*where)).scalar_one()


def runs(engine) -> int:
    return count(engine, pipeline_run, pipeline_run.c.stage == "baseline_apply")


def value(engine, rid: int, fld: str):
    with engine.connect() as conn:
        return view.current_value(conn, "recording", rid, fld)


def labels(engine, rid: int) -> dict[str, int]:
    """Label field -> its decision."""
    with engine.connect() as conn:
        return dict(conn.execute(select(baseline_label.c.field, baseline_label.c.decision_id)
                                 .where(baseline_label.c.recording_id == rid)).all())


def reviewed(client, drawn, **over) -> int:  # noqa: F811
    """A baseline song labelled through the real screen (test_publish.FORM): title, film and
    music director confirmed; singers corrected to two names no one credited; release year
    corrected; actors absent; lyricist and lyrics unknown; categories corrected."""
    item = first_item(drawn)
    review(client, item, **over)
    return rid_of(drawn, item)


def test_labels_become_catalog_values_with_the_curators_own_decisions(client, drawn):  # noqa: F811
    rid = reviewed(client, drawn)
    title_field = "title_roman" if value(drawn, rid, "title_roman") else "title_devanagari"
    title_before = value(drawn, rid, title_field)
    decisions = count(drawn, decision)
    stages.grade(drawn)

    r = stages.baseline_apply(drawn, VOCAB)
    by = labels(drawn, rid)
    assert runs(drawn) == 1 and r["songs"] == 1 and r["regraded"] == 1
    assert count(drawn, decision) == decisions  # no new decision, no time counted twice

    title = value(drawn, rid, title_field)
    assert (title.status, title.method, title.decision_id) == ("verified", LABEL_METHOD,
                                                               by["title"])
    assert (title.value, title.supersedes_id) == (title_before.value, title_before.id)
    with drawn.connect() as conn:  # AC-06: a confirmed value keeps its snapshot reference
        sources = conn.execute(select(func.count()).select_from(field_value_source).where(
            field_value_source.c.field_value_id == title.id)).scalar_one()
    assert sources >= 1

    year = value(drawn, rid, "release_year")
    assert (year.value, year.status, year.decision_id) == (1961, "verified", by["release_year"])
    actors = value(drawn, rid, "on_screen_performers")
    assert (actors.value, actors.status) == ({"absent": True}, "verified")
    lyricist = value(drawn, rid, "lyricist")
    assert (lyricist.value, lyricist.status, lyricist.method) == (None, "unknown",
                                                                  LABEL_METHOD)
    assert value(drawn, rid, "categories").value == ["Love Songs", "Wedding Night"]

    singers = value(drawn, rid, "singers")
    assert singers.method != LABEL_METHOD  # two names wait for a name link
    assert sorted(r["held"]["waiting_for_link"]) == [f"recording {rid} singers: "
                                                     "Geeta Dutt, Nobody New"]

    g = grade_stage.song_grade(drawn.connect(), rid)
    causes = {a["attribute"]: a["cause"] for a in g.reasons["attributes"]}
    assert "release_year" not in causes and "title" not in causes and "actors" not in causes
    assert causes["lyricist"] == "unknown" and causes["singers"] == "unchecked"
    with drawn.connect() as conn:
        last = conn.execute(select(grade).where(grade.c.recording_id == rid)
                            .order_by(grade.c.id.desc())).first()
    assert last.run_id is not None and last.decision_id is None

    again = stages.baseline_apply(drawn, VOCAB)  # rule 10
    assert again["applied"] == 0 and runs(drawn) == 1
    assert len(again["held"]["waiting_for_link"]) == 1


def test_the_publish_is_unchanged_by_applying(client, drawn):  # noqa: F811
    """The publish already shows the labels; an applied value is read as its label."""
    reviewed(client, drawn)
    stages.publish(drawn, VOCAB)
    stages.baseline_apply(drawn, VOCAB)
    assert stages.publish(drawn, VOCAB)["unchanged"]


def test_a_waiting_attribute_is_applied_once_its_name_link_is_decided(client, drawn):  # noqa: F811
    rid = reviewed(client, drawn, value_singers="Nobody New")
    stages.publish(drawn, VOCAB)
    stages.names_queue(drawn, VOCAB)
    assert stages.baseline_apply(drawn, VOCAB)["held"]["waiting_for_link"]
    with drawn.connect() as conn:
        it = conn.execute(select(review_item.c.id).where(review_item.c.kind == "name_link")
                          ).scalar_one()
    r = client.post(f"/items/{it}/decide", follow_redirects=False, data={
        "choice": "new", "new_name": "Nobody New", "person_kind": "individual", **EVIDENCE})
    assert r.status_code == 303, r.text
    stages.publish(drawn, VOCAB)  # the link itself changes the published song

    r = stages.baseline_apply(drawn, VOCAB)
    assert r["applied"] == 1 and r["by_field"] == {"singers": 1} and runs(drawn) == 2
    singers = value(drawn, rid, "singers")
    new = view.person_ids(singers.value)
    assert (singers.status, singers.decision_id) == ("verified", labels(drawn, rid)["singers"])
    assert view.names(drawn.connect(), "person", new) == {new[0]: "Nobody New"}
    assert singers.value["order_status"] == "unspecified"
    assert stages.publish(drawn, VOCAB)["unchanged"]  # the applied value is read as the label


def test_a_curator_decision_is_never_overwritten(client, drawn):  # noqa: F811
    """CLAUDE.md rule 5 (FR-47): an attribute with a curator decision keeps it; a label is
    applied once, even after a later decision supersedes it."""
    rid = reviewed(client, drawn)
    with drawn.begin() as conn:
        cur_id = conn.execute(select(curator.c.id)).scalars().first()
        decide(conn, queue.raise_item(conn, cur_id, rid, "release_year", ""), cur_id, "enter",
               CITE, 1962)
    r = stages.baseline_apply(drawn, VOCAB)
    assert r["held"]["decided"] == [f"recording {rid} release_year"]
    assert value(drawn, rid, "release_year").value == 1962

    with drawn.begin() as conn:
        decide(conn, queue.raise_item(conn, cur_id, rid, "on_screen_performers", ""), cur_id,
               "unknown", Evidence("none"))
    with drawn.connect() as conn:
        applied = conn.execute(select(func.count()).select_from(field_value).where(
            field_value.c.method == LABEL_METHOD)).scalar_one()
    r = stages.baseline_apply(drawn, VOCAB)
    assert r["applied"] == 0 and runs(drawn) == 1
    assert value(drawn, rid, "on_screen_performers").status == "unknown"
    assert count(drawn, field_value, field_value.c.method == LABEL_METHOD) == applied
