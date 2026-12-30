"""Grading songs in the catalog DB (design §13; slice 9).

- `run` grades every record in full: the nightly stage `verimu catalog grade`.
- `regrade` grades some records after a decision, in the decision's transaction.

Both append a `grade` row only when a record's bucket or reasons change (product owner,
2026-12-28), and keep `song_priority` (a working table) equal to the current score of every
focus song that is not golden. A record marked *not a song* is left out: once graded, it gets
one row with no bucket (product owner, 2026-12-25).
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import Connection, delete, func, insert, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from verimu.catalog.grade import rules
from verimu.catalog.model.tables import (
    focus_member,
    focus_set,
    grade,
    popularity,
    recording,
    song_priority,
)
from verimu.catalog.registry.parameters import current_parameter_set
from verimu.catalog.review import view

LEFT_OUT = {"left_out": "not_a_song"}
CHUNK = 5000


@dataclass
class Changes:
    grades: list[dict[str, Any]] = field(default_factory=list)
    upserts: list[dict[str, Any]] = field(default_factory=list)
    removed: list[int] = field(default_factory=list)
    buckets: dict[int, str | None] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return not (self.grades or self.upserts or self.removed)


def _id_filter(ids: list[int] | None, column: str = "entity_id") -> str:
    return f" AND {column} = ANY(:ids)" if ids is not None else ""


def load_values(conn: Connection,
                ids: list[int] | None = None) -> dict[int, dict[str, rules.Value]]:
    failed: dict[int, list[str]] = {}
    for fv_id, name in conn.execute(text(
            "SELECT field_value_id, check_name FROM field_value_check WHERE result = 'fail' "
            "ORDER BY field_value_id, check_name")):
        failed.setdefault(fv_id, []).append(name)
    rows = conn.execute(text(
        "SELECT id, entity_id, field, status, "
        "value IS NOT NULL AND jsonb_typeof(value) <> 'null' AS present, "
        "CASE WHEN field = ANY(:credits) THEN value -> 'persons' END AS persons "
        "FROM field_value_current WHERE entity_type = 'recording' AND field = ANY(:fields)"
        + _id_filter(ids)),
        {"credits": list(rules.CREDIT_ROLES), "fields": list(rules.FIELDS),
         **({"ids": ids} if ids is not None else {})})
    out: dict[int, dict[str, rules.Value]] = {}
    for r in rows:
        out.setdefault(r.entity_id, {})[r.field] = rules.Value(
            r.status, bool(r.present), tuple(int(p) for p in (r.persons or [])),
            tuple(failed.get(r.id, ())))
    return out


def confirmed_people(conn: Connection) -> set[int]:
    """People whose current name a curator decision verified (design §13). Merges come with
    M3."""
    return set(conn.execute(text(
        "SELECT entity_id FROM field_value_current WHERE entity_type = 'person' "
        "AND field = 'name' AND status = 'verified' AND decision_id IS NOT NULL")).scalars())


def load_popularity(conn: Connection, ids: list[int] | None = None) -> dict[int, tuple[Any, ...]]:
    """recording -> (views, number of lists, segment) from the latest segment run."""
    latest = select(func.max(popularity.c.run_id)).scalar_subquery()
    q = select(popularity.c.recording_id, popularity.c.views, popularity.c.lists,
               popularity.c.segment).where(popularity.c.run_id == latest)
    if ids is not None:
        q = q.where(popularity.c.recording_id.in_(ids))
    return {r.recording_id: (r.views, len(r.lists or []), r.segment) for r in conn.execute(q)}


def focus_ids(conn: Connection) -> set[int]:
    latest = select(focus_set.c.id).order_by(focus_set.c.version.desc()).limit(1)
    return set(conn.execute(select(focus_member.c.recording_id).where(
        focus_member.c.focus_set_id == latest.scalar_subquery())).scalars())


def latest_grades(conn: Connection, ids: list[int] | None = None) -> dict[int, Any]:
    rows = conn.execute(text(
        "SELECT DISTINCT ON (recording_id) recording_id, grade, reasons FROM grade WHERE true"
        + _id_filter(ids, "recording_id") + " ORDER BY recording_id, id DESC"),
        {"ids": ids} if ids is not None else {})
    return {r.recording_id: r for r in rows}


def _dec(x: float) -> Decimal:
    return Decimal(str(round(x, 4))).quantize(Decimal("0.0001"))


def plan(conn: Connection, ids: list[int] | None = None) -> Changes:
    """What grading `ids` (None: every record) would write."""
    set_id, values = current_parameter_set(conn)
    params = rules.Params.from_values(values)
    records = (sorted(ids) if ids is not None
               else list(conn.execute(select(recording.c.id).order_by(recording.c.id)).scalars()))
    excluded = view.not_songs(conn, records if ids is not None else None)
    vals = load_values(conn, ids)
    confirmed = confirmed_people(conn)
    pop = load_popularity(conn, ids)
    focus = focus_ids(conn)
    before = latest_grades(conn, ids)
    q = select(song_priority)
    if ids is not None:
        q = q.where(song_priority.c.recording_id.in_(ids))
    have = {r.recording_id: r for r in conn.execute(q)}

    ch = Changes()
    want: dict[int, dict[str, Any]] = {}
    for rid in records:
        last = before.get(rid)
        if rid in excluded:
            ch.buckets[rid] = None
            if last is not None and last.grade is not None:
                ch.grades.append({"recording_id": rid, "grade": None, "reasons": LEFT_OUT,
                                  "score": None, "parameter_set_id": set_id})
            continue
        views, lists, _ = pop.get(rid, (None, 0, None))
        g = rules.grade(rules.Inputs(vals.get(rid, {}), confirmed, views, lists), params)
        ch.buckets[rid] = g.bucket
        scored = rid in focus and g.bucket != rules.TEXT_GOLDEN
        if last is None or (last.grade, last.reasons) != (g.bucket, g.reasons):
            ch.grades.append({"recording_id": rid, "grade": g.bucket, "reasons": g.reasons,
                              "score": _dec(g.score) if scored else None,
                              "parameter_set_id": set_id})
        if scored:
            want[rid] = {"recording_id": rid, "readiness": _dec(g.readiness),
                         "popularity": _dec(g.popularity), "audio": _dec(g.audio),
                         "score": _dec(g.score), "parameter_set_id": set_id}
    for rid, row in want.items():
        old = have.get(rid)
        if old is None or any(getattr(old, k) != v for k, v in row.items()):
            ch.upserts.append(row)
    ch.removed = sorted(set(have) - set(want))
    return ch


def write(conn: Connection, ch: Changes, *, run_id: int | None = None,
          decision_id: int | None = None) -> None:
    by = {"run_id": run_id, "decision_id": decision_id}
    for i in range(0, len(ch.grades), CHUNK):
        conn.execute(insert(grade), [{**g, **by} for g in ch.grades[i:i + CHUNK]])
    for i in range(0, len(ch.upserts), CHUNK):
        stmt = pg_insert(song_priority).values([{**u, **by} for u in ch.upserts[i:i + CHUNK]])
        conn.execute(stmt.on_conflict_do_update(
            index_elements=[song_priority.c.recording_id],
            set_={c: stmt.excluded[c] for c in ("readiness", "popularity", "audio", "score",
                                                 "parameter_set_id", "run_id", "decision_id")}
            | {"updated_at": func.now()}))
    if ch.removed:
        conn.execute(delete(song_priority).where(song_priority.c.recording_id.in_(ch.removed)))


def regrade(conn: Connection, recording_ids: list[int], decision_id: int) -> Changes:
    """Grade these records after a decision, in its transaction (design §13)."""
    ch = plan(conn, sorted(set(recording_ids)))
    write(conn, ch, decision_id=decision_id)
    return ch


def counts(conn: Connection, buckets: dict[int, str | None]) -> dict[str, Any]:
    """Buckets, with popular and long-tail side by side (CLAUDE.md rule 9)."""
    segment = {rid: s for rid, (_, _, s) in load_popularity(conn).items()}
    focus = focus_ids(conn)
    out: dict[str, Any] = {}
    for scope, members in (("catalog", buckets), ("focus", {r: b for r, b in buckets.items()
                                                            if r in focus})):
        row: dict[str, int] = {}
        for rid, b in members.items():
            name = b or "left_out"
            row[name] = row.get(name, 0) + 1
            seg = segment.get(rid)
            if seg:
                row[f"{name}_{seg}"] = row.get(f"{name}_{seg}", 0) + 1
        out[scope] = dict(sorted(row.items()))
    return out


def current_buckets(conn: Connection, ids: list[int]) -> dict[int, str | None]:
    return {rid: r.grade for rid, r in latest_grades(conn, ids).items()}


@dataclass
class SongGrade:
    bucket: str | None
    reasons: dict[str, Any]
    graded_at: Any
    priority: Any
    """The `song_priority` row, or None (golden, outside the focus set, or not graded)."""


def song_grade(conn: Connection, rid: int) -> SongGrade | None:
    row = conn.execute(select(grade).where(grade.c.recording_id == rid)
                       .order_by(grade.c.id.desc()).limit(1)).first()
    if row is None:
        return None
    pr = conn.execute(select(song_priority).where(song_priority.c.recording_id == rid)).first()
    return SongGrade(row.grade, row.reasons, row.created_at, pr)


def summary(conn: Connection) -> dict[str, dict[str, int]]:
    """Latest buckets, for the focus set and the whole catalog, each split popular and
    long-tail (CLAUDE.md rule 9): {scope: {bucket or bucket_segment: count}}."""
    rows = conn.execute(text(
        "WITH g AS (SELECT DISTINCT ON (recording_id) recording_id, grade FROM grade "
        "ORDER BY recording_id, id DESC), "
        "p AS (SELECT recording_id, segment FROM popularity "
        "WHERE run_id = (SELECT max(run_id) FROM popularity)), "
        "f AS (SELECT recording_id FROM focus_member WHERE focus_set_id = "
        "(SELECT id FROM focus_set ORDER BY version DESC LIMIT 1)) "
        "SELECT g.grade, p.segment, f.recording_id IS NOT NULL AS focus, count(*) AS n "
        "FROM g LEFT JOIN p USING (recording_id) LEFT JOIN f USING (recording_id) "
        "WHERE g.grade IS NOT NULL GROUP BY 1, 2, 3"))
    out: dict[str, dict[str, int]] = {"focus": {}, "catalog": {}}
    for r in rows:
        for scope in ("catalog", "focus") if r.focus else ("catalog",):
            row = out[scope]
            row[r.grade] = row.get(r.grade, 0) + r.n
            if r.segment:
                key = f"{r.grade}_{r.segment}"
                row[key] = row.get(key, 0) + r.n
    return out
