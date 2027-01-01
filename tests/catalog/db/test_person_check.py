"""Person check against a real PostgreSQL (design §11.1, §11.2, §13; spec FR-43, FR-50;
slice 10a; product owner, 2026-12-30 and 2027-01-01)."""

import re

from sqlalchemy import func, select

from verimu.catalog import stages
from verimu.catalog.grade import stage as grade_stage
from verimu.catalog.model import published as P
from verimu.catalog.model.tables import (
    comparison_key,
    curator,
    decision,
    field_value,
    field_value_source,
    grade,
    pipeline_run,
    review_item,
)
from verimu.catalog.normalize import comparison_key as make_key
from verimu.catalog.review import people, queue, view
from verimu.catalog.review.decisions import Credits, Evidence, NewPerson, decide

from .test_baseline_screen import client, drawn, first_item  # noqa: F401
from .test_focus import segmented  # noqa: F401
from .test_lists import catalog  # noqa: F401
from .test_publish import VOCAB, review, rid_of

CITE = Evidence("citation", "Film credits, HFGK")
EVIDENCE = {"evidence_kind": "citation", "citation": "HFGK vol. 2"}


def count(engine, table, *where) -> int:
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(table).where(*where)).scalar_one()


def runs(engine) -> int:
    return count(engine, pipeline_run, pipeline_run.c.stage == "people_queue")


def checks(engine, state: str = "open") -> dict[int, object]:
    """Person id -> its person check in this state."""
    with engine.connect() as conn:
        rows = conn.execute(select(review_item).where(review_item.c.kind == people.KIND,
                                                      review_item.c.state == state)).all()
    return {int(r.target["entity_id"]): r for r in rows}


def confirmed(engine) -> set[int]:
    with engine.connect() as conn:
        return grade_stage.confirmed_people(conn)


def song_grade(engine, rid: int):
    with engine.connect() as conn:
        return grade_stage.song_grade(conn, rid)


def name_of(engine, pid: int) -> str:
    with engine.connect() as conn:
        return view.names(conn, "person", [pid])[pid]


def curator_id(engine) -> int:
    with engine.connect() as conn:
        return conn.execute(select(curator.c.id)).scalars().first()


def settle_keeping_people(engine, rid: int) -> None:
    """Verify every attribute of one song, accepting its credits as they are, so it waits
    only for its people."""
    cur_id = curator_id(engine)
    with engine.begin() as conn:
        for fld in ("title_roman", "release_year", "album", "singers", "music_director",
                    "lyricist", "on_screen_performers", "categories", "lyrics_roman",
                    "lyrics_devanagari"):
            current = view.current_value(conn, "recording", rid, fld)
            action = "accept" if current is not None and current.value is not None else "absent"
            if fld == "title_roman" and action == "absent":
                continue
            decide(conn, queue.raise_item(conn, cur_id, rid, fld, ""), cur_id, action, CITE)


def check_person(client, item_id: int, **form) -> None:  # noqa: F811
    r = client.post(f"/items/{item_id}/decide", data=form, follow_redirects=False)
    assert r.status_code == 303, r.text


def test_the_queue_checks_each_unconfirmed_person_on_focus_songs_once(drawn):  # noqa: F811
    """Design §13, FR-06: one item per unconfirmed person credited on a focus song that is not
    golden, ordered by focus songs; rule 10: a rerun creates nothing and records no run."""
    stages.grade(drawn)
    with drawn.connect() as conn:
        found = people.needs(conn)
        focus = grade_stage.focus_ids(conn)
        songs = {pid: {c.recording_id for c in people.credits_of(conn, pid)} for pid in found}
        everyone = {pid for (v,) in conn.execute(select(field_value.c.value).where(
            field_value.c.entity_type == "recording", field_value.c.field == "singers"))
            for pid in view.person_ids(v)}
    assert found and all(songs[p] & focus for p in found)  # FR-06: on a focus song
    assert everyone - set(found)  # people on songs outside the focus set only wait
    r = stages.people_queue(drawn)
    items = checks(drawn)
    assert r["created"] == len(found) == len(items) and runs(drawn) == 1
    assert set(items) == set(found)
    assert all(it.band == 2 and it.records_affected == found[p].songs == len(songs[p] & focus)
               for p, it in items.items())

    again = stages.people_queue(drawn)
    assert (again["created"], again["refreshed"], again["superseded"]) == (0, 0, 0)
    assert runs(drawn) == 1


def test_people_on_songs_waiting_only_for_people_come_first(client, drawn):  # noqa: F811
    """Product owner, 2027-01-01: the people on songs that wait only for people first, then
    by focus songs."""
    stages.grade(drawn)
    with drawn.connect() as conn:
        rid = max(grade_stage.focus_ids(conn))
    settle_keeping_people(drawn, rid)
    g = song_grade(drawn, rid)
    assert g.bucket == "not_golden" and not g.reasons["attributes"] and g.reasons["people"]
    waiting = {p["person_id"] for p in g.reasons["people"]}

    stages.people_queue(drawn)
    items = checks(drawn)
    assert {p for p, it in items.items() if it.target["waiting"]} == waiting
    first = client.get("/next?kind=person_check", follow_redirects=False).headers["location"]
    item_id = int(re.search(r"/items/(\d+)", first).group(1))
    assert int(next(it for it in items.values() if it.id == item_id).target["entity_id"]) \
        in waiting
    page = client.get(first).text
    assert "waits only for people" in page and "Is this person's name right" in page


def test_confirming_a_person_confirms_them_on_every_song(client, drawn):  # noqa: F811
    """Design §13: the name is verified with the decision, the person is confirmed, the kind is
    decided with it, and every song that credits them is regraded in the same transaction."""
    stages.grade(drawn)
    stages.people_queue(drawn)
    pid, item = max(checks(drawn).items(), key=lambda x: (x[1].records_affected, -x[0]))
    with drawn.connect() as conn:
        songs = sorted({c.recording_id for c in people.credits_of(conn, pid)})
        before = view.current_value(conn, "person", pid, "name")
    page = client.get(f"/items/{item.id}").text
    assert "The name is right as it is" in page and "Can't tell" in page

    check_person(client, item.id, choice="accept", person_kind="individual", **EVIDENCE)
    with drawn.connect() as conn:
        name = view.current_value(conn, "person", pid, "name")
        kind = view.current_value(conn, "person", pid, "kind")
        d = conn.execute(select(decision).where(decision.c.id == name.decision_id)).one()
        regraded = set(conn.execute(select(grade.c.recording_id).where(
            grade.c.decision_id == d.id)).scalars())
        kept = conn.execute(select(func.count()).select_from(field_value_source).where(
            field_value_source.c.field_value_id == name.id)).scalar_one()
    assert (name.value, name.status, name.supersedes_id) == (before.value, "verified",
                                                             before.id)
    assert (d.action, d.citation, d.review_item_id) == ("accept", "HFGK vol. 2", item.id)
    assert (kind.value, kind.status, kind.decision_id) == ("individual", "verified", d.id)
    assert kept >= 1  # AC-06: the confirmed name keeps its snapshot references
    assert pid in confirmed(drawn)
    assert regraded == set(songs)  # each song's reasons lose the person
    for rid in songs:
        g = song_grade(drawn, rid)
        assert pid not in {p["person_id"] for p in g.reasons.get("people", [])}
    assert checks(drawn, "done").keys() >= {pid}
    assert stages.grade(drawn)["grade_rows"] == 0  # nothing left for the nightly run
    assert 'class="state ok">confirmed' in client.get(f"/people/{pid}").text


def test_correcting_the_spelling_writes_a_new_keyed_name(client, drawn):  # noqa: F811
    stages.grade(drawn)
    stages.people_queue(drawn)
    pid, item = min(checks(drawn).items())
    check = client.post(f"/items/{item.id}/decide", follow_redirects=False, data={
        "choice": "enter", "new_name": name_of(drawn, pid),
        "person_kind": "individual", **EVIDENCE})
    assert check.status_code == 422 and "That is the spelling shown" in check.text

    check_person(client, item.id, choice="enter", new_name="  Shamshad   Begum ",
                 person_kind="group", **EVIDENCE)
    with drawn.connect() as conn:
        name = view.current_value(conn, "person", pid, "name")
        key = conn.execute(select(comparison_key.c.key).where(
            comparison_key.c.field_value_id == name.id)).scalar_one()
        kind = view.current_value(conn, "person", pid, "kind")
    assert (name.value, name.status, key) == ("Shamshad Begum", "verified",
                                              make_key("Shamshad Begum"))
    assert kind.value == "group" and pid in confirmed(drawn)


def test_cant_tell_needs_no_evidence_and_leaves_the_person_unconfirmed(client, drawn):  # noqa: F811
    """FR-43: can't tell needs no evidence. The person stays unconfirmed, the nightly queue
    does not ask again, and the person page can open a new check."""
    stages.grade(drawn)
    stages.people_queue(drawn)
    pid, item = min(checks(drawn).items())
    values = count(drawn, field_value)
    r = client.post(f"/items/{item.id}/decide", data={"choice": "accept"},
                    follow_redirects=False)
    assert r.status_code == 422 and "needs evidence" in r.text
    check_person(client, item.id, choice="unknown")
    assert count(drawn, field_value) == values and pid not in confirmed(drawn)
    with drawn.connect() as conn:
        d = conn.execute(select(decision).where(decision.c.review_item_id == item.id)).one()
    assert (d.action, d.evidence_kind) == ("unknown", "none")

    assert stages.people_queue(drawn)["created"] == 0 and pid not in checks(drawn)
    page = client.get(f"/people/{pid}").text
    assert "Check this person" in page
    r = client.post(f"/people/{pid}/check", follow_redirects=False)
    again = int(re.search(r"/items/(\d+)", r.headers["location"]).group(1))
    assert again != item.id and checks(drawn)[pid].created_by_curator is not None
    assert client.post(f"/people/{pid}/check", follow_redirects=False).headers["location"] \
        == r.headers["location"]  # the open check is reused
    check_person(client, again, choice="accept", person_kind="individual",
                 return_to=f"/people/{pid}", **EVIDENCE)
    assert pid in confirmed(drawn)


def test_a_check_no_longer_needed_is_superseded(drawn):  # noqa: F811
    """A person no longer credited on a focus song that is not golden (here, replaced on
    their one focus song) loses their open item."""
    stages.grade(drawn)
    stages.people_queue(drawn)
    with drawn.connect() as conn:
        found = people.needs(conn)
    pid = min(p for p, n in found.items() if n.songs == 1)
    with drawn.connect() as conn:
        rid, fld = next((c.recording_id, c.field) for c in people.credits_of(conn, pid)
                        if c.recording_id in grade_stage.focus_ids(conn))
    cur_id = curator_id(drawn)
    with drawn.begin() as conn:
        decide(conn, queue.raise_item(conn, cur_id, rid, fld, ""), cur_id, "enter", CITE,
               Credits([NewPerson("Someone Else Test")]))
    r = stages.people_queue(drawn)
    assert r["superseded"] >= 1 and pid in checks(drawn, "superseded")
    assert pid not in checks(drawn)


def test_the_screen_offers_the_curators_baseline_citations(client, drawn):  # noqa: F811
    """Product owner, 2026-12-30: the baseline citation is a starting point."""
    item = first_item(drawn)
    review(client, item)  # the music director confirmed with "HFGK vol. 3"
    rid = rid_of(drawn, item)
    stages.baseline_apply(drawn, VOCAB)
    stages.grade(drawn)
    stages.people_queue(drawn)
    with drawn.connect() as conn:
        md = view.person_ids(view.current_value(conn, "recording", rid, "music_director").value)
    page = client.get(f"/items/{checks(drawn)[md[0]].id}").text
    assert "HFGK vol. 3" in page and "Use this citation" in page
    assert 'data-citation="HFGK vol. 3"' in page


def test_a_song_waiting_for_people_becomes_text_golden_and_is_published_verified(
        client, drawn):  # noqa: F811
    """End to end: a settled song becomes text golden once its last person is confirmed
    (FR-50), and the publish shows it as Verified (status text_golden)."""
    item = first_item(drawn)
    review(client, item)
    rid = rid_of(drawn, item)
    stages.grade(drawn)
    settle_keeping_people(drawn, rid)
    stages.people_queue(drawn)
    todo = {p["person_id"] for p in
            song_grade(drawn, rid).reasons["people"]}
    assert todo and all(checks(drawn)[p].target["waiting"] >= 1 for p in todo)
    *first, last = sorted(todo)
    for pid in first:
        check_person(client, checks(drawn)[pid].id, choice="accept",
                     person_kind="individual", **EVIDENCE)
    assert song_grade(drawn, rid).bucket == "not_golden"
    page = client.get(f"/items/{checks(drawn)[last].id}").text
    assert re.search(r"\d+ songs? becomes? text golden", page)
    check_person(client, checks(drawn)[last].id, choice="accept", person_kind="individual",
                 **EVIDENCE)
    assert song_grade(drawn, rid).bucket == "text_golden"

    stages.publish(drawn, VOCAB)
    with drawn.connect() as conn:
        assert conn.execute(select(P.song.c.status).where(P.song.c.id == rid)
                            ).scalar_one() == "text_golden"
