"""The song grader against a real PostgreSQL (design §13; spec FR-41, FR-43, FR-50; slice 9;
product owner, 2026-12-28 and 2026-12-30)."""

import re

from sqlalchemy import func, select

from verimu.catalog import stages
from verimu.catalog.grade import stage as grade_stage
from verimu.catalog.model import published as P
from verimu.catalog.model.tables import (
    curator,
    field_value,
    grade,
    pipeline_run,
    recording,
    song_priority,
)
from verimu.catalog.registry.parameters import add_parameter_set, current_parameter_set
from verimu.catalog.review import queue, view
from verimu.catalog.review.decisions import Credits, Evidence, NewPerson, decide

from .test_baseline_screen import client, drawn, first_item  # noqa: F401
from .test_focus import segmented  # noqa: F401
from .test_lists import catalog  # noqa: F401
from .test_publish import VOCAB, review, rid_of

CITE = Evidence("citation", "Film credits, HFGK")


def count(engine, table, *where) -> int:
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(table).where(*where)).scalar_one()


def runs(engine) -> int:
    return count(engine, pipeline_run, pipeline_run.c.stage == "grade")


def latest(engine, rid: int):
    with engine.connect() as conn:
        return grade_stage.song_grade(conn, rid)


def flag(client, rid: int, fld: str) -> int:  # noqa: F811
    r = client.post(f"/songs/{rid}/flag", data={"field": fld}, follow_redirects=False)
    return int(re.search(r"/items/(\d+)", r.headers["location"]).group(1))


def test_every_song_graded_once_and_a_rerun_writes_nothing(drawn):  # noqa: F811
    """FR-50: every record is graded; design §13: score only for focus songs not golden;
    rule 10: a rerun on the same inputs adds no rows and records no run."""
    r = stages.grade(drawn)
    songs = count(drawn, recording)
    with drawn.connect() as conn:
        focus = grade_stage.focus_ids(conn)
    assert r["graded"] == songs and r["grade_rows"] == songs and runs(drawn) == 1
    assert r["buckets"]["catalog"]["not_golden"] == songs  # nothing verified yet
    assert count(drawn, song_priority) == len(focus) == r["scores_written"]
    assert {k for k in r["buckets"]["focus"]} >= {"not_golden_popular", "not_golden_long_tail"}

    again = stages.grade(drawn)
    assert (again["grade_rows"], again["scores_written"]) == (0, 0) and runs(drawn) == 1
    assert count(drawn, grade) == songs


def test_reasons_name_each_attribute_and_person(drawn):  # noqa: F811
    stages.grade(drawn)
    with drawn.connect() as conn:
        rid = min(grade_stage.focus_ids(conn))
    g = latest(drawn, rid)
    assert g.bucket == "not_golden"
    assert {"attribute": "title", "field": "title_roman", "status": "proposed",
            "cause": "unchecked"} in g.reasons["attributes"]
    assert g.reasons["people"] and all(p["role"] for p in g.reasons["people"])
    assert 0 < float(g.priority.score) <= 1 and float(g.priority.audio) == 0


def test_a_score_change_adds_no_grade_row(drawn):  # noqa: F811
    """Product owner, 2026-12-28: only a change of bucket or reasons adds a grade row."""
    stages.grade(drawn)
    rows = count(drawn, grade)
    with drawn.begin() as conn:
        _, values = current_parameter_set(conn)
        add_parameter_set(conn, values | {"P-12": {"readiness": 0.9, "popularity": 0.1,
                                                   "audio": 0}}, "test: new weights")
    r = stages.grade(drawn)
    assert r["grade_rows"] == 0 and r["scores_written"] > 0 and count(drawn, grade) == rows
    assert runs(drawn) == 2


def test_a_decision_regrades_its_song(client, drawn):  # noqa: F811
    """Design §13: graded after every decision, in its transaction."""
    stages.grade(drawn)
    with drawn.connect() as conn:
        rid = min(grade_stage.focus_ids(conn))
    before = latest(drawn, rid)
    item = flag(client, rid, "release_year")
    r = client.post(f"/items/{item}/decide", follow_redirects=False, data={
        "action": "accept", "evidence_kind": "citation", "citation": "Film certificate"})
    assert r.status_code == 303, r.text
    after = latest(drawn, rid)
    assert not any(a["attribute"] == "release_year" for a in after.reasons["attributes"])
    assert after.priority.decision_id is not None
    assert float(after.priority.readiness) > float(before.priority.readiness)
    with drawn.connect() as conn:
        last = conn.execute(select(grade).where(grade.c.recording_id == rid)
                            .order_by(grade.c.id.desc())).first()
    assert last.decision_id is not None and last.run_id is None
    assert stages.grade(drawn)["grade_rows"] == 0  # nothing left for the nightly run


def test_mark_absent_needs_evidence_and_never_applies_to_the_title(client, drawn):  # noqa: F811
    """Spec FR-15, FR-43: a song may lack any attribute but its title; absent needs
    evidence, and a justification is enough."""
    with drawn.connect() as conn:
        rid = min(grade_stage.focus_ids(conn))
    item = flag(client, rid, "categories")
    page = client.get(f"/items/{item}").text
    assert 'value="absent"' in page
    r = client.post(f"/items/{item}/decide", data={"action": "absent"}, follow_redirects=False)
    assert r.status_code == 422 and "needs evidence" in r.text
    r = client.post(f"/items/{item}/decide", follow_redirects=False, data={
        "action": "absent", "evidence_kind": "assertion",
        "justification": "A ghazal; no category fits"})
    assert r.status_code == 303, r.text
    with drawn.connect() as conn:
        v = view.current_value(conn, "recording", rid, "categories")
    assert (v.value, v.status) == ({"absent": True}, "verified")
    assert not any(a["attribute"] == "categories" for a in latest(drawn, rid).reasons["attributes"])
    assert "Absent: this song has no categories" in client.get(f"/songs/{rid}").text
    assert "Mark absent: this song has no categories" in page

    title = flag(client, rid, "title_roman")
    assert 'value="absent"' not in client.get(f"/items/{title}").text
    r = client.post(f"/items/{title}/decide", follow_redirects=False, data={
        "action": "absent", "evidence_kind": "assertion", "justification": "x"})
    assert r.status_code == 422 and "Every song has a title" in r.text


def _settle(conn, cur_id: int, rid: int) -> None:
    """Verify every attribute of one song, with new (so confirmed) people."""
    for fld, action, value in (
            ("title_roman", "accept", None), ("release_year", "accept", None),
            ("album", "accept", None),
            ("singers", "enter", Credits([NewPerson("Asha Test")])),
            ("music_director", "enter", Credits([NewPerson("Madan Test")])),
            ("lyricist", "enter", Credits([NewPerson("Raja Test")])),
            ("on_screen_performers", "absent", None), ("categories", "absent", None),
            ("lyrics_roman", "absent", None), ("lyrics_devanagari", "absent", None)):
        current = view.current_value(conn, "recording", rid, fld)
        if action == "accept" and (current is None or current.value is None):
            action = "absent"
        item = queue.raise_item(conn, cur_id, rid, fld, "")
        decide(conn, item, cur_id, action, CITE, value)


def test_a_settled_song_with_confirmed_people_is_text_golden_and_published_verified(
        client, drawn):  # noqa: F811
    """FR-50 stage 1, and the published status (product owner, 2026-12-30)."""
    item = first_item(drawn)
    review(client, item)
    rid = rid_of(drawn, item)
    stages.grade(drawn)
    with drawn.begin() as conn:
        cur_id = conn.execute(select(curator.c.id)).scalars().first()
        _settle(conn, cur_id, rid)
    g = latest(drawn, rid)
    assert g.bucket == "text_golden", g.reasons
    assert g.priority is None  # golden songs are not ranked
    assert "Text golden" in client.get(f"/songs/{rid}").text
    assert "Grades" in client.get("/").text

    stages.publish(drawn, VOCAB)
    with drawn.connect() as conn:
        assert conn.execute(select(P.song.c.status).where(P.song.c.id == rid)
                            ).scalar_one() == "text_golden"

    # A song can lose text golden (FR-50): here the title becomes unknown.
    with drawn.begin() as conn:
        again = queue.raise_item(conn, cur_id, rid, "title_roman", "")
        decide(conn, again, cur_id, "unknown", Evidence("none"))
    assert latest(drawn, rid).bucket == "not_golden"
    stages.publish(drawn, VOCAB)
    with drawn.connect() as conn:
        assert conn.execute(select(P.song.c.status).where(P.song.c.id == rid)
                            ).scalar_one() == "reviewed"


def test_not_a_song_is_left_out(client, drawn):  # noqa: F811
    """Product owner, 2026-12-25: once graded, a record marked not a song gets one row
    with no bucket and leaves the ranking."""
    stages.grade(drawn)
    with drawn.connect() as conn:
        rid = min(grade_stage.focus_ids(conn))
    item = flag(client, rid, "record_kind")
    client.post(f"/items/{item}/decide", data={
        "action": "enter", "value": "not_a_song", "evidence_kind": "assertion",
        "justification": "A list page"})
    g = latest(drawn, rid)
    assert (g.bucket, g.reasons, g.priority) == (None, {"left_out": "not_a_song"}, None)
    assert stages.grade(drawn)["grade_rows"] == 0
    assert count(drawn, field_value, field_value.c.field == "record_kind") >= 1
