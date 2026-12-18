"""The baseline review screen (design §11.2 "Baseline items", §14; spec FR-60, FR-43, AC-12;
slice 6 review, product owner 2026-12-17 and 2026-12-18)."""

import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text, update

from verimu.catalog import stages
from verimu.catalog.model.tables import (
    baseline_label,
    decision,
    field_value,
    person,
    review_item,
    review_timer,
)
from verimu.catalog.review import auth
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


def test_screen_shows_every_field_with_the_four_source_fields_below(client, drawn):
    """Product owner, 2026-12-17: all fields shown; title and film highlighted at the top;
    release year, singers, music director and lyricist below them."""
    home = client.get("/").text
    assert "0 of 20 done" in home and "/next?kind=baseline" in home
    r = client.get("/next?kind=baseline", follow_redirects=False)
    m = re.fullmatch(r"/items/(\d+)\?kind=baseline", r.headers["location"])
    item = int(m.group(1))
    page = client.get(r.headers["location"]).text
    assert "anchor-box" in page and "first-line" in page
    rows = re.findall(r'<tr class="label-row( anchor)?">\s*<th scope="row">([^<]+)</th>', page)
    assert rows == [(" anchor", "Title"), (" anchor", "Film / album"), ("", "Release year"),
                    ("", "Singers"), ("", "Music director"), ("", "Lyricist")]
    assert page.index("Film / album") < page.index("Source values to check") \
        < page.index("Release year")
    with drawn.connect() as conn:
        rid = conn.execute(select(review_item.c.target["entity_id"].as_integer())
                           .where(review_item.c.id == item)).scalar_one()
        year = B.shown_values(conn, rid)[2].text
    assert year and f">{year}" in page


def test_each_field_needs_evidence_except_unknown(client, drawn):
    """FR-43: every action but mark unknown needs evidence."""
    item = first_item(drawn)
    client.get(f"/items/{item}")
    r = client.post(f"/items/{item}/decide", data=all_fields("confirm"))
    assert r.status_code == 422 and "Title: A citation needs a description" in r.text
    r = client.post(f"/items/{item}/decide", data={**all_fields("confirm"),
                                                   "action_lyricist": ""})
    assert r.status_code == 422 and "Lyricist: choose confirm, correct or unknown" in r.text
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
                      value_release_year="1961", action_lyricist="unknown")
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
    assert by["singers"] == ({"names": ["Geeta Dutt", "Nobody New", "Another Person"]},
                             "enter", "LP sleeve")
    assert by["release_year"] == (1961, "enter", "HFGK vol. 3")
    assert by["lyricist"][1:] == ("unknown", None)
    assert by["title"][1] == "accept" and by["title"][0]["text"]
    assert sum(s for *_, s in rows) == 125 and max(s for *_, s in rows) == 21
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
