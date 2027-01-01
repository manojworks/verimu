"""Song review against a real PostgreSQL (design §11.1, §11.2, §13; spec FR-41, FR-43,
FR-50; slice 10b; product owner, 2026-12-23, 2026-12-30 and 2027-01-01)."""

import re

from sqlalchemy import func, select, text, update

from verimu.catalog import stages
from verimu.catalog.grade import stage as grade_stage
from verimu.catalog.model.tables import (
    decision,
    field_value,
    field_value_source,
    grade,
    pipeline_run,
    review_item,
    review_timer,
)
from verimu.catalog.review import queue, songs, view
from verimu.catalog.review.decisions import decide

from .test_baseline_screen import client, drawn, first_item  # noqa: F401
from .test_focus import segmented  # noqa: F401
from .test_lists import catalog  # noqa: F401
from .test_person_check import CITE, count, curator_id, song_grade
from .test_publish import VOCAB, review, rid_of

EVIDENCE = {"evidence_kind": "citation", "citation": "Film credits on YouTube"}


def items(engine, state: str = "open") -> dict[int, object]:
    """Recording id -> its song review in this state."""
    with engine.connect() as conn:
        rows = conn.execute(select(review_item).where(review_item.c.kind == songs.KIND,
                                                      review_item.c.state == state)).all()
    return {int(r.target["entity_id"]): r for r in rows}


def screen(engine, rid: int) -> songs.Screen:
    with engine.connect() as conn:
        return songs.screen(conn, rid)


def queued(engine) -> None:
    stages.grade(engine)
    stages.people_queue(engine)
    stages.songs_queue(engine)


def confirm_all(engine, rid: int, **extra) -> dict[str, str]:
    """Confirm every asked row that has a value, mark the rest absent."""
    form = {f"action_{r.key}": "confirm" if r.can_confirm else "absent"
            for r in screen(engine, rid).asked}
    return {**form, **EVIDENCE, **extra}


def post(client, item_id: int, form: dict[str, str]):  # noqa: F811
    return client.post(f"/items/{item_id}/decide", data=form, follow_redirects=False)


def mark_unknown(engine, rid: int, fields: tuple[str, ...]) -> None:
    cur_id = curator_id(engine)
    with engine.begin() as conn:
        for fld in fields:
            decide(conn, queue.raise_item(conn, cur_id, rid, fld, ""), cur_id, "unknown",
                   CITE)


def test_asked_attributes_leave_out_what_a_curator_decided():
    """Decision of 2026-12-30: an attribute a curator decided is not asked again. Title and
    lyrics: asked while a form has a value nobody decided, or while no form is decided."""
    F = songs.Form
    unsettled = {"title", "lyrics", "album", "release_year"}
    forms = {"title_roman": F(False, True), "title_devanagari": F(True, False),
             "lyrics_roman": F(False, True), "album": F(True, False),
             "release_year": F(False, True)}
    assert songs.asks_of(unsettled, forms) == ["title", "album"]
    assert songs.asks_of({"lyrics"}, {}) == ["lyrics"]  # nothing at all: asked
    assert songs.asks_of({"album"}, {"album": F(False, True)}) == []  # marked unknown


def test_the_queue_reviews_each_focus_song_with_something_to_ask_once(drawn):  # noqa: F811
    """FR-41, FR-06: one band-1 item per focus song that is not golden and has an attribute
    to ask, not for songs whose baseline record is still open; rule 10: a rerun creates
    nothing and records no run."""
    stages.grade(drawn)
    with drawn.connect() as conn:
        found = songs.find(conn)
        focus = grade_stage.focus_ids(conn)
        open_baseline = songs.in_baseline(conn)
    r = stages.songs_queue(drawn)
    made = items(drawn)
    assert r["created"] == len(found.needs) == len(made) > 0
    assert set(made) <= focus and not set(made) & open_baseline
    assert r["in_baseline"] == len(open_baseline & focus) > 0
    assert r["popular"] + r["long_tail"] == r["songs"]  # rule 9
    assert all(it.band == 1 and it.segment in ("popular", "long_tail")
               and len(it.target["asks"]) == 9 for it in made.values())

    again = stages.songs_queue(drawn)
    assert (again["created"], again["refreshed"], again["superseded"]) == (0, 0, 0)
    with drawn.connect() as conn:
        assert conn.execute(select(func.count()).select_from(pipeline_run).where(
            pipeline_run.c.stage == "songs_queue")).scalar_one() == 1


def test_curator_unknowns_are_not_asked_and_a_song_with_only_those_gets_no_item(
        client, drawn):  # noqa: F811
    """Product owner, 2027-01-01, question 1: a song whose only open attributes the curator
    marked unknown is left out, and the home page counts it."""
    queued(drawn)
    rid, it = min(items(drawn).items())
    mark_unknown(drawn, rid, ("title_roman", "title_devanagari"))
    r = stages.songs_queue(drawn)
    assert r["refreshed"] == 1 and "title" not in items(drawn)[rid].target["asks"]

    mark_unknown(drawn, rid, ("release_year", "album", "singers", "music_director", "lyricist",
                              "on_screen_performers", "categories", "lyrics_roman",
                              "lyrics_devanagari"))
    r = stages.songs_queue(drawn)
    assert r["superseded"] == 1 and r["left_out"] == 1 and rid not in items(drawn)
    assert it.id in {x.id for x in items(drawn, "superseded").values()}
    home = client.get("/").text
    assert re.search(r"1 focus\s+song not in song review", home)


def test_band_1_goes_by_score_with_every_fifth_song_from_the_long_tail(drawn):  # noqa: F811
    """Design §11.1, FR-41, P-13 = 20 %: after every four popular songs done, the
    highest-scoring long-tail song. Within a segment, highest score first, then the lower
    recording id."""
    queued(drawn)
    with drawn.connect() as conn:
        score = dict(conn.execute(text(
            "SELECT recording_id, score FROM song_priority")).all())
    picked = []
    for _ in range(10):
        with drawn.begin() as conn:
            it = queue.next_item(conn, queue.Filters(kind=songs.KIND))
            conn.execute(update(review_item).where(review_item.c.id == it.id)
                         .values(state="done", closed_at=func.now()))
        picked.append((it.segment, score[int(it.target["entity_id"])],
                       int(it.target["entity_id"])))
    assert [s for s, _, _ in picked] == ["popular"] * 4 + ["long_tail"] + ["popular"] * 4 \
        + ["long_tail"]
    popular = [(-sc, rid) for s, sc, rid in picked if s == "popular"]
    assert popular == sorted(popular)
    with drawn.connect() as conn:  # the general Next keeps band order: songs come first
        assert queue.next_item(conn).kind == songs.KIND


def test_one_decision_per_attribute_with_the_time_split_and_one_regrade(client, drawn):  # noqa: F811
    """Design §11.2, AC-12: one decision per answered row, the logged time split evenly, the
    song regraded once; confirmed values keep their sources (AC-06). The song then waits only
    for its people."""
    queued(drawn)
    home = client.get("/").text
    assert "Band 1: Songs" in home and "/next?kind=song_review" in home
    loc = client.get("/next?kind=song_review", follow_redirects=False).headers["location"]
    item_id = int(re.search(r"/items/(\d+)", loc).group(1))
    page = client.get(loc).text
    rid = next(r for r, it in items(drawn).items() if it.id == item_id)
    s = screen(drawn, rid)
    assert "Not golden because:" in page and "priority score" in page
    assert page.count('class="label-row"') == len(s.asked) >= 9
    assert "to check →" in page and f"return_to=/items/{item_id}" in page
    with drawn.begin() as conn:
        conn.execute(update(review_timer).where(review_timer.c.review_item_id == item_id)
                     .values(last_beat_at=func.now() - text("interval '95 seconds'")))

    timer = re.search(r'name="timer_id" value="(\d+)"', page).group(1)
    r = post(client, item_id, confirm_all(drawn, rid, timer_id=timer))
    assert r.status_code == 303, r.text
    with drawn.connect() as conn:
        ds = conn.execute(select(decision).where(decision.c.review_item_id == item_id)
                          .order_by(decision.c.id)).all()
        regrades = conn.execute(select(grade).where(grade.c.recording_id == rid,
                                                    grade.c.decision_id.in_([d.id for d in ds]))
                                ).all()
        title = view.current_value(conn, "recording", rid, "title_roman")
        kept = conn.execute(select(func.count()).select_from(field_value_source).where(
            field_value_source.c.field_value_id == title.id)).scalar_one()
    assert len(ds) == len(s.asked)
    assert sum(d.seconds_spent for d in ds) in (95, 96)  # split evenly (AC-12)
    assert max(d.seconds_spent for d in ds) - min(d.seconds_spent for d in ds) <= 1
    assert all(d.citation == "Film credits on YouTube" for d in ds)
    assert len(regrades) == 1 and regrades[0].decision_id == ds[-1].id
    assert title.status == "verified" and title.decision_id in {d.id for d in ds} and kept
    g = song_grade(drawn, rid)
    assert not g.reasons["attributes"] and g.reasons["people"]  # waits only for people
    assert items(drawn, "done")[rid].id == item_id
    assert stages.songs_queue(drawn)["created"] == 0  # nothing left to ask
    assert stages.people_queue(drawn)["refreshed"] >= 1  # its people now wait first


def test_every_open_attribute_needs_an_answer_and_the_title_is_never_absent(
        client, drawn):  # noqa: F811
    """FR-15, FR-43: nothing is written until every row has an answer; the title cannot be
    absent; Confirm and Correct need evidence, Unknown none."""
    queued(drawn)
    rid, it = min(items(drawn).items())
    values = count(drawn, field_value)
    form = confirm_all(drawn, rid)
    del form["action_singers"]
    r = post(client, it.id, form)
    assert r.status_code == 422 and "Singers: choose an answer" in r.text
    r = post(client, it.id, confirm_all(drawn, rid, action_title="absent"))
    assert r.status_code == 422 and "cannot be absent" in r.text
    no_evidence = {k: v for k, v in confirm_all(drawn, rid).items() if k.startswith("action_")}
    r = post(client, it.id, no_evidence)
    assert r.status_code == 422 and "need evidence" in r.text
    assert count(drawn, field_value) == values
    assert count(drawn, decision, decision.c.review_item_id == it.id) == 0

    all_unknown = {f"action_{row.key}": "unknown" for row in screen(drawn, rid).asked}
    assert post(client, it.id, all_unknown).status_code == 303
    with drawn.connect() as conn:
        ds = conn.execute(select(decision).where(decision.c.review_item_id == it.id)).all()
    assert {(d.action, d.evidence_kind) for d in ds} == {("unknown", "none")}
    assert stages.songs_queue(drawn)["left_out"] == 1


def test_credits_and_the_film_resolve_to_catalog_entries_or_are_created(client, drawn):  # noqa: F811
    """Design §11.2: a corrected credit is a catalog person, matched by name or created with
    the decision; the film likewise. No typed names are left to link later."""
    queued(drawn)
    rid, it = min(items(drawn).items())
    s = screen(drawn, rid)
    singers = next(r for r in s.asked if r.key == "singers")
    kept = singers.people[0]
    form = confirm_all(drawn, rid, action_singers="correct",
                       value_singers=f"{kept.name}\nBrand New Singer Test",
                       action_album="correct", value_album="A New Film Test")
    r = post(client, it.id, form)
    assert r.status_code == 422
    assert "Who is “Brand New Singer Test”" in r.text
    assert "Which film or album is “A New Film Test”" in r.text
    assert count(drawn, decision, decision.c.review_item_id == it.id) == 0

    form |= {"choice_singers_1": "new", "kind_singers_1": "individual",
             "choice_album": "new", "album_type_album": "film_soundtrack"}
    assert post(client, it.id, form).status_code == 303
    with drawn.connect() as conn:
        credit = view.current_value(conn, "recording", rid, "singers")
        film = view.current_value(conn, "recording", rid, "album")
        pids = view.person_ids(credit.value)
        names = view.names(conn, "person", pids)
        film_name = view.names(conn, "album", [film.value["album_id"]])
        d = conn.execute(select(decision).where(decision.c.id == credit.decision_id)).one()
        new_person = conn.execute(text("SELECT decision_id FROM person WHERE id = :p"),
                                  {"p": pids[1]}).scalar_one()
    assert pids[0] == kept.person_id and names[pids[1]] == "Brand New Singer Test"
    assert (credit.status, d.action, new_person) == ("verified", "enter", d.id)
    assert film_name == {film.value["album_id"]: "A New Film Test"}


def test_lyrics_marked_wrong_are_not_settled(client, drawn):  # noqa: F811
    """A wrong text is never settled: with no right text it becomes unknown, as a reject
    does, and the problem is kept with the decision."""
    queued(drawn)
    rid, it = min(items(drawn).items())
    row = next(r for r in screen(drawn, rid).asked if r.attribute == "lyrics")
    form = confirm_all(drawn, rid, **{f"action_{row.key}": "correct"})
    r = post(client, it.id, form)
    assert r.status_code == 422 and "choose what is wrong" in r.text
    form[f"problem_{row.key}"] = "wrong_song"
    assert post(client, it.id, form).status_code == 303
    with drawn.connect() as conn:
        v = view.current_value(conn, "recording", rid, row.present_fields[0])
        d = conn.execute(select(decision).where(decision.c.id == v.decision_id)).one()
    assert (v.status, v.value, d.action) == ("unknown", None, "reject")
    assert "wrong song" in d.justification


def test_a_baseline_song_is_reviewed_only_for_what_its_answers_left_open(client, drawn):  # noqa: F811
    """Decision of 2026-12-30: once the baseline answers are applied, a song is never asked
    again what the curator already answered."""
    item = first_item(drawn)
    review(client, item)
    rid = rid_of(drawn, item)
    stages.baseline_apply(drawn, VOCAB)
    queued(drawn)
    with drawn.connect() as conn:
        asks = songs.asks_of(
            {a["attribute"] for a in grade_stage.song_grade(conn, rid).reasons["attributes"]},
            songs.load_forms(conn, [rid]).get(rid, {}))
    made = items(drawn)
    # Singers wait for a name link ("Nobody New"), so only they are asked; the lyricist and
    # lyrics the curator marked unknown are not.
    assert asks == ["singers"] and made[rid].target["asks"] == ["singers"]
    s = screen(drawn, rid)
    assert [r.key for r in s.asked] == ["singers"]
    assert {r.attribute: r.state for r in s.rows}["lyricist"] == "decided"
    page = client.get(f"/items/{made[rid].id}").text
    assert page.count('class="label-row"') == 1 and "Marked unknown by a curator" in page
    assert "Review this song" in client.get(f"/songs/{rid}").text
