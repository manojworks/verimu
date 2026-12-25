"""The baseline review screen (design §11.2 "Baseline items", §14; spec FR-60, FR-61, FR-43,
AC-12; slice 6 review, product owner 2026-12-17 and 2026-12-18; nine attributes, slice 8a,
product owner 2026-12-24)."""

import html
import re
from urllib.parse import quote_plus

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text, update

from verimu.catalog import stages
from verimu.catalog.model.tables import (
    baseline_label,
    baseline_member,
    decision,
    field_value,
    focus_member,
    focus_set,
    person,
    review_item,
    review_timer,
)
from verimu.catalog.normalize import categories as category_list
from verimu.catalog.review import auth, view
from verimu.catalog.review import baseline as B
from verimu.catalog.review.app import create_app

from .test_focus import segmented  # noqa: F401  (fixture)
from .test_lists import catalog  # noqa: F401  (fixture)

PASSWORD = "correct horse"


@pytest.fixture
def drawn(segmented):  # noqa: F811
    stages.focus_draw(segmented, 7, "product owner, test")
    stages.baseline_draw(segmented, 11)
    with segmented.begin() as conn:
        auth.add_curator(conn, "asha", PASSWORD)
    return segmented


@pytest.fixture
def client(drawn):
    c = TestClient(create_app(drawn, "s" * 32))
    r = c.post("/login", data={"name": "asha", "password": PASSWORD, "next": "/"},
               follow_redirects=False)
    assert r.status_code == 303
    return c


def first_item(engine) -> int:
    with engine.connect() as conn:
        return conn.execute(select(func.min(review_item.c.id))
                            .where(review_item.c.kind == "baseline")).scalar_one()


def all_fields(action: str, **extra) -> dict[str, str]:
    return {**{f"action_{f.name}": action for f in B.FIELDS}, **extra}


def test_screen_shows_all_nine_attributes_with_the_anchor_on_top(client, drawn):
    """Product owner, 2026-12-17: all fields shown; title and film highlighted at the top.
    2026-12-24: all nine text attributes (P-01), so actors, categories and lyrics too."""
    home = client.get("/").text
    assert "0 of 20 done" in home and "/next?kind=baseline" in home
    r = client.get("/next?kind=baseline", follow_redirects=False)
    m = re.fullmatch(r"/items/(\d+)\?kind=baseline", r.headers["location"])
    item = int(m.group(1))
    page = client.get(r.headers["location"]).text
    assert "anchor-box" in page and "first-line" in page
    rows = re.findall(r'<tr class="label-row( anchor)?">\s*<th scope="row">([^<]+)</th>', page)
    assert rows == [(" anchor", "Title"), (" anchor", "Film / album"), ("", "Release year"),
                    ("", "Singers"), ("", "Music director"), ("", "Lyricist"),
                    ("", "Actors"), ("", "Categories"), ("", "Lyrics (Roman)"),
                    ("", "Lyrics (Devanagari)")]
    assert page.count('value="absent"') == 9 and "Save all" in page
    assert "How do you know?" in page and "Justification" not in page  # 2026-12-24
    assert 'id="how-used"' in page and "Nothing in the catalog changes when you save" in page
    assert page.index('id="how-used"') < page.index('id="baseline-form"')
    assert page.index("Film / album") < page.index("Source values to check") \
        < page.index("Release year")
    with drawn.connect() as conn:
        rid = conn.execute(select(review_item.c.target["entity_id"].as_integer())
                           .where(review_item.c.id == item)).scalar_one()
        year = B.shown_values(conn, rid)[2].text
    assert year and f">{year}" in page


def test_categories_are_tick_boxes_from_the_list(client, drawn):
    """Spec FR-25 (product owner, 2026-12-25): the category list as tick boxes, the shown
    categories ticked, the kept tags in their own group, and a box for a new category."""
    page = client.get(f"/items/{first_item(drawn)}").text
    boxes = re.findall(r'name="tag_categories_(\d+)" value="([^"]+)"', page)
    vocab = category_list.load()
    assert [html.unescape(v) for _, v in boxes][:len(vocab.names)] == list(vocab.names)
    assert "Other tags" in page and "A category not on the list" in page
    assert "Sentimental Songs" in page


def test_google_search_for_the_title_sits_right_after_it(client, drawn):
    """Product owner, 2026-12-24: a Google search for the song title, right after the
    title, with the words joined by '+'."""
    item = first_item(drawn)
    page = client.get(f"/items/{item}").text
    with drawn.connect() as conn:
        rid = conn.execute(select(review_item.c.target["entity_id"].as_integer())
                           .where(review_item.c.id == item)).scalar_one()
        title = B.shown_values(conn, rid)[0].text
    m = re.search(r'id="google-search"[^>]*\s+href="https://www\.google\.com/search\?q=([^"]+)"',
                  page)
    assert m and m.group(1) == quote_plus(title)
    assert page.count('id="google-search"') == 1
    assert page.index(f"{title}</a>") < page.index('id="google-search"') \
        < page.index("first-line")


def test_each_field_needs_evidence_except_unknown(client, drawn):
    """FR-43: every action but mark unknown needs evidence."""
    item = first_item(drawn)
    client.get(f"/items/{item}")
    r = client.post(f"/items/{item}/decide", data=all_fields("confirm"))
    assert r.status_code == 422 and "Title: A citation needs a description" in r.text
    r = client.post(f"/items/{item}/decide", data={**all_fields("confirm"),
                                                   "action_lyricist": ""})
    assert r.status_code == 422 and \
        "Lyricist: choose confirm, correct, absent or unknown" in r.text
    r = client.post(f"/items/{item}/decide", data=all_fields("unknown"),
                    follow_redirects=False)
    assert r.status_code == 303
    with drawn.connect() as conn:
        labels = conn.execute(select(baseline_label.c.field, baseline_label.c.value)).all()
        kinds = set(conn.execute(select(decision.c.evidence_kind)).scalars())
    assert sorted(f for f, _ in labels) == sorted(f.name for f in B.FIELDS)
    assert all(v is None for _, v in labels) and kinds == {"none"}


def test_labels_split_time_and_leave_the_catalog_unchanged(client, drawn):
    """One decision and one label per field; the logged time is split exactly (AC-12);
    labels are text and never create people or change values (FR-60; 2026-12-18)."""
    item = first_item(drawn)
    client.get(f"/items/{item}")
    with drawn.begin() as conn:
        timer = conn.execute(select(review_timer.c.id)
                             .where(review_timer.c.review_item_id == item)).scalar_one()
        conn.execute(update(review_timer).where(review_timer.c.id == timer)
                     .values(last_beat_at=text("now() - interval '125 seconds'")))
        values_before = conn.execute(select(func.count()).select_from(field_value)).scalar_one()
        people_before = conn.execute(select(func.count()).select_from(person)).scalar_one()
    form = all_fields("confirm", evidence_kind="citation", citation="HFGK vol. 3",
                      timer_id=str(timer), action_singers="correct",
                      value_singers="Geeta Dutt\nNobody New; Another Person",
                      citation_singers="LP sleeve", action_release_year="correct",
                      value_release_year="1961", action_lyricist="unknown",
                      action_actors="absent", action_categories="correct",
                      value_categories="Sad", citation_categories="a lament for a lost love",
                      action_lyrics_roman="unknown", action_lyrics_devanagari="unknown")
    r = client.post(f"/items/{item}/decide", data=form, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/next"
    with drawn.connect() as conn:
        rows = conn.execute(select(baseline_label.c.field, baseline_label.c.value,
                                   decision.c.action, decision.c.citation,
                                   decision.c.seconds_spent)
                            .join(decision, decision.c.id == baseline_label.c.decision_id)
                            ).all()
        assert conn.execute(select(func.count()).select_from(field_value)).scalar_one() \
            == values_before
        assert conn.execute(select(func.count()).select_from(person)).scalar_one() \
            == people_before
        assert conn.execute(select(review_item.c.state).where(review_item.c.id == item)
                            ).scalar_one() == "done"
    by = {f: (v, a, c) for f, v, a, c, _ in rows}
    assert len(rows) == 10
    assert by["actors"] == ({"absent": True}, "enter", "HFGK vol. 3")
    assert by["categories"] == ({"tags": ["Sad Songs"]}, "enter", None)  # FR-25
    assert by["singers"] == ({"names": ["Geeta Dutt", "Nobody New", "Another Person"]},
                             "enter", "LP sleeve")
    assert by["release_year"] == (1961, "enter", "HFGK vol. 3")
    assert by["lyricist"][1:] == ("unknown", None)
    assert by["title"][1] == "accept" and by["title"][0]["text"]
    assert sum(s for *_, s in rows) == 125 and max(s for *_, s in rows) == 13
    assert "1 of 20 done" in client.get("/").text


def test_confirm_needs_a_source_value():
    sample = {"release_year": "1960", "lyricist": ""}
    shown = [B.Shown(f, sample.get(f.name, "x"), ["x"]) for f in B.FIELDS]
    with pytest.raises(B.DecisionError, match="Lyricist: the source has no value"):
        B.parse(all_fields("confirm", citation="c"), shown)
    with pytest.raises(B.DecisionError, match="Release year: a year is a number"):
        B.parse(all_fields("unknown", action_release_year="correct",
                           value_release_year="sixties", citation="c"), shown)
    assert B.split_seconds(125, 6) == [21, 21, 21, 21, 21, 20]
    assert B.split_seconds(125, 9) == [14] * 8 + [13]


def test_confirmed_lyrics_are_tied_to_the_text_shown(client, drawn):
    """Design §11.2: lyrics are checked in each script, for the right song and complete; a
    confirmation records the script and a SHA-256 of the text the curator saw."""
    with drawn.connect() as conn:
        items = conn.execute(select(review_item.c.id, review_item.c.target)
                             .where(review_item.c.kind == "baseline")
                             .order_by(review_item.c.id)).all()
        with_lyrics = [(i, s) for i, t in items for s in B.shown_values(
            conn, int(t["entity_id"])) if s.field.kind == "lyrics" and s.text]
    if not with_lyrics:
        pytest.skip("no baseline record with lyrics in the fixture")
    item, lyrics = with_lyrics[0]
    page = client.get(f"/items/{item}").text
    name = lyrics.field.name
    assert "<details>" in page and f'name="problem_{name}"' in page
    form = {**all_fields("unknown"), f"action_{name}": "confirm", "citation": "LP sleeve"}
    r = client.post(f"/items/{item}/decide", data=form, follow_redirects=False)
    assert r.status_code == 303
    with drawn.connect() as conn:
        value = conn.execute(select(baseline_label.c.value)
                             .where(baseline_label.c.field == name)).scalar_one()
    assert value == {"verdict": "right", "script": lyrics.script,
                     "sha256": B.text_sha256(lyrics.text)}


def test_not_a_song_closes_the_record_and_leaves_the_focus_set(client, drawn):
    """Product owner, 2026-12-25: a record that is no song at all is closed with one
    decision and the shared evidence. It is labelled for the baseline, decided on the catalog
    (`record_kind`), left out of the next focus-set version, and can be restored."""
    item = first_item(drawn)
    with drawn.connect() as conn:
        rid = conn.execute(select(baseline_member.c.recording_id)
                           .where(baseline_member.c.review_item_id == item)).scalar_one()
        fields_before = conn.execute(select(func.count()).select_from(field_value)
                                     .where(field_value.c.entity_id == rid)).scalar_one()
    page = client.get(f"/items/{item}").text
    assert 'id="not-a-song"' in page and "Not a song." in page
    r = client.post(f"/items/{item}/decide", data={"not_a_song": "1"})
    assert r.status_code == 422 and "Not a song: A citation needs" in r.text
    r = client.post(f"/items/{item}/decide", follow_redirects=False, data={
        "not_a_song": "1", "evidence_kind": "assertion",
        "justification": "The source page is an album index, not one song"})
    assert r.status_code == 303
    with drawn.connect() as conn:
        labels = conn.execute(select(baseline_label.c.field, baseline_label.c.value)).all()
        assert labels == [("record_kind", {"not_a_song": True})]
        decided = conn.execute(select(decision.c.action, decision.c.evidence_kind)).all()
        assert decided == [("enter", "assertion")]
        kind = view.current_value(conn, "recording", rid, "record_kind")
        assert (kind.value, kind.status, kind.decision_id is not None) == \
            ("not_a_song", "verified", True)
        assert conn.execute(select(func.count()).select_from(field_value)
                            .where(field_value.c.entity_id == rid)).scalar_one() \
            == fields_before + 1
        assert conn.execute(select(review_item.c.state).where(review_item.c.id == item)
                            ).scalar_one() == "done"
        assert view.not_songs(conn) == {rid}
    assert 'id="not-a-song"' in client.get(f"/songs/{rid}").text

    report = stages.focus_grow(drawn, "not a song removed")
    assert report["version"] == 2 and report["removed_not_songs"] == 1
    with drawn.connect() as conn:
        v2 = conn.execute(select(focus_set.c.id).where(focus_set.c.version == 2)).scalar_one()
        assert rid not in set(conn.execute(select(focus_member.c.recording_id)
                                           .where(focus_member.c.focus_set_id == v2)).scalars())

    # Restored from the song page: Flag or correct on "Is it a song?".
    r = client.post(f"/songs/{rid}/flag", data={"field": "record_kind"}, follow_redirects=False)
    restore = r.headers["location"]
    page = client.get(restore).text
    assert 'name="value" value="song"' in page and 'name="value" value="not_a_song"' in page
    item2 = int(re.search(r"/items/(\d+)", restore).group(1))
    r = client.post(f"/items/{item2}/decide", follow_redirects=False, data={
        "action": "enter", "value": "song", "evidence_kind": "citation",
        "citation": "Film credits on YouTube"})
    assert r.status_code == 303
    with drawn.connect() as conn:
        assert view.not_songs(conn) == set()
        history = conn.execute(select(field_value.c.value).where(
            field_value.c.entity_id == rid, field_value.c.field == "record_kind")
            .order_by(field_value.c.id)).scalars().all()
    assert history == ["not_a_song", "song"]
    assert 'id="not-a-song"' not in client.get(f"/songs/{rid}").text
