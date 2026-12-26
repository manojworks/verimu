"""The baseline queue order (design §11.1; product owner, 2026-12-26): popular and
long-tail stay balanced, and each segment comes in a fixed random order from the sample's
seed, not in recording-id order."""

import hashlib

from sqlalchemy import select, update

from verimu.catalog.model.tables import baseline_sample, review_item
from verimu.catalog.review import queue

from .test_baseline_screen import drawn  # noqa: F401
from .test_focus import segmented  # noqa: F401
from .test_lists import catalog  # noqa: F401

BASELINE = queue.Filters(kind="baseline")


def items(engine) -> list:
    with engine.connect() as conn:
        return conn.execute(select(review_item).where(review_item.c.kind == "baseline")
                            .order_by(review_item.c.id)).all()


def done(engine, item_ids) -> None:
    with engine.begin() as conn:
        conn.execute(update(review_item).where(review_item.c.id.in_(list(item_ids)))
                     .values(state="done"))


def picks(engine, n: int, f: queue.Filters = BASELINE) -> list:
    out = []
    for _ in range(n):
        with engine.connect() as conn:
            item = queue.next_item(conn, f)
        if item is None:
            break
        out.append(item)
        done(engine, [item.id])
    return out


def test_segments_alternate_starting_with_popular(drawn):  # noqa: F811
    got = [i.segment for i in picks(drawn, 6)]
    assert got == ["popular", "long_tail"] * 3


def test_an_uneven_start_is_caught_up(drawn):  # noqa: F811
    long_tail = [i.id for i in items(drawn) if i.segment == "long_tail"]
    done(drawn, long_tail[:3])
    got = [i.segment for i in picks(drawn, 5)]
    assert got == ["popular"] * 3 + ["popular", "long_tail"]


def test_each_segment_comes_in_the_seeded_order(drawn):  # noqa: F811
    with drawn.connect() as conn:
        seed = conn.execute(select(baseline_sample.c.seed)).scalar_one()
    popular = [i for i in items(drawn) if i.segment == "popular"]
    expected = sorted(popular, key=lambda i: hashlib.md5(
        f"{seed}:{i.target['entity_id']}".encode()).hexdigest())
    got = [i.id for i in picks(drawn, 2 * len(popular)) if i.segment == "popular"]
    assert got == [i.id for i in expected]
    assert got != sorted(got)  # not recording-id order


def test_filters_and_skip_still_apply(drawn):  # noqa: F811
    first = items(drawn)[0]
    decade = int(first.target["decade"][:4])
    with drawn.connect() as conn:
        item = queue.next_item(conn, queue.Filters(kind="baseline", decade=decade))
        assert item.target["decade"] == first.target["decade"]
        top = queue.next_item(conn, BASELINE)
        assert queue.next_item(conn, BASELINE, [top.id]).id != top.id
