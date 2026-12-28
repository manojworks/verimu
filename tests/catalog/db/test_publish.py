"""The published schema and the sync (music player plan §5; slice P1; product owner
2026-12-25 and 2026-12-26). Against a real PostgreSQL, through the curator app."""

import re

from sqlalchemy import func, select

from verimu.catalog import stages
from verimu.catalog.model import published as P
from verimu.catalog.model.tables import baseline_member, pipeline_run, review_item
from verimu.catalog.model.tables import person as catalog_person
from verimu.catalog.model.tables import recording as catalog_recording
from verimu.catalog.normalize import categories as C
from verimu.catalog.normalize import comparison_key as key
from verimu.catalog.publish.build import Ref
from verimu.catalog.publish.sync import _ref_id

from .test_baseline_screen import all_fields, client, drawn, first_item  # noqa: F401
from .test_focus import segmented  # noqa: F401
from .test_lists import catalog  # noqa: F401

VOCAB = C.load()
FORM = dict(evidence_kind="citation", citation="HFGK vol. 3",
            action_singers="correct", value_singers="Geeta Dutt\nNobody New",
            citation_singers="LP sleeve", action_release_year="correct",
            value_release_year="1961", action_lyricist="unknown", action_actors="absent",
            action_categories="correct", tag_categories_0="Love Songs",
            value_categories="Wedding Night", citation_categories="a love song",
            action_lyrics_roman="unknown", action_lyrics_devanagari="unknown")


def review(client, item: int, **over) -> None:  # noqa: F811
    r = client.post(f"/items/{item}/decide", data=all_fields("confirm", **(FORM | over)),
                    follow_redirects=False)
    assert r.status_code == 303, r.text


def rid_of(engine, item: int) -> int:
    with engine.connect() as conn:
        return conn.execute(select(baseline_member.c.recording_id)
                            .where(baseline_member.c.review_item_id == item)).scalar_one()


def count(conn, table) -> int:
    return conn.execute(select(func.count()).select_from(table)).scalar_one()


def runs(engine) -> int:
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(pipeline_run)
                            .where(pipeline_run.c.stage == "publish")).scalar_one()


def test_a_song_is_published_once_its_baseline_item_is_done(client, drawn):  # noqa: F811
    r = stages.publish(drawn, VOCAB)
    assert (r["published"], r["added"], r["categories_written"]) == (0, 0, len(VOCAB.names))
    assert stages.publish(drawn, VOCAB)["unchanged"] and runs(drawn) == 1

    item = first_item(drawn)
    review(client, item)
    rid = rid_of(drawn, item)
    r = stages.publish(drawn, VOCAB)
    assert (r["published"], r["added"], r["changed"]) == (1, 1, 0)
    assert "Nobody New" in "; ".join(r["unlinked"])
    with drawn.connect() as conn:
        song = conn.execute(select(P.song).where(P.song.c.id == rid)).one()
        assert (song.release_year, song.status) == (1961, "reviewed")
        singers = conn.execute(
            select(P.person.c.name_en, P.person.c.linked)
            .join(P.song_credit, P.song_credit.c.person_id == P.person.c.id)
            .where(P.song_credit.c.song_id == rid, P.song_credit.c.role == "singer")
            .order_by(P.song_credit.c.position)).all()
        assert [n for n, _ in singers] == ["Geeta Dutt", "Nobody New"]
        assert ("Nobody New", False) in singers
        assert not conn.execute(select(P.song_credit).where(
            P.song_credit.c.song_id == rid, P.song_credit.c.role == "actor")).all()
        cats = conn.execute(select(P.category.c.name, P.category.c.kind)
                            .join(P.song_category,
                                  P.song_category.c.category_id == P.category.c.id)
                            .where(P.song_category.c.song_id == rid)).all()
        assert sorted(cats) == [("Love Songs", "category"), ("Wedding Night", "typed")]
        origins = dict(conn.execute(select(P.song_attribute.c.attribute,
                                           P.song_attribute.c.origin)
                                    .where(P.song_attribute.c.song_id == rid)).all())
        assert origins["release_year"] == "label" and origins["lyricist"] == "source"
        changes = conn.execute(select(P.song_change.c.reason)).scalars().all()
        assert changes == ["new_song"] * 10
        search = conn.execute(select(P.song_search).where(P.song_search.c.song_id == rid)).one()
        assert key("Geeta Dutt") in search.keys and search.lyrics is not None
    assert stages.publish(drawn, VOCAB)["unchanged"] and runs(drawn) == 2


def test_a_curator_decision_wins_and_is_logged(client, drawn):  # noqa: F811
    item = first_item(drawn)
    review(client, item)
    rid = rid_of(drawn, item)
    stages.publish(drawn, VOCAB)
    r = client.post(f"/songs/{rid}/flag", data={"field": "release_year"},
                    follow_redirects=False)
    fix = int(re.search(r"/items/(\d+)", r.headers["location"]).group(1))
    r = client.post(f"/items/{fix}/decide", follow_redirects=False, data={
        "action": "enter", "value": "1962", "evidence_kind": "citation",
        "citation": "Film certificate"})
    assert r.status_code == 303, r.text
    r = stages.publish(drawn, VOCAB)
    assert (r["changed"], r["added"]) == (1, 0)
    with drawn.connect() as conn:
        assert conn.execute(select(P.song.c.release_year).where(P.song.c.id == rid)
                            ).scalar_one() == 1962
        change = conn.execute(select(P.song_change).where(P.song_change.c.reason == "changed")
                              ).one()
        assert (change.attribute, change.old_value, change.new_value) == (
            "release_year", 1961, 1962)
        origin = conn.execute(select(P.song_attribute.c.origin).where(
            P.song_attribute.c.song_id == rid,
            P.song_attribute.c.attribute == "release_year")).scalar_one()
    assert origin == "decision"


def test_not_a_song_is_never_published_and_a_marked_song_is_removed(client, drawn):  # noqa: F811
    item = first_item(drawn)
    review(client, item)
    rid = rid_of(drawn, item)
    with drawn.connect() as conn:
        second = conn.execute(select(func.min(review_item.c.id)).where(
            review_item.c.kind == "baseline", review_item.c.state == "open")).scalar_one()
    r = client.post(f"/items/{second}/decide", follow_redirects=False, data={
        "not_a_song": "1", "evidence_kind": "assertion", "justification": "An index page"})
    assert r.status_code == 303
    assert stages.publish(drawn, VOCAB)["published"] == 1

    r = client.post(f"/songs/{rid}/flag", data={"field": "record_kind"},
                    follow_redirects=False)
    fix = int(re.search(r"/items/(\d+)", r.headers["location"]).group(1))
    client.post(f"/items/{fix}/decide", data={
        "action": "enter", "value": "not_a_song", "evidence_kind": "assertion",
        "justification": "A list page"})
    r = stages.publish(drawn, VOCAB)
    assert (r["published"], r["removed"]) == (0, 1)
    with drawn.connect() as conn:
        assert count(conn, P.song) == 0 and count(conn, P.song_attribute) == 0
        assert count(conn, P.person) > 0  # people keep their published ids
        removed = conn.execute(select(P.song_change).where(P.song_change.c.reason == "removed")
                               ).one()
    assert removed.song_id == rid and removed.old_value["en"]


def test_without_the_change_log_the_published_rows_are_the_same(client, drawn):  # noqa: F811
    review(client, first_item(drawn))
    stages.publish(drawn, VOCAB, change_log=False)
    with drawn.connect() as conn:
        assert count(conn, P.song_change) == 0
        assert count(conn, P.song) == 1 and count(conn, P.song_attribute) == 10
    assert stages.publish(drawn, VOCAB, change_log=False)["unchanged"]


def test_a_name_linked_later_keeps_its_published_id(client, drawn):  # noqa: F811
    """Plan §5.2: an unlinked person gets a catalog id on the same published row."""
    review(client, first_item(drawn))
    stages.publish(drawn, VOCAB)
    with drawn.begin() as conn:
        before = conn.execute(select(P.person.c.id).where(P.person.c.name_en == "Nobody New")
                              ).scalar_one()
        pid = conn.execute(select(func.min(catalog_person.c.id))).scalar_one()
        assert _ref_id(conn, P.person, "catalog_person_id",
                       Ref(pid, "Nobody New", key("Nobody New"), "credited")) == before
        assert conn.execute(select(P.person.c.linked).where(P.person.c.id == before)
                            ).scalar_one() is True


def test_a_corrected_attribute_keeps_the_catalog_value_and_the_title_has_its_own_keys(
        client, drawn):  # noqa: F811
    """Slice P2: `source_value` feeds the internal view's "What the curator changed"
    (plan §7.1); `title_keys` ranks title matches first (plan §6.1)."""
    item = first_item(drawn)
    review(client, item)
    rid = rid_of(drawn, item)
    stages.publish(drawn, VOCAB)
    with drawn.connect() as conn:
        rows = {r.attribute: r for r in conn.execute(
            select(P.song_attribute).where(P.song_attribute.c.song_id == rid))}
        search = conn.execute(select(P.song_search).where(P.song_search.c.song_id == rid)).one()
        title = conn.execute(select(P.song.c.title_en).where(P.song.c.id == rid)).scalar_one()
    year = rows["release_year"]
    assert (year.answer, year.value) == ("correct", 1961)
    assert year.source_value != 1961  # the catalog's own year
    assert [p["name"] for p in rows["singers"].source_value] != ["Geeta Dutt", "Nobody New"]
    assert rows["title"].answer == "confirm" and rows["title"].source_value is None
    assert search.title_keys == key(title) and key("Geeta Dutt") not in search.title_keys


def test_the_summary_counts_the_catalog_and_the_reviewed_songs(client, drawn):  # noqa: F811
    """Slice P2 (product owner, 2026-12-28): one row of counts for the internal view."""
    stages.publish(drawn, VOCAB)
    with drawn.connect() as conn:
        first = conn.execute(select(P.summary)).one()
        recordings = conn.execute(select(func.count()).select_from(catalog_recording)
                                  ).scalar_one()
    assert (first.catalog_songs, first.reviewed) == (recordings, 0)
    review(client, first_item(drawn))
    r = stages.publish(drawn, VOCAB)
    assert r["summary_written"]["reviewed"] == 1
    with drawn.connect() as conn:
        row = conn.execute(select(P.summary)).one()
    assert row.reviewed == 1 and row.reviewed_popular + row.reviewed_long_tail <= 1
    assert row.catalog_popular + row.catalog_long_tail <= row.catalog_songs
    assert stages.publish(drawn, VOCAB)["unchanged"]
