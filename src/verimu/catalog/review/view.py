"""Read-only views of the catalog for the curator app: search, song page, history
(design §11.2, §11.6; spec NFR-01)."""

from dataclasses import dataclass, field
from typing import Any

from rapidfuzz import fuzz
from sqlalchemy import Connection, and_, cast, func, literal, or_, select, text
from sqlalchemy.dialects.postgresql import JSONB

from verimu.catalog.model.tables import (
    comparison_key,
    curator,
    decision,
    entity_origin,
    field_value,
    field_value_check,
    field_value_source,
    source,
    source_record,
    source_snapshot,
)
from verimu.catalog.normalize import KEY_VERSION
from verimu.catalog.normalize import comparison_key as make_key
from verimu.catalog.review.fields import RECORD_KINDS, RECORDING_FIELDS, Kind, absent_text

CANDIDATE_SCORE = 0.8
"""How close a name must be to be offered as the same person or album (token-sort ratio)."""

CREDIT_FIELDS = [f.name for f in RECORDING_FIELDS.values() if f.kind is Kind.CREDITS]


def current_value(conn: Connection, entity_type: str, entity_id: int, fld: str):
    """The row of an attribute that nothing supersedes, or None."""
    newer = field_value.alias("newer")
    return conn.execute(
        select(field_value).where(
            field_value.c.entity_type == entity_type, field_value.c.entity_id == entity_id,
            field_value.c.field == fld,
            ~select(newer.c.id).where(newer.c.supersedes_id == field_value.c.id).exists())
    ).one_or_none()


def current_values(conn: Connection, entity_type: str, entity_id: int) -> dict[str, Any]:
    newer = field_value.alias("newer")
    rows = conn.execute(
        select(field_value).where(
            field_value.c.entity_type == entity_type, field_value.c.entity_id == entity_id,
            ~select(newer.c.id).where(newer.c.supersedes_id == field_value.c.id).exists()))
    return {r.field: r for r in rows}


def names(conn: Connection, entity_type: str, ids: list[int]) -> dict[int, str]:
    """Current names of persons or albums."""
    if not ids:
        return {}
    newer = field_value.alias("newer")
    rows = conn.execute(
        select(field_value.c.entity_id, field_value.c.value).where(
            field_value.c.entity_type == entity_type, field_value.c.field == "name",
            field_value.c.entity_id.in_(ids),
            ~select(newer.c.id).where(newer.c.supersedes_id == field_value.c.id).exists()))
    return {r.entity_id: r.value for r in rows}


def display(conn: Connection, fld: str, value: Any) -> str:
    """A value as a curator reads it: names instead of IDs."""
    if value is None:
        return ""
    if is_absent(value):
        return f"Absent: {absent_text(fld)}"
    spec = RECORDING_FIELDS.get(fld)
    kind = spec.kind if spec else Kind.TEXT
    if kind is Kind.ALBUM:
        album_id = value.get("album_id")
        return names(conn, "album", [album_id]).get(album_id, f"album {album_id}")
    if kind is Kind.CREDITS:
        ids = value.get("persons", [])
        known = names(conn, "person", ids)
        text_ = ", ".join(known.get(i, f"person {i}") for i in ids)
        return text_ + ("" if value.get("order_status") != "credited" else " (credited order)")
    if kind is Kind.TAGS:
        return ", ".join(value)
    if kind is Kind.CHOICE:
        return RECORD_KINDS.get(value, str(value))
    return str(value)


def not_songs(conn: Connection, ids: list[int] | None = None) -> set[int]:
    """Recordings whose current `record_kind` is *not a song* (product owner, 2026-12-25)."""
    newer = field_value.alias("newer")
    q = select(field_value.c.entity_id).where(
        field_value.c.entity_type == "recording", field_value.c.field == "record_kind",
        field_value.c.value == cast(literal("\"not_a_song\""), JSONB),
        ~select(newer.c.id).where(newer.c.supersedes_id == field_value.c.id).exists())
    if ids is not None:
        q = q.where(field_value.c.entity_id.in_(ids))
    return set(conn.execute(q).scalars())




def is_absent(value: Any) -> bool:
    """A curator decided the song does not have this attribute (spec FR-15, FR-43)."""
    return isinstance(value, dict) and value.get("absent") is True


def album_id(value: Any) -> int | None:
    return value.get("album_id") if isinstance(value, dict) else None


def person_ids(value: Any) -> list[int]:
    return list(value.get("persons", [])) if isinstance(value, dict) else []


@dataclass
class SourceRef:
    source: str
    tier: int | None
    snapshot_id: int
    record_id: int
    record_key: str
    raw: Any


def sources_of(conn: Connection, value_id: int, raw_column: str | None = None) -> list[SourceRef]:
    rows = conn.execute(
        select(source.c.name, source.c.tier, source_snapshot.c.id.label("snapshot_id"),
               source_record.c.id, source_record.c.source_record_key, source_record.c.payload)
        .join(source_record, source_record.c.id == field_value_source.c.source_record_id)
        .join(source_snapshot, source_snapshot.c.id == source_record.c.snapshot_id)
        .join(source, source.c.id == source_snapshot.c.source_id)
        .where(field_value_source.c.field_value_id == value_id)
        .order_by(source_record.c.id).limit(20))
    refs = []
    for r in rows:
        raw = r.payload.get("text") if "text" in r.payload else (
            r.payload.get(raw_column) if raw_column else None)
        refs.append(SourceRef(r.name, r.tier, r.snapshot_id, r.id, r.source_record_key, raw))
    return refs


def checks_of(conn: Connection, value_id: int):
    return conn.execute(select(field_value_check).where(
        field_value_check.c.field_value_id == value_id).order_by(field_value_check.c.id)).all()


@dataclass
class Version:
    row: Any
    shown: str
    decision: Any = None
    curator: str | None = None
    sources: list[SourceRef] = field(default_factory=list)


def history(conn: Connection, entity_type: str, entity_id: int, fld: str,
            raw_column: str | None = None) -> list[Version]:
    """Every version of an attribute, newest first, with who decided it and on what evidence."""
    rows = conn.execute(select(field_value).where(
        field_value.c.entity_type == entity_type, field_value.c.entity_id == entity_id,
        field_value.c.field == fld).order_by(field_value.c.id.desc())).all()
    out = []
    for r in rows:
        v = Version(r, display(conn, fld, r.value), sources=sources_of(conn, r.id, raw_column))
        if r.decision_id is not None:
            v.decision = conn.execute(select(decision).where(decision.c.id == r.decision_id)).one()
            v.curator = conn.execute(select(curator.c.name).where(
                curator.c.id == v.decision.curator_id)).scalar_one()
        out.append(v)
    return out


def source_key_of(conn: Connection, recording_id: int) -> str | None:
    return conn.execute(select(entity_origin.c.natural_key).where(
        entity_origin.c.entity_type == "recording",
        entity_origin.c.entity_id == recording_id)).scalar()


def recordings_with(conn: Connection, fld_condition: str, params: dict[str, Any],
                    limit: int = 50) -> list[int]:
    rows = conn.execute(text(
        "SELECT DISTINCT entity_id FROM field_value_current WHERE entity_type = 'recording' AND "
        f"{fld_condition} ORDER BY entity_id LIMIT :limit"), {**params, "limit": limit})
    return [r[0] for r in rows]


def recordings_of_album(conn: Connection, album_id: int, limit: int = 50) -> list[int]:
    return recordings_with(conn, "field = 'album' AND value ->> 'album_id' = :a",
                           {"a": str(album_id)}, limit)


def recordings_of_person(conn: Connection, person_id: int, limit: int = 50) -> list[int]:
    return recordings_with(
        conn, "field IN ('singers', 'music_director', 'lyricist', 'on_screen_performers') "
        "AND value @> jsonb_build_object('persons', jsonb_build_array(:p))",
        {"p": person_id}, limit)


@dataclass
class SongLine:
    id: int
    title: str
    title_devanagari: str
    year: Any
    album: str


def song_lines(conn: Connection, ids: list[int]) -> list[SongLine]:
    """Title, year and album of each recording, in the order given, in two queries."""
    if not ids:
        return []
    newer = field_value.alias("newer")
    rows = conn.execute(select(field_value.c.entity_id, field_value.c.field, field_value.c.value)
                        .where(field_value.c.entity_type == "recording",
                               field_value.c.entity_id.in_(ids),
                               field_value.c.field.in_(["title_roman", "title_devanagari",
                                                        "release_year", "album"]),
                               ~select(newer.c.id).where(
                                   newer.c.supersedes_id == field_value.c.id).exists()))
    vals: dict[int, dict[str, Any]] = {i: {} for i in ids}
    for r in rows:
        vals[r.entity_id][r.field] = r.value
    album_ids = [a for v in vals.values() if (a := album_id(v.get("album"))) is not None]
    album_names = names(conn, "album", album_ids)
    return [SongLine(i, v.get("title_roman") or "", v.get("title_devanagari") or "",
                     v.get("release_year") or "",
                     album_names.get(album_id(v.get("album")), ""))
            for i, v in ((i, vals[i]) for i in ids)]


@dataclass
class Hit:
    entity_type: str
    entity_id: int
    field: str
    text: str
    score: float


def search(conn: Connection, query: str, limit: int = 50) -> list[Hit]:
    """Titles, persons and albums whose comparison key contains every word of the query's key,
    in either script (design §11.6)."""
    qkey = make_key(query)
    words = [w for w in qkey.split() if w]
    if not words:
        return []
    newer = field_value.alias("newer")
    like = [comparison_key.c.key.like(f"%{w.replace('%', '').replace('_', '')}%")
            for w in words]
    rows = conn.execute(
        select(field_value.c.entity_type, field_value.c.entity_id, field_value.c.field,
               field_value.c.value, comparison_key.c.key)
        .join(comparison_key, comparison_key.c.field_value_id == field_value.c.id)
        .where(comparison_key.c.key_version == KEY_VERSION, and_(*like),
               ~select(newer.c.id).where(newer.c.supersedes_id == field_value.c.id).exists())
        .limit(2000)).all()
    hits = []
    for r in rows:
        score = 1.0 if r.key == qkey else fuzz.token_set_ratio(r.key, qkey) / 100 * 0.99
        hits.append(Hit(r.entity_type, r.entity_id, r.field, str(r.value), score))
    hits.sort(key=lambda h: (-h.score, h.text))
    seen, out = set(), []
    for h in hits:
        key = (h.entity_type, h.entity_id)
        if key not in seen:
            seen.add(key)
            out.append(h)
    return out[:limit]


def name_candidates(conn: Connection, entity_type: str, name: str, limit: int = 8) -> list[Hit]:
    """Persons or albums whose name is close to `name`: same words in any order, or similar
    spelling (for example "K. S. Chithra" finds "Chithra K S", and "S. P. Balasubrahmanyam"
    finds "S. P. Balasubramaniam"). Best match first."""
    qkey = make_key(name)
    stems = [w[:4] for w in qkey.split() if len(w) >= 3] or [w for w in qkey.split() if w]
    if not stems:
        return []
    newer = field_value.alias("newer")
    rows = conn.execute(
        select(field_value.c.entity_id, field_value.c.value, comparison_key.c.key)
        .join(comparison_key, comparison_key.c.field_value_id == field_value.c.id)
        .where(comparison_key.c.key_version == KEY_VERSION,
               field_value.c.entity_type == entity_type, field_value.c.field == "name",
               or_(*[comparison_key.c.key.like(f"%{w.replace('%', '').replace('_', '')}%")
                     for w in stems]),
               ~select(newer.c.id).where(newer.c.supersedes_id == field_value.c.id).exists())
        .limit(5000)).all()
    scored = []
    for r in rows:
        score = 1.0 if r.key == qkey else fuzz.token_sort_ratio(r.key, qkey) / 100
        if score >= CANDIDATE_SCORE:
            scored.append(Hit(entity_type, r.entity_id, "name", str(r.value), score))
    scored.sort(key=lambda h: (-h.score, h.text))
    return scored[:limit]


def frozen_exists(conn: Connection) -> bool:
    return bool(conn.execute(text("SELECT EXISTS (SELECT 1 FROM snapshot_freeze)")).scalar())


def count_recordings(conn: Connection) -> int:
    return conn.execute(select(func.count()).select_from(
        entity_origin).where(entity_origin.c.entity_type == "recording")).scalar_one()
