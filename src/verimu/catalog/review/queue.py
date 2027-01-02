"""The review queue (design §11.1; spec FR-40, FR-41, FR-48)."""

from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy import Connection, Integer, and_, case, func, insert, or_, select, text

from verimu.catalog.model.tables import baseline_sample, decision, review_item, song_priority
from verimu.catalog.registry.parameters import current_parameter_set
from verimu.catalog.review import songs
from verimu.catalog.review.fields import RECORDING_FIELDS

KIND_LABELS = {
    "conflict": "Conflicts",
    "cohort_recheck": "Cohort rechecks",
    "person_merge": "Person merges",
    "baseline": "Baseline records",
    "audit": "Audit samples",
    "single_source": "Single-source values",
    "record_merge": "Record merges",
    "link_external": "External links",
    "audio_link": "Audio links",
    "lyrics_check": "Lyrics checks",
    "curator_raised": "Flagged by curators",
    "view_check": "Upload checks",
    "name_link": "Name links",
    "person_check": "Person checks",
    "song_review": "Song review",
}
"""How each kind of review item is named to curators."""

SEGMENT_ORDER = case((review_item.c.segment == "long_tail", 0),
                     (review_item.c.segment.is_(None), 1), else_=2)
WAITING = func.coalesce(review_item.c.target["waiting"].astext.cast(Integer), 0) > 0
"""A person check for someone credited on songs that wait only for people (product owner,
2027-01-01): those come first in band 2, so the first songs become text golden soonest."""
SONG = review_item.c.kind == songs.KIND


def _target_recording():
    return func.cast(review_item.c.target["entity_id"].astext, review_item.c.id.type)


SCORE = (select(song_priority.c.score)
         .where(song_priority.c.recording_id == _target_recording()).scalar_subquery())
"""A song review's current priority score (design §13)."""
ORDER = (review_item.c.band, SONG, review_item.c.is_core.desc(), WAITING.desc(),
         review_item.c.records_affected.desc(), case((SONG, SCORE)).desc().nulls_last(),
         SEGMENT_ORDER, review_item.c.created_at, review_item.c.id)
"""Band by band. In band 1, curator-raised items come before song reviews, and song reviews
go by score; `next_item` adds the long-tail share (P-13)."""


PICK = "pick"
"""The Pick next stream (product owner, 2027-01-02): baseline records and person checks in
parallel, each given half the curator time (P-14)."""
PICK_LANES = ("baseline", "person_check")
"""Its lanes, in the order that breaks a tie."""
LANE_NOUNS = {"baseline": "baseline record", "person_check": "person check"}


@dataclass(frozen=True)
class Filters:
    band: int | None = None
    kind: str | None = None
    field: str | None = None
    decade: int | None = None
    person_id: int | None = None
    album_id: int | None = None
    mix: str | None = None
    """PICK for the Pick next stream; a kind filter overrides it."""

    @classmethod
    def from_query(cls, q: dict[str, str]) -> "Filters":
        def num(name: str) -> int | None:
            value = (q.get(name) or "").strip()
            return int(value) if value.isdigit() else None
        return cls(band=num("band"), kind=q.get("kind") or None, field=q.get("field") or None,
                   decade=num("decade"), person_id=num("person"), album_id=num("album"),
                   mix=PICK if q.get("mix") == PICK else None)

    @property
    def picking(self) -> bool:
        return self.mix == PICK and not self.kind

    def in_stream(self, kind: str) -> "Filters":
        """These filters, kept to one kind of item: the curator's chosen kind, or else the
        kind of the item they are working on, so Next and Skip stay with that kind. Pick
        next stays Pick next."""
        return self if self.kind or self.picking else replace(self, kind=kind)

    def as_query(self) -> dict[str, Any]:
        return {k: v for k, v in (("band", self.band), ("kind", self.kind),
                                  ("field", self.field), ("decade", self.decade),
                                  ("person", self.person_id), ("album", self.album_id),
                                  ("mix", self.mix))
                if v is not None}


def _where(f: Filters, state: str = "open") -> list[Any]:
    conds: list[Any] = [review_item.c.state == state]
    if f.band is not None:
        conds.append(review_item.c.band == f.band)
    if f.kind:
        conds.append(review_item.c.kind == f.kind)
    elif f.picking:
        conds.append(review_item.c.kind.in_(PICK_LANES))
    if f.field:
        conds.append(review_item.c.target["field"].astext == f.field)
    rec = _target_recording()
    if f.decade is not None:
        conds.append(rec.in_(text(
            "SELECT entity_id FROM field_value_current WHERE entity_type = 'recording' "
            "AND field = 'release_year' AND (value #>> '{}')::int / 10 * 10 = :decade"
        ).bindparams(decade=f.decade)))
    if f.person_id is not None:
        conds.append(rec.in_(text(
            "SELECT entity_id FROM field_value_current WHERE entity_type = 'recording' "
            "AND field IN ('singers', 'music_director', 'lyricist', 'on_screen_performers') "
            "AND value @> jsonb_build_object('persons', jsonb_build_array(:person))"
        ).bindparams(person=f.person_id)))
    if f.album_id is not None:
        conds.append(rec.in_(text(
            "SELECT entity_id FROM field_value_current WHERE entity_type = 'recording' "
            "AND field = 'album' AND value ->> 'album_id' = :album"
        ).bindparams(album=str(f.album_id))))
    return conds


def lane_seconds(conn: Connection) -> dict[str, int]:
    """Curator seconds logged this week (Monday to Sunday, as `timelog.week_hours`) on each
    Pick next lane, by every curator: P-14 halves the team's weekly budget."""
    rows = conn.execute(
        select(review_item.c.kind, func.coalesce(func.sum(decision.c.seconds_spent), 0))
        .join(review_item, review_item.c.id == decision.c.review_item_id)
        .where(review_item.c.kind.in_(PICK_LANES),
               decision.c.created_at >= func.date_trunc("week", func.now()))
        .group_by(review_item.c.kind))
    got = dict(rows.all())
    return {lane: int(got.get(lane, 0)) for lane in PICK_LANES}


def pick_order(conn: Connection) -> list[str]:
    """The Pick next lanes, the one with less curator time this week first; a tie goes to
    the baseline (product owner, 2027-01-02)."""
    spent = lane_seconds(conn)
    return sorted(PICK_LANES, key=lambda lane: (spent[lane], PICK_LANES.index(lane)))


@dataclass(frozen=True)
class Lane:
    kind: str
    label: str
    noun: str
    open: int
    hours: float


@dataclass(frozen=True)
class Pick:
    """What the home page and the item screens say about Pick next."""
    lanes: list[Lane]
    next_kind: str | None
    """The lane the next pick comes from; None when both are empty."""

    @property
    def open(self) -> int:
        return sum(lane.open for lane in self.lanes)

    @property
    def next_noun(self) -> str:
        return LANE_NOUNS.get(self.next_kind or "", "")

    @property
    def empty_lanes(self) -> list[Lane]:
        return [lane for lane in self.lanes if not lane.open]


def pick_summary(conn: Connection) -> Pick:
    spent = lane_seconds(conn)
    lanes = [Lane(k, KIND_LABELS[k], LANE_NOUNS[k], count_open(conn, Filters(kind=k)),
                  spent[k] / 3600) for k in PICK_LANES]
    have = {lane.kind for lane in lanes if lane.open}
    return Pick(lanes, next((k for k in pick_order(conn) if k in have), None))


def next_item(conn: Connection, f: Filters = Filters(), skip: list[int] | None = None):
    if f.picking:
        # The lane behind on time first; if it has nothing open (or only skipped items),
        # the other lane.
        for lane in pick_order(conn):
            item = next_item(conn, replace(f, kind=lane, mix=None), skip)
            if item is not None:
                return item
        return None
    conds = _where(f)
    if skip:
        conds.append(review_item.c.id.not_in(skip))
    item = conn.execute(select(review_item).where(and_(*conds)).order_by(*ORDER)
                        .limit(1)).one_or_none()
    if item is not None and item.kind == "baseline":
        return _next_baseline(conn, f, conds)
    if item is not None and item.kind == songs.KIND:
        return _next_song(conn, f, conds)
    return item


def _next_song(conn: Connection, f: Filters, conds: list[Any]):
    """The next song review (design §11.1; spec FR-41): the highest current priority score,
    with about P-13 of picks from the long tail. After every four popular songs done, at
    20 %, the highest-scoring long-tail song comes next. Ties go to the lower recording id."""
    done = dict(conn.execute(
        select(review_item.c.segment, func.count())
        .where(and_(*_where(f, "done"), SONG)).group_by(review_item.c.segment)).all())
    _, params = current_parameter_set(conn)
    share = float(params.get("P-13", 0.2))
    long_tail = done.get("long_tail", 0)
    first = ("long_tail" if songs.long_tail_next(sum(done.values()) - long_tail, long_tail,
                                                 share) else "popular")
    wanted = (review_item.c.segment == "long_tail") if first == "long_tail" else or_(
        review_item.c.segment != "long_tail", review_item.c.segment.is_(None))
    return conn.execute(
        select(review_item).where(and_(*conds, SONG))
        .order_by(case((wanted, 0), else_=1), SCORE.desc().nulls_last(), _target_recording(),
                  review_item.c.id).limit(1)).one_or_none()


def _next_baseline(conn: Connection, f: Filters, conds: list[Any]):
    """The next baseline record (design §11.1; product owner, 2026-12-26).

    Popular and long-tail stay balanced: the next record comes from the segment with fewer
    records done so far (popular on a tie), so an uneven start is caught up. Within a
    segment the order is fixed and random, from the sample's stored seed and the recording
    id, so partial results spread over decades and the source's order (rule 10)."""
    baseline = [review_item.c.kind == "baseline"]
    done = dict(conn.execute(
        select(review_item.c.segment, func.count())
        .where(and_(*_where(f, "done"), *baseline)).group_by(review_item.c.segment)).all())
    first = "popular" if done.get("popular", 0) <= done.get("long_tail", 0) else "long_tail"
    seed = (select(baseline_sample.c.seed).where(
        baseline_sample.c.id == func.cast(review_item.c.target["sample_id"].astext,
                                          baseline_sample.c.id.type))
        .scalar_subquery())
    shuffle = func.md5(func.concat(seed, ":", review_item.c.target["entity_id"].astext))
    return conn.execute(
        select(review_item).where(and_(*conds, *baseline))
        .order_by(case((review_item.c.segment == first, 0), else_=1), shuffle,
                  review_item.c.id).limit(1)).one_or_none()


def open_items(conn: Connection, f: Filters = Filters(), limit: int = 50):
    return conn.execute(select(review_item).where(and_(*_where(f))).order_by(*ORDER)
                        .limit(limit)).all()


def open_counts(conn: Connection) -> dict[int, int]:
    rows = conn.execute(select(review_item.c.band, func.count()).where(
        review_item.c.state == "open").group_by(review_item.c.band))
    return {band: n for band, n in rows}


def count_open(conn: Connection, f: Filters = Filters()) -> int:
    return conn.execute(select(func.count()).select_from(review_item)
                        .where(and_(*_where(f)))).scalar_one()


def open_kind_counts(conn: Connection) -> list[tuple[str, int, int]]:
    """(kind, lowest band, open count) for every kind with open items, in band order."""
    rows = conn.execute(select(review_item.c.kind, func.min(review_item.c.band), func.count())
                        .where(review_item.c.state == "open").group_by(review_item.c.kind))
    return sorted(((k, b, n) for k, b, n in rows),
                  key=lambda r: (r[1], KIND_LABELS.get(r[0], r[0])))


def get_item(conn: Connection, item_id: int):
    return conn.execute(select(review_item).where(review_item.c.id == item_id)).one_or_none()


def raise_item(conn: Connection, curator_id: int, recording_id: int, field: str,
               note: str = "") -> int:
    """A curator-raised item for one field (design §11.6): band 1 if core, else band 5.
    An open curator-raised item for the same field is reused."""
    spec = RECORDING_FIELDS[field]
    target = {"entity_type": "recording", "entity_id": recording_id, "field": field}
    existing = conn.execute(select(review_item.c.id).where(
        review_item.c.state == "open", review_item.c.kind == "curator_raised",
        review_item.c.target.contains(target))).scalar()
    if existing is not None:
        return existing
    if note.strip():
        target["note"] = note.strip()
    return conn.execute(insert(review_item).values(
        kind="curator_raised", band=1 if spec.core else 5, target=target, is_core=spec.core,
        records_affected=1, created_by_curator=curator_id).returning(review_item.c.id)
    ).scalar_one()


def items_for_recording(conn: Connection, recording_id: int):
    return conn.execute(select(review_item).where(
        review_item.c.state == "open",
        or_(review_item.c.target.contains({"entity_id": recording_id,
                                           "entity_type": "recording"})))
        .order_by(review_item.c.id)).all()
