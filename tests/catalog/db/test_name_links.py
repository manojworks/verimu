"""Name links (design §11.7; slice 15; product owner, 2026-12-29). A reviewer links a typed
name to a catalog person or album, a new one, or can't tell. Against a real PostgreSQL,
through the curator app."""

from sqlalchemy import func, select

from verimu.catalog import stages
from verimu.catalog.model import published as P
from verimu.catalog.model.tables import (
    decision,
    name_link,
    pipeline_run,
    review_item,
)
from verimu.catalog.model.tables import person as catalog_person
from verimu.catalog.review import view

from .test_baseline_screen import all_fields, client, drawn, first_item  # noqa: F401
from .test_focus import segmented  # noqa: F401
from .test_lists import catalog  # noqa: F401
from .test_publish import FORM, VOCAB, rid_of

EVIDENCE = {"evidence_kind": "citation", "citation": "Film credits, Wikipedia"}


def review(client, item: int, singers: str) -> None:  # noqa: F811
    r = client.post(f"/items/{item}/decide", follow_redirects=False,
                    data=all_fields("confirm", **(FORM | {"value_singers": singers})))
    assert r.status_code == 303, r.text


def uncredited_person(engine, rid: int) -> tuple[int, str]:
    """A catalog person not credited on this song, with a name no one else shares."""
    with engine.connect() as conn:
        credited = set()
        for fld in ("singers", "music_director", "lyricist", "on_screen_performers"):
            v = view.current_value(conn, "recording", rid, fld)
            credited |= set(view.person_ids(v.value)) if v else set()
        ids = conn.execute(select(catalog_person.c.id).order_by(catalog_person.c.id)).scalars()
        names = view.names(conn, "person", list(ids))
    seen: dict[str, list[int]] = {}
    for i, n in names.items():
        seen.setdefault(str(n).casefold(), []).append(i)
    return next((i, str(n)) for i, n in sorted(names.items())
                if i not in credited and len(seen[str(n).casefold()]) == 1)


def items(engine, state: str | None = None) -> list:
    with engine.connect() as conn:
        q = select(review_item).where(review_item.c.kind == "name_link")
        if state:
            q = q.where(review_item.c.state == state)
        return conn.execute(q.order_by(review_item.c.id)).all()


def item_for(engine, name: str):
    return next(i for i in items(engine) if i.target["name"] == name)


def singers(engine, rid: int) -> list[tuple[str, bool, int | None]]:
    with engine.connect() as conn:
        return conn.execute(
            select(P.person.c.name_en, P.person.c.linked, P.person.c.catalog_person_id)
            .join(P.song_credit, P.song_credit.c.person_id == P.person.c.id)
            .where(P.song_credit.c.song_id == rid, P.song_credit.c.role == "singer")
            .order_by(P.song_credit.c.position)).all()


def runs(engine) -> int:
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(pipeline_run).where(
            pipeline_run.c.stage == "names_queue")).scalar_one()


def setup(client, drawn):  # noqa: F811
    item = first_item(drawn)
    rid = rid_of(drawn, item)
    pid, pname = uncredited_person(drawn, rid)
    review(client, item, f"Geeta Dutt\nNobody New\n{pname}")
    stages.publish(drawn, VOCAB)
    return rid, pid, pname


def test_one_band_5_item_per_name_the_publish_could_not_link(client, drawn):  # noqa: F811
    rid, pid, pname = setup(client, drawn)
    r = stages.names_queue(drawn, VOCAB)
    got = {(i.target["field"], i.target["name"], i.target["step"]) for i in items(drawn)}
    assert ("singers", "Nobody New", "unlinked") in got
    assert ("singers", pname, "by_name") in got
    assert r["created"] == len(got) and runs(drawn) == 1
    assert {(i.band, i.state, i.is_core) for i in items(drawn)} == {(5, "open", False)}
    assert all(i.segment in ("popular", "long_tail") for i in items(drawn))
    assert stages.names_queue(drawn, VOCAB)["created"] == 0 and runs(drawn) == 1  # rule 10

    home = client.get("/").text
    assert "Name links" in home and "/next?kind=name_link" in home


def test_the_screen_shows_the_typed_name_and_the_candidates(client, drawn):  # noqa: F811
    rid, pid, pname = setup(client, drawn)
    stages.names_queue(drawn, VOCAB)
    it = item_for(drawn, pname)
    page = client.get(f"/items/{it.id}").text
    assert "Song attribute: <b>Singer</b>" in page  # product owner, 2026-12-30
    assert f"The curator entered “{pname}” as a singer of this song." in page
    assert f"<mark>{pname}</mark>" in page and "Credited as" in page
    assert f'value="same:{pid}"' in page and "same name" in page
    assert "new to the catalog" in page and "Can't tell" in page
    assert "google.com/search" in page


def test_a_name_in_two_attributes_says_each_is_a_separate_item(client, drawn):  # noqa: F811
    """Product owner, 2026-12-30: one person can be singer and lyricist of a song; each
    attribute is its own item, and the screen says so."""
    item = first_item(drawn)
    r = client.post(f"/items/{item}/decide", follow_redirects=False, data=all_fields(
        "confirm", **(FORM | {"value_singers": "Nobody New", "action_lyricist": "correct",
                              "value_lyricist": "Nobody New", "citation_lyricist": "LP"})))
    assert r.status_code == 303, r.text
    stages.publish(drawn, VOCAB)
    stages.names_queue(drawn, VOCAB)
    singer = next(i for i in items(drawn) if i.target["name"] == "Nobody New"
                  and i.target["field"] == "singers")
    page = client.get(f"/items/{singer.id}").text
    assert "“Nobody New” is also entered as Lyricist of this song" in page
    assert any(i.target["field"] == "lyricist" for i in items(drawn))


def test_same_as_a_catalog_person_links_for_good(client, drawn):  # noqa: F811
    rid, pid, pname = setup(client, drawn)
    stages.names_queue(drawn, VOCAB)
    it = item_for(drawn, pname)
    r = client.post(f"/items/{it.id}/decide", data={"choice": f"same:{pid}"},
                    follow_redirects=False)
    assert r.status_code == 422 and "evidence" in r.text  # every action but can't tell
    r = client.post(f"/items/{it.id}/decide", data={"choice": f"same:{pid}", **EVIDENCE},
                    follow_redirects=False)
    assert r.status_code == 303, r.text
    with drawn.connect() as conn:
        link = conn.execute(select(name_link)).one()
        d = conn.execute(select(decision).where(decision.c.id == link.decision_id)).one()
    assert (link.outcome, link.person_id, link.field, d.action) == ("same", pid, "singers",
                                                                    "accept")
    r = client.post(f"/items/{it.id}/decide", data={"choice": f"same:{pid}", **EVIDENCE},
                    follow_redirects=False)
    assert r.status_code == 422 and "already been decided" in r.text

    stages.publish(drawn, VOCAB)
    assert (pname, True, pid) in singers(drawn, rid)
    with drawn.connect() as conn:
        matches = conn.execute(select(P.song_attribute.c.matches).where(
            P.song_attribute.c.song_id == rid,
            P.song_attribute.c.attribute == "singers")).scalar_one()
    assert {"name": pname, "catalog_id": pid, "step": "decision"} in matches


def test_a_new_person_is_created_with_the_decision(client, drawn):  # noqa: F811
    rid, _, _ = setup(client, drawn)
    stages.names_queue(drawn, VOCAB)
    it = item_for(drawn, "Nobody New")
    with drawn.connect() as conn:
        people = conn.execute(select(func.count()).select_from(catalog_person)).scalar_one()
    r = client.post(f"/items/{it.id}/decide", follow_redirects=False, data={
        "choice": "new", "new_name": "Nobody  New", "person_kind": "individual", **EVIDENCE})
    assert r.status_code == 303, r.text
    with drawn.connect() as conn:
        link = conn.execute(select(name_link)).one()
        assert conn.execute(select(func.count()).select_from(catalog_person)
                            ).scalar_one() == people + 1
        assert view.names(conn, "person", [link.person_id]) == {link.person_id: "Nobody New"}
        made = conn.execute(select(catalog_person.c.decision_id).where(
            catalog_person.c.id == link.person_id)).scalar_one()
    assert link.outcome == "new" and made == link.decision_id

    r = stages.publish(drawn, VOCAB)
    assert not any("Nobody New" in u for u in r["unlinked"])
    assert ("Nobody New", True, link.person_id) in singers(drawn, rid)
    assert stages.names_queue(drawn, VOCAB)["created"] == 0


def test_cant_tell_needs_no_evidence_and_leaves_the_name_as_typed(client, drawn):  # noqa: F811
    rid, _, _ = setup(client, drawn)
    stages.names_queue(drawn, VOCAB)
    it = item_for(drawn, "Nobody New")
    r = client.post(f"/items/{it.id}/decide", data={"choice": "unknown"},
                    follow_redirects=False)
    assert r.status_code == 303, r.text
    r = stages.publish(drawn, VOCAB)
    assert not any("Nobody New" in u for u in r["unlinked"])  # decided, so not reported
    assert ("Nobody New", False, None) in singers(drawn, rid)
    with drawn.connect() as conn:
        link = conn.execute(select(name_link)).one()
    assert (link.outcome, link.person_id, link.album_id) == ("unknown", None, None)
    assert stages.names_queue(drawn, VOCAB)["created"] == 0


def test_a_choice_is_required(client, drawn):  # noqa: F811
    setup(client, drawn)
    stages.names_queue(drawn, VOCAB)
    it = item_for(drawn, "Nobody New")
    r = client.post(f"/items/{it.id}/decide", data=EVIDENCE, follow_redirects=False)
    assert r.status_code == 422 and "Choose the catalog person" in r.text
    r = client.post(f"/items/{it.id}/decide", data={"choice": "same:99999999", **EVIDENCE},
                    follow_redirects=False)
    assert r.status_code == 422 and "does not exist" in r.text
    assert items(drawn, "open")
