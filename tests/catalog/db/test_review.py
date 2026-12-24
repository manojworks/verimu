"""The curator app (design §11; WP9): login, queue, decisions, time logging, search, song page.

Runs against a catalog seeded from seed_data.py: songs s1 to s6.
"""

import re
from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, insert, select, text, update
from typer.testing import CliRunner

from verimu.catalog import stages
from verimu.catalog.config import get_settings
from verimu.catalog.model.tables import (
    comparison_key,
    decision,
    entity_origin,
    field_value,
    field_value_source,
    person,
    review_item,
    review_timer,
)
from verimu.catalog.review import auth, queue, timelog
from verimu.catalog.review.app import create_app
from verimu.catalog.review.decisions import (
    Credits,
    DecisionError,
    Evidence,
    NewAlbum,
    NewPerson,
    decide,
)
from verimu.catalog.review.view import current_value
from verimu.cli import app as cli_app

from .seed_data import build_seeded

PASSWORD = "correct horse"
CITATION = Evidence("citation", "Film credits on the original LP")


@pytest.fixture
def seeded(fresh_catalog, seed_source_url, tmp_path) -> Iterator[tuple[Engine, object]]:
    mapping = build_seeded(fresh_catalog, seed_source_url, tmp_path)
    yield fresh_catalog, mapping


@pytest.fixture
def engine(seeded) -> Engine:
    return seeded[0]


@pytest.fixture
def curator_id(engine) -> int:
    with engine.begin() as conn:
        return auth.add_curator(conn, "asha", PASSWORD).id


@pytest.fixture
def client(seeded, curator_id) -> TestClient:
    engine, mapping = seeded
    c = TestClient(create_app(engine, "s" * 32, mapping.columns))
    r = c.post("/login", data={"name": "asha", "password": PASSWORD, "next": "/"},
               follow_redirects=False)
    assert r.status_code == 303
    return c


def rec(conn, song_id: str) -> int:
    return conn.execute(select(entity_origin.c.entity_id).where(
        entity_origin.c.entity_type == "recording",
        entity_origin.c.natural_key == f"public.songs:{song_id}")).scalar_one()


def person_named(conn, name: str) -> int:
    return conn.execute(select(entity_origin.c.entity_id).where(
        entity_origin.c.entity_type == "person",
        entity_origin.c.natural_key == name)).scalar_one()


def raise_(engine, curator_id, song_id, fld) -> int:
    with engine.begin() as conn:
        return queue.raise_item(conn, curator_id, rec(conn, song_id), fld)


# Passwords and login ---------------------------------------------------------------------

def test_password_hashes():
    stored = auth.hash_password("secret pass")
    assert stored.startswith("scrypt$") and "secret" not in stored
    assert auth.verify_password("secret pass", stored)
    assert not auth.verify_password("secret pasS", stored)
    assert not auth.verify_password("x", "garbage")
    assert auth.hash_password("same") != auth.hash_password("same")  # salted


def test_accounts(engine):
    with engine.begin() as conn:
        with pytest.raises(auth.AccountError, match="at least 8"):
            auth.add_curator(conn, "short", "1234")
        auth.add_curator(conn, "ravi", PASSWORD)
        with pytest.raises(auth.AccountError, match="already exists"):
            auth.add_curator(conn, "ravi", PASSWORD)
        assert auth.authenticate(conn, "ravi", PASSWORD).name == "ravi"
        assert auth.authenticate(conn, "ravi", "wrong password") is None
        assert auth.authenticate(conn, "nobody", PASSWORD) is None
        auth.set_active(conn, "ravi", False)
        assert auth.authenticate(conn, "ravi", PASSWORD) is None


def test_login_flow(seeded, curator_id):
    engine, mapping = seeded
    c = TestClient(create_app(engine, "s" * 32, mapping.columns))
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    r = c.post("/login", data={"name": "asha", "password": "nope nope"})
    assert r.status_code == 401 and "wrong" in r.text
    r = c.post("/login", data={"name": "asha", "password": PASSWORD, "next": "//evil.example"},
               follow_redirects=False)
    assert r.headers["location"] == "/"
    assert "set-cookie" in r.headers and "httponly" in r.headers["set-cookie"].lower()
    assert "samesite=lax" in r.headers["set-cookie"].lower()
    assert c.get("/").status_code == 200

    with engine.begin() as conn:  # disabling takes effect at the next request
        auth.set_active(conn, "asha", False)
    assert c.get("/", follow_redirects=False).status_code == 303

    with engine.begin() as conn:
        auth.set_active(conn, "asha", True)
    c.post("/login", data={"name": "asha", "password": PASSWORD})
    c.post("/logout")
    assert c.get("/", follow_redirects=False).status_code == 303


def test_cross_site_posts_are_refused(client):
    r = client.post("/logout", headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    r = client.post("/logout", headers={"Origin": "http://testserver"}, follow_redirects=False)
    assert r.status_code == 303


# Search and song page -------------------------------------------------------------------------

def test_search_in_either_script(client, engine):
    with engine.connect() as conn:
        s1 = rec(conn, "s1")
    for q in ("Lag Ja Gale", "लग जा गले", "lag jaa gale"):
        r = client.get("/search", params={"q": q})
        assert f'href="/songs/{s1}"' in r.text, q
    r = client.get("/search", params={"q": "Lata Mangeshker"})
    assert "/people/" in r.text and "Lata Mangeshkar" in r.text
    r = client.get("/search", params={"q": "woh kaun thi"})
    assert "/albums/" in r.text


def test_song_page_person_and_album_pages(client, engine):
    with engine.connect() as conn:
        s1, lata = rec(conn, "s1"), person_named(conn, "Lata Mangeshkar")
        album_id = current_value(conn, "recording", s1, "album").value["album_id"]
    r = client.get(f"/songs/{s1}")
    assert r.status_code == 200
    assert "लग जा गले" in r.text and f'href="/people/{lata}"' in r.text
    assert "Flag or correct" in r.text and "proposed" in r.text
    r = client.get(f"/people/{lata}")
    assert "Lag Ja Gale" in r.text and "Naina Barse" in r.text
    r = client.get(f"/albums/{album_id}")
    assert "Naina Barse" in r.text
    assert client.get("/songs/999999").status_code == 404


# Flag, decide, history -----------------------------------------------------------------------

def test_flag_and_correct_through_the_item_screen(client, engine):
    with engine.connect() as conn:
        s2 = rec(conn, "s2")
        old = current_value(conn, "recording", s2, "release_year")
    r = client.post(f"/songs/{s2}/flag", data={"field": "release_year"}, follow_redirects=False)
    item_url = r.headers["location"]
    item_id = int(re.search(r"/items/(\d+)", item_url).group(1))
    with engine.connect() as conn:
        item = queue.get_item(conn, item_id)
    assert item.kind == "curator_raised" and item.band == 1 and item.is_core

    page = client.get(item_url)
    assert page.status_code == 200 and "Woh Kaun Thi" in page.text
    timer = int(re.search(r'name="timer_id" value="(\d+)"', page.text).group(1))

    # No evidence: refused, nothing written.
    r = client.post(f"/items/{item_id}/decide", data={"action": "enter", "value": "1963",
                                                      "timer_id": timer})
    assert r.status_code == 422 and "needs evidence" in r.text

    r = client.post(f"/items/{item_id}/decide", data={
        "action": "enter", "value": "1963", "evidence_kind": "citation",
        "citation": "Censor certificate", "timer_id": timer,
        "return_to": f"/songs/{s2}"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/songs/{s2}"

    with engine.connect() as conn:
        new = current_value(conn, "recording", s2, "release_year")
        d = conn.execute(select(decision).where(decision.c.id == new.decision_id)).one()
        assert queue.get_item(conn, item_id).state == "done"
    assert new.value == 1963 and new.status == "verified" and new.supersedes_id == old.id
    assert d.citation == "Censor certificate" and d.single_reviewer
    hist = client.get(f"/songs/{s2}/history/release_year")
    assert "1963" in hist.text and "1964" in hist.text and "Censor certificate" in hist.text


def test_accept_keeps_sources_and_reject_makes_unknown(engine, curator_id):
    item = raise_(engine, curator_id, "s1", "title_roman")
    with engine.begin() as conn:
        s1 = rec(conn, "s1")
        seeded_value = current_value(conn, "recording", s1, "title_roman")
        out = decide(conn, item, curator_id, "accept", CITATION)
        accepted = current_value(conn, "recording", s1, "title_roman")
        links = conn.execute(select(func.count()).where(
            field_value_source.c.field_value_id == out.value_id)).scalar_one()
        keyed = conn.execute(select(func.count()).where(
            comparison_key.c.field_value_id == out.value_id)).scalar_one()
    assert accepted.value == seeded_value.value == "Lag Ja Gale"
    assert accepted.status == "verified" and float(accepted.confidence) == 1
    assert links == 1 and keyed == 1

    item = raise_(engine, curator_id, "s1", "lyricist")
    with engine.begin() as conn:
        decide(conn, item, curator_id, "reject", Evidence("assertion", justification="Wrong "
                                                          "person: the film credits differ"))
        rejected = current_value(conn, "recording", rec(conn, "s1"), "lyricist")
    assert rejected.status == "unknown" and rejected.value is None


def test_mark_unknown_needs_no_evidence_but_others_do(engine, curator_id):
    item = raise_(engine, curator_id, "s3", "release_year")
    with engine.begin() as conn:
        for action in ("accept", "enter", "reject"):
            with pytest.raises(DecisionError, match="needs evidence"):
                decide(conn, item, curator_id, action, Evidence("none"), 1971)
        decide(conn, item, curator_id, "unknown", Evidence("none"))
        with pytest.raises(DecisionError, match="already been decided"):
            decide(conn, item, curator_id, "unknown", Evidence("none"))
    with engine.connect() as conn:
        assert current_value(conn, "recording", rec(conn, "s3"), "release_year").status == (
            "unknown")


def test_values_are_validated(engine, curator_id):
    with engine.begin() as conn:
        item = queue.raise_item(conn, curator_id, rec(conn, "s1"), "release_year")
        with pytest.raises(DecisionError, match="release year"):
            decide(conn, item, curator_id, "enter", CITATION, 1850)
        with pytest.raises(DecisionError, match="Evidence|citation"):
            decide(conn, item, curator_id, "enter", Evidence("citation", "  "), 1964)
        item = queue.raise_item(conn, curator_id, rec(conn, "s5"), "singers")
        with pytest.raises(DecisionError, match="nothing|accept"):
            decide(conn, item, curator_id, "accept", CITATION)


def test_credits_with_new_and_existing_people(engine, curator_id):
    item = raise_(engine, curator_id, "s4", "singers")
    with engine.begin() as conn:
        rafi = person_named(conn, "Mohammed Rafi")
        out = decide(conn, item, curator_id, "enter", CITATION, Credits(
            [rafi, NewPerson("Sushma Shreshtha", "individual")], "credited"))
        singers = current_value(conn, "recording", rec(conn, "s4"), "singers")
        new_id = singers.value["persons"][1]
        new_person = conn.execute(select(person).where(person.c.id == new_id)).one()
        name = current_value(conn, "person", new_id, "name")
        kind = current_value(conn, "person", new_id, "kind")
    assert singers.value == {"persons": [rafi, new_id], "order_status": "credited"}
    assert out.created == [("person", new_id)]
    assert new_person.decision_id == out.decision_id and new_person.run_id is None
    assert name.value == "Sushma Shreshtha" and name.status == "verified"
    assert kind.value == "individual"


def test_new_album(engine, curator_id):
    item = raise_(engine, curator_id, "s6", "album")
    with engine.begin() as conn:
        with pytest.raises(DecisionError, match="Album type"):
            decide(conn, item, curator_id, "enter", CITATION, NewAlbum("Bobby", "movie"))
        out = decide(conn, item, curator_id, "enter", CITATION,
                     NewAlbum("Another Bobby", "non_film_album"))
        value = current_value(conn, "recording", rec(conn, "s6"), "album").value
    assert out.created == [("album", value["album_id"])]


def test_ambiguous_names_ask_the_curator(client, engine, curator_id):
    with engine.begin() as conn:  # a second person spelled like Lata Mangeshkar
        other = conn.execute(insert(person).values(run_id=1).returning(person.c.id)).scalar_one()
        fv = conn.execute(insert(field_value).values(
            entity_type="person", entity_id=other, field="name", value="Lata Mangeshker",
            status="proposed", method="test", method_version="1", run_id=1)
            .returning(field_value.c.id)).scalar_one()
        from verimu.catalog.normalize import comparison_key as make_key
        conn.execute(insert(comparison_key).values(field_value_id=fv, key_version="keys-1",
                                                   key=make_key("Lata Mangeshker")))
        lata = person_named(conn, "Lata Mangeshkar")
    item = raise_(engine, curator_id, "s2", "singers")
    form = {"action": "enter", "people": "Lata Mangeshkar ji\nKishore Kumar",
            "evidence_kind": "citation", "citation": "LP sleeve"}
    r = client.post(f"/items/{item}/decide", data=form)
    assert r.status_code == 422 and "choose below" in r.text
    assert 'name="choice_0"' in r.text and 'name="choice_1"' in r.text
    r = client.post(f"/items/{item}/decide", data={
        **form, "choice_0": str(lata), "choice_1": "new", "kind_1": "individual"},
        follow_redirects=False)
    assert r.status_code == 303
    with engine.connect() as conn:
        value = current_value(conn, "recording", rec(conn, "s2"), "singers").value
    assert value["persons"][0] == lata and len(value["persons"]) == 2


def test_assertion_is_pending_second_review(client, engine, curator_id):
    item = raise_(engine, curator_id, "s5", "release_year")
    with engine.begin() as conn:
        decide(conn, item, curator_id, "enter",
               Evidence("assertion", justification="I own the record"), 1973)
        rid = rec(conn, "s5")
    assert "pending second review" in client.get(f"/songs/{rid}/history/release_year").text


def test_seed_rerun_leaves_human_decisions_unchanged(seeded, curator_id):
    """AC-09 (second half) and AC-05 for M1: verified values always rest on a decision."""
    engine, mapping = seeded
    item = raise_(engine, curator_id, "s1", "title_roman")
    with engine.begin() as conn:
        out = decide(conn, item, curator_id, "enter", CITATION, "Lag Jaa Gale")
    stages.seed(engine, mapping)
    with engine.connect() as conn:
        assert current_value(conn, "recording", rec(conn, "s1"), "title_roman").id == (
            out.value_id)
        assert conn.execute(select(func.count()).where(
            field_value.c.status == "verified", field_value.c.decision_id.is_(None))
        ).scalar_one() == 0


# Queue -------------------------------------------------------------------------------------

def test_queue_order_and_filters(engine, curator_id):
    with engine.begin() as conn:
        ids = {song: rec(conn, song) for song in ("s1", "s2", "s3", "s4")}
        mk = lambda **kw: conn.execute(insert(review_item).values(  # noqa: E731
            kind="conflict", target={"entity_type": "recording", "field": "lyricist", **kw.pop(
                "t")}, **kw).returning(review_item.c.id)).scalar_one()
        other = mk(band=5, is_core=False, t={"entity_id": ids["s1"]})
        popular = mk(band=1, is_core=True, segment="popular", t={"entity_id": ids["s2"]})
        long_tail = mk(band=1, is_core=True, segment="long_tail", t={"entity_id": ids["s3"]})
        wide = mk(band=1, is_core=True, records_affected=9, segment="popular",
                  t={"entity_id": ids["s4"]})
        not_core = mk(band=1, is_core=False, t={"entity_id": ids["s1"]})
        order = [r.id for r in queue.open_items(conn)]
        assert order == [wide, long_tail, popular, not_core, other]
        assert queue.next_item(conn).id == wide
        assert queue.next_item(conn, skip=[wide]).id == long_tail
        assert [r.id for r in queue.open_items(conn, queue.Filters(band=5))] == [other]
        assert [r.id for r in queue.open_items(conn, queue.Filters(decade=1970))] == [
            wide, long_tail]
        rafi = person_named(conn, "Mohammed Rafi")
        assert [r.id for r in queue.open_items(conn, queue.Filters(person_id=rafi))] == [wide]
        assert queue.open_counts(conn) == {1: 4, 5: 1}


def test_next_item_route(client, engine, curator_id):
    first = raise_(engine, curator_id, "s1", "title_roman")
    second = raise_(engine, curator_id, "s2", "title_roman")
    r = client.get("/next", follow_redirects=False)
    assert r.headers["location"] == f"/items/{first}"
    r = client.get(f"/next?skip={first}", follow_redirects=False)
    assert r.headers["location"] == f"/items/{second}"
    r = client.get("/next?field=lyrics_roman", follow_redirects=False)
    assert "empty=1" in r.headers["location"]
    page = client.get(r.headers["location"])
    assert "The queue is empty for these filters" in page.text


def test_next_and_skip_stay_with_the_kind_being_worked_on(client, engine, curator_id):
    """Design §11.1: after a decision or a skip, Next keeps to the kind of item the curator
    was working on, within their other filters, even when they came in by band."""
    # An older band-5 item of another kind comes first in band order.
    raise_(engine, curator_id, "s1", "categories")
    first, second = view_check_item(engine, "s2", 1200), view_check_item(engine, "s3", 900)

    page = client.get(f"/items/{first}?band=5")
    assert "Upload checks</b>: 2 left" in page.text
    query = re.search(r'name="query" value="([^"]*)"', page.text).group(1)
    assert query == "band=5&amp;kind=view_check"
    assert f"/next?skip={first}&amp;band=5&amp;kind=view_check" in page.text

    r = client.post(f"/items/{first}/decide", data={
        "action": "accept", "evidence_kind": "citation", "citation": "YouTube search",
        "query": "band=5&kind=view_check"}, follow_redirects=False)
    assert r.headers["location"] == "/next?band=5&kind=view_check"
    r = client.get(r.headers["location"], follow_redirects=False)
    assert r.headers["location"] == f"/items/{second}?band=5&kind=view_check"

    r = client.get(f"/next?skip={second}&kind=view_check", follow_redirects=False)
    assert r.headers["location"] == f"/items/{second}?kind=view_check"  # only one left

    r = client.post(f"/items/{second}/decide", data={
        "action": "unknown", "query": "kind=view_check"}, follow_redirects=False)
    r = client.get(r.headers["location"], follow_redirects=False)
    assert "empty=1" in r.headers["location"]
    home = client.get(r.headers["location"])
    assert "No more upload checks." in home.text


def test_home_lists_kinds_with_start_buttons(client, engine, curator_id):
    raise_(engine, curator_id, "s1", "release_year")
    view_check_item(engine, "s2", 1200)
    home = client.get("/").text
    assert "Flagged by curators" in home and "Upload checks" in home
    assert 'href="/next?kind=view_check">Start</a>' in home
    with engine.connect() as conn:
        assert queue.open_kind_counts(conn) == [("curator_raised", 1, 1), ("view_check", 5, 1)]


# Time logging -------------------------------------------------------------------------------

def test_time_logging_caps_idle_gaps(engine, curator_id):
    item = raise_(engine, curator_id, "s1", "release_year")
    with engine.begin() as conn:
        timer = timelog.open_timer(conn, item, curator_id)
        start = conn.execute(select(review_timer.c.last_beat_at).where(
            review_timer.c.id == timer)).scalar_one()
        assert timelog.beat(conn, timer, curator_id, start + timedelta(seconds=60)) == (60, False)
        assert timelog.beat(conn, timer, curator_id, start + timedelta(seconds=600)) == (
            600, False)
        # Twenty idle minutes are left out, and the decision will be marked capped.
        assert timelog.beat(conn, timer, curator_id, start + timedelta(seconds=1800)) == (
            600, True)
        assert timelog.beat(conn, timer, 999, start) is None  # someone else's timer
        conn.execute(update(review_timer).where(review_timer.c.id == timer).values(
            last_beat_at=func.now() - timedelta(seconds=30)))
        out = decide(conn, item, curator_id, "unknown", Evidence("none"), timer_id=timer)
        d = conn.execute(select(decision).where(decision.c.id == out.decision_id)).one()
        assert 625 <= d.seconds_spent <= 640 and d.seconds_capped
        hours, budget = timelog.week_hours(conn, curator_id)
        total = conn.execute(select(func.sum(decision.c.seconds_spent)).where(
            decision.c.curator_id == curator_id)).scalar_one()
    assert hours == pytest.approx(total / 3600) and budget == 4  # AC-12


def test_heartbeat_route(client, engine, curator_id):
    item = raise_(engine, curator_id, "s1", "release_year")
    page = client.get(f"/items/{item}")
    timer = re.search(r'name="timer_id" value="(\d+)"', page.text).group(1)
    r = client.post(f"/timers/{timer}/beat")
    assert r.json()["ok"] is True
    assert client.post("/timers/999999/beat").status_code == 404


# Command line -------------------------------------------------------------------------------

def test_curator_commands(engine, monkeypatch):
    monkeypatch.setenv("VERIMU_CATALOG_DB_URL", engine.url.render_as_string(hide_password=False))
    get_settings.cache_clear()
    runner = CliRunner()
    try:
        r = runner.invoke(cli_app, ["catalog", "curator", "add", "meera"],
                          input=f"{PASSWORD}\n{PASSWORD}\n")
        assert r.exit_code == 0 and "created" in r.output, r.output
        assert PASSWORD not in r.output
        r = runner.invoke(cli_app, ["catalog", "curator", "disable", "meera"])
        assert r.exit_code == 0
        r = runner.invoke(cli_app, ["catalog", "curator", "list"])
        assert "meera" in r.output and "disabled" in r.output
        r = runner.invoke(cli_app, ["catalog", "curator", "password", "nobody"],
                          input=f"{PASSWORD}\n{PASSWORD}\n")
        assert r.exit_code == 1 and "No curator" in r.output
    finally:
        get_settings.cache_clear()
    with engine.connect() as conn:
        assert conn.execute(text("SELECT password_hash FROM curator WHERE name = 'meera'")
                            ).scalar_one().startswith("scrypt$")


def test_credit_names_split_at_commas():
    from verimu.catalog.review.app import split_people

    assert split_people("Sunidhi Chauhan, K. S. Chithra, and S. P. Balasubrahmanyam") == [
        "Sunidhi Chauhan", "K. S. Chithra", "S. P. Balasubrahmanyam"]
    assert split_people("Lata Mangeshkar\n  Mohammed  Rafi \n\n") == [
        "Lata Mangeshkar", "Mohammed Rafi"]
    assert split_people("Simon & Diamond\nThree Brothers And A Violin") == [
        "Simon & Diamond", "Three Brothers And A Violin"]


def test_close_names_are_offered(engine):
    from verimu.catalog.review.view import name_candidates

    with engine.connect() as conn:
        lata = person_named(conn, "Lata Mangeshkar")
        rd = person_named(conn, "R. D. Burman")
        assert name_candidates(conn, "person", "Mangeshkar Lata")[0].entity_id == lata
        assert name_candidates(conn, "person", "Lata Mangeshker")[0].entity_id == lata
        assert name_candidates(conn, "person", "R.D. Burmann")[0].entity_id == rd
        assert name_candidates(conn, "person", "Kishore Kumar") == []


def test_three_singers_on_one_line(client, engine, curator_id):
    item = raise_(engine, curator_id, "s4", "singers")
    form = {"action": "enter", "evidence_kind": "citation", "citation": "Film credits",
            "people": "Mohammed Rafi, Sushma Shrestha, and Lata Mangeshkar"}
    r = client.post(f"/items/{item}/decide", data=form, follow_redirects=False)
    assert r.status_code == 303, r.text
    with engine.connect() as conn:
        value = current_value(conn, "recording", rec(conn, "s4"), "singers").value
        assert value["persons"] == [person_named(conn, "Mohammed Rafi"),
                                    person_named(conn, "Sushma Shrestha"),
                                    person_named(conn, "Lata Mangeshkar")]


def test_mark_unknown_through_the_form_needs_no_citation(client, engine, curator_id):
    """The form preselects Citation; an empty citation must not block mark unknown."""
    item = raise_(engine, curator_id, "s1", "categories")
    r = client.post(f"/items/{item}/decide", data={"action": "unknown",
                                                   "evidence_kind": "citation", "citation": ""},
                    follow_redirects=False)
    assert r.status_code == 303, r.text
    with engine.connect() as conn:
        value = current_value(conn, "recording", rec(conn, "s1"), "categories")
        d = conn.execute(select(decision).where(decision.c.id == value.decision_id)).one()
    assert value.status == "unknown" and d.evidence_kind == "none"
    r = client.post(f"/items/{raise_(engine, curator_id, 's2', 'categories')}/decide",
                    data={"action": "reject", "evidence_kind": "citation", "citation": ""})
    assert r.status_code == 422 and "citation needs" in r.text


def view_check_item(engine, song_id: str, views: int, decade: str = "1960s") -> int:
    from verimu.catalog.model.tables import review_item

    with engine.begin() as conn:
        uploads = [{"video": "AAAAAAAAAA1", "views": views, "channel": "fan",
                    "title": "Lag Ja Gale - Woh Kaun Thi",
                    "how": "found by search: names the film or album"}]
        return conn.execute(insert(review_item).values(
            kind="view_check", band=5, is_core=False, created_by_curator=None,
            created_by_run=conn.execute(text("SELECT max(id) FROM pipeline_run")).scalar_one(),
            target={"entity_type": "recording", "entity_id": rec(conn, song_id),
                    "check": "views", "decade": decade,
                    "automated": {"views": views, "uploads": uploads}},
        ).returning(review_item.c.id)).scalar_one()


def test_upload_count_checks(client, engine):
    from verimu.catalog.model.tables import view_check
    from verimu.catalog.review import viewcheck

    assert viewcheck.parse_views("2.5M") == 2_500_000
    assert viewcheck.parse_views("25 lakh") == 2_500_000
    assert viewcheck.parse_views("1,234,567") == 1_234_567

    a = view_check_item(engine, "s1", 3_694)
    page = client.get(f"/items/{a}")
    assert page.status_code == 200 and "3,694" in page.text and "Search" in page.text
    # The search link sits in the header, above the counted uploads and the instructions,
    # so the curator need not scroll to it (curator feedback, 2026-12-24).
    html = page.text
    assert html.count("youtube.com/results?search_query=") == 1
    assert html.index('id="youtube-search"') < html.index("The pipeline counted") \
        < html.index("What to do.")
    assert "Upload count" in client.get("/?kind=view_check").text

    bad = client.post(f"/items/{a}/decide", data={"action": "enter", "views": "4.5M",
                                                  "evidence_kind": "citation",
                                                  "citation": "YouTube search"})
    assert bad.status_code == 422 and "links" in bad.text
    ok = client.post(f"/items/{a}/decide", follow_redirects=False, data={
        "action": "enter", "views": "4.5M", "evidence_kind": "citation",
        "citation": "YouTube search",
        "uploads": "https://www.youtube.com/watch?v=abc\nhttps://youtu.be/def"})
    assert ok.status_code == 303, ok.text

    b = view_check_item(engine, "s2", 2_000_000, "1950s")
    assert client.post(f"/items/{b}/decide", follow_redirects=False, data={
        "action": "accept", "evidence_kind": "citation",
        "citation": "YouTube search"}).status_code == 303
    c = view_check_item(engine, "s3", 10)
    assert client.post(f"/items/{c}/decide", follow_redirects=False, data={
        "action": "unknown", "evidence_kind": "citation", "citation": ""}).status_code == 303

    with engine.connect() as conn:
        rows = {r.review_item_id: r for r in conn.execute(select(view_check))}
        m = viewcheck.metrics(conn)
    assert rows[a].verdict == "corrected" and rows[a].curator_views == 4_500_000
    assert rows[a].automated_views == 3_694 and len(rows[a].curator_uploads) == 2
    assert rows[b].verdict == "confirmed" and rows[c].verdict == "unknown"
    # a: pipeline says not popular, curator says popular; b: both popular
    assert (m.checked, m.confirmed, m.corrected, m.unknown, m.agree_popular) == (3, 1, 1, 1, 1)
    assert m.agreement == 0.5 and round(m.median_ratio) == round(4_500_000 / 3_694)
    assert m.by_decade["1960s"] == {"checked": 2, "agree": 0, "judged": 1}
    home = client.get("/").text
    assert "Upload-count checks" in home and "50 %" in home
