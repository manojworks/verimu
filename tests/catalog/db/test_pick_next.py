"""Pick next against a real PostgreSQL (design §11.1; parameter P-14; product owner,
2027-01-02): baseline records and person checks in parallel, the lane with less curator
time this week first, a tie to the baseline."""

import re

from sqlalchemy import func, text, update

from verimu.catalog import stages
from verimu.catalog.model.tables import review_item, review_timer
from verimu.catalog.review import queue

from .test_baseline_screen import all_fields, client, drawn  # noqa: F401
from .test_focus import segmented  # noqa: F401
from .test_lists import catalog  # noqa: F401
from .test_person_check import EVIDENCE


def lanes(engine) -> None:
    stages.grade(engine)
    stages.people_queue(engine)


def pick(client, **params) -> tuple[int, str, str]:  # noqa: F811
    """Follow Pick next: (item id, its kind, the item page)."""
    q = "&".join(f"{k}={v}" for k, v in {"mix": "pick", **params}.items())
    r = client.get(f"/next?{q}", follow_redirects=False)
    assert r.status_code == 303
    loc = r.headers["location"]
    assert "mix=pick" in loc
    item_id = int(re.search(r"/items/(\d+)", loc).group(1))
    page = client.get(loc).text
    kind = re.search(r'Pick next: <b>([a-z ]+)</b>', page).group(1)
    return item_id, kind, page


def decide_after(client, engine, item_id: int, page: str, seconds: int,  # noqa: F811
                 form: dict[str, str]) -> str:
    """Decide the item as if the curator spent `seconds` on it; the redirect location."""
    with engine.begin() as conn:
        conn.execute(update(review_timer).where(review_timer.c.review_item_id == item_id)
                     .values(last_beat_at=func.now() - text(f"interval '{seconds} seconds'")))
    timer = re.search(r'name="timer_id" value="(\d+)"', page).group(1)
    r = client.post(f"/items/{item_id}/decide",
                    data={**form, "timer_id": timer, "query": "mix=pick"},
                    follow_redirects=False)
    assert r.status_code == 303, r.text
    return r.headers["location"]


BASELINE = all_fields("unknown")
PERSON = {"choice": "accept", "person_kind": "individual", **EVIDENCE}


def test_filters_keep_pick_next_through_the_stream():
    f = queue.Filters.from_query({"mix": "pick"})
    assert f.picking and f.as_query() == {"mix": "pick"}
    assert f.in_stream("baseline") == f              # Next and Skip stay in Pick next
    assert not queue.Filters.from_query({"mix": "other"}).picking
    assert not queue.Filters.from_query({"mix": "pick", "kind": "baseline"}).picking


def test_pick_next_gives_each_lane_half_the_curator_time(client, drawn):  # noqa: F811
    """With no time this week the baseline goes first; then always the lane behind on
    time, so both lanes go on in parallel (P-14)."""
    lanes(drawn)
    home = client.get("/").text
    assert 'id="pick-next"' in home and "Next comes a baseline record" in home

    item_id, kind, page = pick(client)
    assert kind == "baseline record" and 'id="pick-line"' in page
    assert decide_after(client, drawn, item_id, page, 120, BASELINE) == "/next?mix=pick"

    item_id, kind, page = pick(client)                 # baseline 120 s, people 0 s
    assert kind == "person check"
    decide_after(client, drawn, item_id, page, 60, PERSON)
    item_id, kind, page = pick(client)                 # people 60 s: still behind
    assert kind == "person check"
    decide_after(client, drawn, item_id, page, 90, PERSON)
    item_id, kind, _ = pick(client)                    # people 150 s: baseline again
    assert kind == "baseline record"
    with drawn.connect() as conn:
        spent = queue.lane_seconds(conn)
    assert (spent["baseline"], spent["person_check"]) == (120, 150)
    home = client.get("/").text
    assert "Curator time" in home and "<b>0.0 h</b>" in home     # 120 s and 150 s


def test_skip_stays_in_the_lane_behind(client, drawn):  # noqa: F811
    lanes(drawn)
    first, kind, _ = pick(client)
    second, kind2, _ = pick(client, skip=first)
    assert kind == kind2 == "baseline record" and second != first


def test_when_one_lane_is_empty_pick_next_serves_the_other(client, drawn):  # noqa: F811
    lanes(drawn)
    with drawn.begin() as conn:
        conn.execute(update(review_item).where(review_item.c.kind == "baseline")
                     .values(state="done"))
    home = client.get("/").text
    assert "Baseline records: none open, so" in home and "person checks only" in home
    assert pick(client)[1] == "person check"

    with drawn.begin() as conn:
        conn.execute(update(review_item).where(review_item.c.kind == "person_check")
                     .values(state="superseded"))
    assert 'id="pick-next"' not in client.get("/").text
    r = client.get("/next?mix=pick", follow_redirects=False)
    assert r.headers["location"] == "/?mix=pick&empty=1"
    assert 'id="pick-empty"' in client.get(r.headers["location"]).text
