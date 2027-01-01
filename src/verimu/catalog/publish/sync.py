"""The sync: bring the published schema to the reviewed songs (music player plan §5.3, §5.5).

`plan` reads the catalog and the published tables and works out what differs; `apply` writes
only that, in the caller's transaction. Nothing in the catalog schema is changed.

A song is published when its baseline item is done, unless it is *not a song* (spec FR-16).
Only baseline songs count as reviewed (product owner, 2026-12-25).
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Connection, delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from verimu.catalog.grade import stage as grade_stage
from verimu.catalog.model import published as P
from verimu.catalog.model.tables import (
    baseline_label,
    baseline_member,
    comparison_key,
    decision,
    field_value,
    name_link,
    popularity,
    recording,
    review_item,
)
from verimu.catalog.normalize import KEY_VERSION
from verimu.catalog.normalize.categories import Vocabulary
from verimu.catalog.publish.build import (
    CatalogValue,
    Decided,
    Label,
    Linked,
    Ref,
    Song,
    SongInput,
    build,
    split_script,
)
from verimu.catalog.review import view
from verimu.catalog.review.fields import LABEL_METHOD

STATUS = "reviewed"
"""A reviewed song that the grader has not found text golden (design §13)."""


def statuses(conn: Connection, ids: list[int]) -> dict[int, str]:
    """`text_golden` for a song the grader found text golden, else *reviewed* (product owner,
    2026-12-30). The player shows text_golden as *Verified*."""
    golden = {rid for rid, b in grade_stage.current_buckets(conn, ids).items()
              if b == "text_golden"}
    return {rid: "text_golden" if rid in golden else STATUS for rid in ids}
_ATTR_COLUMNS = ("origin", "answer", "evidence_kind", "decided_at", "value", "matches",
                 "source_value")
TYPED_POSITION = 1000


class DbLookup:
    """The catalog's people and films, read once each."""

    def __init__(self, conn: Connection):
        self.conn = conn
        self._names: dict[tuple[str, int], str | None] = {}
        self._keys: dict[tuple[str, str], list[int]] = {}
        self._types: dict[int, str | None] = {}
        self._links: dict[int, dict[tuple[str, str], Linked]] | None = None

    def _name(self, entity_type: str, entity_id: int) -> str | None:
        k = (entity_type, entity_id)
        if k not in self._names:
            name = view.names(self.conn, entity_type, [entity_id]).get(entity_id)
            self._names[k] = name if isinstance(name, str) and name.strip() else None
        return self._names[k]

    def _named(self, entity_type: str, key: str) -> list[int]:
        k = (entity_type, key)
        if k not in self._keys:
            newer = field_value.alias("newer")
            self._keys[k] = sorted(set(self.conn.execute(
                select(field_value.c.entity_id)
                .join(comparison_key, comparison_key.c.field_value_id == field_value.c.id)
                .where(field_value.c.entity_type == entity_type,
                       field_value.c.field == "name",
                       comparison_key.c.key_version == KEY_VERSION,
                       comparison_key.c.key == key,
                       ~select(newer.c.id).where(newer.c.supersedes_id == field_value.c.id)
                       .exists())).scalars()))
        return self._keys[k]

    def person_name(self, person_id: int) -> str | None:
        return self._name("person", person_id)

    def persons_named(self, key: str) -> list[int]:
        return self._named("person", key)

    def album_name(self, album_id: int) -> str | None:
        return self._name("album", album_id)

    def albums_named(self, key: str) -> list[int]:
        return self._named("album", key)

    def name_link(self, recording_id: int, fld: str, key: str) -> Linked | None:
        """The reviewer's current link of a typed name (design §11.7): the newest row that
        no other row supersedes."""
        if self._links is None:
            newer = name_link.alias("newer")
            self._links = {}
            for r in self.conn.execute(
                    select(name_link).where(~select(newer.c.id).where(
                        newer.c.supersedes_id == name_link.c.id).exists())
                    .order_by(name_link.c.id)):
                self._links.setdefault(r.recording_id, {})[(r.field, r.name_key)] = Linked(
                    r.person_id if r.person_id is not None else r.album_id)
        return self._links.get(recording_id, {}).get((fld, key))

    def album_type(self, album_id: int) -> str | None:
        if album_id not in self._types:
            v = view.current_value(self.conn, "album", album_id, "album_type")
            self._types[album_id] = v.value if v is not None and isinstance(v.value, str) \
                else None
        return self._types[album_id]


def reviewed_songs(conn: Connection) -> dict[int, Any]:
    """Recording id -> when its baseline item was done; *not a song* records left out."""
    rows = conn.execute(
        select(baseline_member.c.recording_id, func.max(review_item.c.closed_at))
        .join(review_item, review_item.c.id == baseline_member.c.review_item_id)
        .where(review_item.c.state == "done")
        .group_by(baseline_member.c.recording_id)).all()
    done = {r[0]: r[1] for r in rows}
    for rid in view.not_songs(conn, list(done)):
        done.pop(rid)
    return done


def _labels(conn: Connection, rid: int) -> dict[str, Label]:
    rows = conn.execute(
        select(baseline_label.c.field, baseline_label.c.value, decision.c.action,
               decision.c.evidence_kind, decision.c.created_at)
        .join(decision, decision.c.id == baseline_label.c.decision_id)
        .where(baseline_label.c.recording_id == rid).order_by(baseline_label.c.id))
    return {r.field: Label(r.value, r.action, r.evidence_kind, r.created_at) for r in rows}


def _catalog(conn: Connection, rid: int) -> dict[str, CatalogValue]:
    """The catalog's values. A value applied from a baseline label (slice 16) is that label,
    which the publish already reads: the value it superseded stands in for it, so the
    published song and its "What the curator changed" stay as they were."""
    rows = view.current_values(conn, "recording", rid)
    for f, r in list(rows.items()):
        if r.method == LABEL_METHOD:
            prev = conn.execute(select(field_value).where(
                field_value.c.id == r.supersedes_id)).first() if r.supersedes_id else None
            if prev is None:
                del rows[f]
            else:
                rows[f] = prev
    ids = [r.decision_id for r in rows.values()
           if r.decision_id is not None and r.status == "verified"]
    decided = {d.id: Decided(d.evidence_kind, d.created_at) for d in conn.execute(
        select(decision.c.id, decision.c.evidence_kind, decision.c.created_at)
        .where(decision.c.id.in_(ids)))} if ids else {}
    return {f: CatalogValue(r.value, decided.get(r.decision_id) if r.status == "verified"
                            else None) for f, r in rows.items()}


def _popularity(conn: Connection, rid: int) -> tuple[int | None, int | None]:
    row = conn.execute(select(popularity.c.views, popularity.c.list_score)
                       .where(popularity.c.recording_id == rid)
                       .order_by(popularity.c.run_id.desc()).limit(1)).first()
    return (row.views, row.list_score) if row else (None, None)


def desired(conn: Connection, vocabulary: Vocabulary) -> dict[int, Song]:
    lookup = DbLookup(conn)
    out = {}
    for rid, reviewed_at in sorted(reviewed_songs(conn).items()):
        views, score = _popularity(conn, rid)
        out[rid] = build(SongInput(rid, reviewed_at, _catalog(conn, rid), _labels(conn, rid),
                                   views, score), lookup, vocabulary)
    return out


def _category_rows(vocabulary: Vocabulary, songs: dict[int, Song]) -> dict[str, tuple[str, int]]:
    rows = {n: ("category", i) for i, n in enumerate(vocabulary.categories, start=1)}
    start = len(rows) + 1
    rows |= {n: ("kept_tag", start + i) for i, n in enumerate(vocabulary.tags)}
    for s in songs.values():
        for c in s.categories:
            rows.setdefault(c, ("typed", TYPED_POSITION))
    return rows


SUMMARY_COUNTS = ("catalog_songs", "catalog_popular", "catalog_long_tail", "reviewed",
                  "reviewed_popular", "reviewed_long_tail")


def summary(conn: Connection, reviewed: list[int]) -> dict[str, int]:
    """Catalog counts for the player's internal view (migration 0012). Popular and long-tail
    come from the latest segment run, always side by side (CLAUDE.md rule 9). Records marked
    *not a song* are left out."""
    excluded = view.not_songs(conn)
    songs = conn.execute(select(func.count()).select_from(recording)).scalar_one()
    latest = select(func.max(popularity.c.run_id)).scalar_subquery()
    q = (select(popularity.c.recording_id, popularity.c.segment)
         .where(popularity.c.run_id == latest))
    segment = {r.recording_id: r.segment for r in conn.execute(q)
               if r.recording_id not in excluded}
    counts = {"catalog_songs": songs - len(excluded),
              "catalog_popular": sum(1 for v in segment.values() if v == "popular"),
              "catalog_long_tail": sum(1 for v in segment.values() if v == "long_tail"),
              "reviewed": len(reviewed)}
    counts["reviewed_popular"] = sum(1 for r in reviewed if segment.get(r) == "popular")
    counts["reviewed_long_tail"] = sum(1 for r in reviewed if segment.get(r) == "long_tail")
    return counts


@dataclass
class Plan:
    songs: dict[int, Song]
    status: dict[int, str] = field(default_factory=dict)
    new: list[int] = field(default_factory=list)
    changed: dict[int, list[str]] = field(default_factory=dict)
    """Song id -> the attributes that changed (and "popularity")."""
    removed: list[int] = field(default_factory=list)
    categories: dict[str, tuple[str, int]] = field(default_factory=dict)
    """Category rows to insert or update: name -> (kind, position)."""
    old: dict[tuple[int, str], Any] = field(default_factory=dict)
    """Published attribute values before the sync, for the change log."""
    summary: dict[str, int] | None = None
    """The counts to write, when they differ from the published ones."""

    @property
    def empty(self) -> bool:
        return not (self.new or self.changed or self.removed or self.categories
                    or self.summary)

    def report(self) -> dict[str, Any]:
        links: dict[str, list[str]] = {"by_name": [], "unlinked": []}
        for s in self.songs.values():
            refs = [r for _, _, r in s.credits] + ([s.film] if s.film else [])
            for r in refs:
                if r.step in links:
                    links[r.step].append(f"{s.id}: {r.name}")
        return {"published": len(self.songs), "added": len(self.new),
                "changed": len(self.changed), "removed": len(self.removed),
                "categories_written": len(self.categories),
                "summary_written": self.summary,
                "matched_by_name": links["by_name"], "unlinked": links["unlinked"]}


def _attr_row(a) -> dict[str, Any]:
    return {c: getattr(a, c) for c in _ATTR_COLUMNS}


def plan(conn: Connection, vocabulary: Vocabulary) -> Plan:
    songs = desired(conn, vocabulary)
    p = Plan(songs, statuses(conn, sorted(songs)))
    have = {r.id: r for r in conn.execute(select(P.song))}
    attrs: dict[int, dict[str, dict[str, Any]]] = {}
    for r in conn.execute(select(P.song_attribute)):
        attrs.setdefault(r.song_id, {})[r.attribute] = _attr_row(r)
        p.old[(r.song_id, r.attribute)] = r.value
    search = {r.song_id: r for r in conn.execute(select(P.song_search))}
    for sid, s in songs.items():
        if sid not in have:
            p.new.append(sid)
            continue
        row = have[sid]
        diff = [a for a, v in s.attributes.items()
                if _attr_row(v) != attrs.get(sid, {}).get(a)]
        diff += [a for a in set(attrs.get(sid, {})) - set(s.attributes)]
        if (row.status, row.reviewed_at) != (p.status[sid], s.reviewed_at):
            diff.append("status")
        sr = search.get(sid)
        if sr is None or (sr.views, sr.list_score) != (s.views, s.list_score):
            diff.append("popularity")
        elif (sr.keys, sr.title_keys) != (s.keys, s.title_keys):
            diff.append("search")
        if diff:
            p.changed[sid] = sorted(set(diff))
    p.removed = sorted(set(have) - set(songs))
    existing = {r.name: (r.kind, r.position) for r in conn.execute(select(P.category))}
    p.categories = {n: v for n, v in _category_rows(vocabulary, songs).items()
                    if existing.get(n) != v}
    counts = summary(conn, sorted(songs))
    row = conn.execute(select(P.summary)).first()
    if row is None or any(getattr(row, k) != v for k, v in counts.items()):
        p.summary = counts
    return p


def _ref_id(conn: Connection, table, catalog_column: str, ref: Ref) -> int:
    """The published id of a person or film, created or updated as needed. A name first
    known unlinked keeps its id when it is later linked."""
    en, dn = split_script(ref.name)
    values = {"name_key": ref.key, "name_en": en, "name_dn": dn,
              "linked": ref.catalog_id is not None, catalog_column: ref.catalog_id}
    if table is P.film:
        values["album_type"] = ref.album_type
    row = None
    if ref.catalog_id is not None:
        row = conn.execute(select(table).where(table.c[catalog_column] == ref.catalog_id)
                           ).first()
    if row is None:
        row = conn.execute(select(table).where(table.c.name_key == ref.key,
                                               table.c[catalog_column].is_(None))).first()
    if row is None:
        return conn.execute(insert(table).values(values).returning(table.c.id)).scalar_one()
    if any(getattr(row, k) != v for k, v in values.items()):
        conn.execute(update(table).where(table.c.id == row.id).values(values))
    return row.id


def _clear(conn: Connection, sid: int) -> None:
    for t in (P.song_credit, P.song_category, P.song_lyrics, P.song_search, P.song_attribute):
        conn.execute(delete(t).where(t.c.song_id == sid))


def _write_song(conn: Connection, s: Song, run_id: int, categories: dict[str, int],
                status: str = STATUS) -> None:
    film_id = _ref_id(conn, P.film, "catalog_album_id", s.film) if s.film else None
    row = {"title_en": s.title_en, "title_dn": s.title_dn, "film_id": film_id,
           "release_year": s.release_year, "status": status, "reviewed_at": s.reviewed_at,
           "published_at": func.now(), "publish_run": run_id}
    conn.execute(pg_insert(P.song).values(id=s.id, **row)
                 .on_conflict_do_update(index_elements=[P.song.c.id], set_=row))
    _clear(conn, s.id)
    credits = [{"song_id": s.id, "role": role, "position": pos,
                "person_id": _ref_id(conn, P.person, "catalog_person_id", ref)}
               for role, pos, ref in s.credits]
    if credits:
        conn.execute(insert(P.song_credit), credits)
    if s.categories:
        conn.execute(insert(P.song_category), [{"song_id": s.id, "category_id": categories[c]}
                                                for c in s.categories])
    if s.lyrics:
        conn.execute(insert(P.song_lyrics), [
            {"song_id": s.id, "script": x.script, "text": x.text, "verdict": x.verdict,
             "problem": x.problem} for x in s.lyrics])
    lyrics = s.lyrics_text
    conn.execute(insert(P.song_search).values(
        song_id=s.id, keys=s.keys, title_keys=s.title_keys, views=s.views, list_score=s.list_score,
        lyrics=func.to_tsvector("simple", lyrics) if lyrics else None))
    conn.execute(insert(P.song_attribute), [
        {"song_id": s.id, "attribute": a, **_attr_row(v)} for a, v in s.attributes.items()])


def apply(conn: Connection, p: Plan, run_id: int, change_log: bool = True) -> None:
    for name, (kind, position) in sorted(p.categories.items()):
        conn.execute(pg_insert(P.category).values(name=name, kind=kind, position=position)
                     .on_conflict_do_update(index_elements=[P.category.c.name],
                                            set_={"kind": kind, "position": position}))
    categories = {r.name: r.id for r in conn.execute(select(P.category.c.name, P.category.c.id))}
    changes: list[dict[str, Any]] = []
    for sid in p.new:
        s = p.songs[sid]
        _write_song(conn, s, run_id, categories, p.status.get(sid, STATUS))
        changes += [{"song_id": sid, "attribute": a, "old_value": None, "new_value": v.value,
                     "reason": "new_song"} for a, v in s.attributes.items()]
    for sid, attrs in sorted(p.changed.items()):
        s = p.songs[sid]
        _write_song(conn, s, run_id, categories, p.status.get(sid, STATUS))
        for a in attrs:
            new = s.attributes[a].value if a in s.attributes else (
                {"views": s.views, "list_score": s.list_score} if a == "popularity"
                else p.status.get(sid) if a == "status" else None)
            changes.append({"song_id": sid, "attribute": a, "old_value": p.old.get((sid, a)),
                            "new_value": new, "reason": "changed"})
    for sid in p.removed:
        title = p.old.get((sid, "title"))
        _clear(conn, sid)
        conn.execute(delete(P.song).where(P.song.c.id == sid))
        changes.append({"song_id": sid, "attribute": "song", "old_value": title,
                        "new_value": None, "reason": "removed"})
    if p.summary is not None:
        row = {**p.summary, "run_id": run_id, "updated_at": func.now()}
        conn.execute(pg_insert(P.summary).values(id=1, **row)
                     .on_conflict_do_update(index_elements=[P.summary.c.id], set_=row))
    if change_log and changes:
        conn.execute(insert(P.song_change), [{**c, "run_id": run_id} for c in changes])
