"""The seed (design §5.6): proposed catalog values from the frozen source snapshots.

Rules:
- every value is *proposed*, with method `source_seed` and the mapping version;
- one recording per source song row, one person per distinct raw spelling of a name, one
  album per distinct album name and release year. Nothing is merged;
- the lyrics files are the master copy; the database lyrics columns are a cross-check only;
- problems are recorded as `field_value_check` rows, never as review items: routing them into
  the queue needs the focus set (spec FR-40), which comes later;
- rerunning on the same snapshots creates nothing new, and an attribute that already has a
  value (for example a curator's) is never given a seed value.
"""

import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Connection, Table, insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from verimu.catalog.adapters import lyrics_files, pg_source
from verimu.catalog.adapters.pg_source import TableName
from verimu.catalog.history.snapshots import frozen_snapshots
from verimu.catalog.model.tables import (
    album,
    comparison_key,
    entity_origin,
    field_value,
    field_value_check,
    field_value_source,
    person,
    recording,
    source_record,
)
from verimu.catalog.normalize import KEY_VERSION, Script, detect_script
from verimu.catalog.normalize import comparison_key as make_key
from verimu.catalog.seed.mapping import CREDIT_FIELDS, Mapping

METHOD = "source_seed"
CHUNK = 1000
EXAMPLES = 20
YEAR_RANGE = (1900, 2100)
_SPACES = re.compile(r"\s+")


class SeedError(RuntimeError):
    """The seed was refused before it started."""


def clean(value: Any) -> str:
    """NFC, trimmed, inner whitespace collapsed. The raw spelling is otherwise kept."""
    if value is None:
        return ""
    return _SPACES.sub(" ", unicodedata.normalize("NFC", str(value))).strip()


def script_name(text: str) -> str:
    script = detect_script(text)
    return script.value if script else "none"


def comparable_text(text: str | None) -> str:
    """Lyrics text as compared between the files and the database: a leading byte-order mark
    removed, line endings unified and surrounding whitespace removed. These are storage
    artifacts (about 1,600 database values start with a byte-order mark, as their files do).
    Nothing else is changed."""
    text = (text or "").removeprefix("\ufeff")
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


@dataclass
class NewValue:
    entity_type: str
    entity_id: int
    field: str
    value: Any
    script: str | None = None
    sources: list[int] = field(default_factory=list)
    checks: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)
    key_text: str | None = None


@dataclass
class SeedReport:
    created: Counter = field(default_factory=Counter)
    values: Counter = field(default_factory=Counter)
    already_present: int = 0
    skipped: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    checks_failed: Counter = field(default_factory=Counter)
    lyrics_orphans: dict[str, int] = field(default_factory=dict)

    def skip(self, reason: str, song_key: str) -> None:
        self.skipped[reason].append(song_key)

    def as_dict(self) -> dict[str, Any]:
        return {
            "created": dict(self.created),
            "values": dict(sorted(self.values.items())),
            "already_present": self.already_present,
            "skipped": {reason: {"count": len(keys), "examples": keys[:EXAMPLES]}
                        for reason, keys in sorted(self.skipped.items())},
            "checks_failed": dict(sorted(self.checks_failed.items())),
            "lyrics_orphans": self.lyrics_orphans,
        }


def _chunks(items: Iterable[Any], size: int) -> Iterator[list[Any]]:
    batch: list[Any] = []
    for item in items:
        batch.append(item)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


class Seeder:
    def __init__(self, conn: Connection, mapping: Mapping, run_id: int):
        self.conn = conn
        self.mapping = mapping
        self.run_id = run_id
        self.report = SeedReport()
        frozen = {s.source: s for s in frozen_snapshots(conn)}
        if pg_source.SOURCE_NAME not in frozen:
            raise SeedError("No frozen baseline yet: run `verimu catalog snapshot freeze`.")
        self.pg_snapshot = frozen[pg_source.SOURCE_NAME].id
        self.lyrics_snapshots = {script: frozen[name].id
                                 for script, name in lyrics_files.SOURCE_NAMES.items()
                                 if name in frozen}
        self.snapshot_ids = [self.pg_snapshot, *self.lyrics_snapshots.values()]
        self.prefix = f"{TableName.parse(mapping.song_table)}:"
        self.origins: dict[tuple[str, str], int] = {
            (r.entity_type, r.natural_key): r.entity_id
            for r in conn.execute(select(entity_origin.c.entity_type, entity_origin.c.natural_key,
                                         entity_origin.c.entity_id)
                                  .where(entity_origin.c.entity_type.in_(["person", "album"])))
        }
        # The seed's own name value of each person and album, to attach more sources to.
        self.name_values: dict[tuple[str, int], int] = {
            (r.entity_type, r.entity_id): r.id
            for r in conn.execute(select(field_value.c.id, field_value.c.entity_type,
                                         field_value.c.entity_id)
                                  .where(field_value.c.field == "name",
                                         field_value.c.method == METHOD,
                                         field_value.c.supersedes_id.is_(None)))
        }
        self.seen_song_keys: set[str] = set()

    # -- entities --------------------------------------------------------------------------

    def _create(self, table: Table, entity_type: str, natural_keys: list[str]) -> list[int]:
        if not natural_keys:
            return []
        ids = self.conn.execute(
            insert(table).returning(table.c.id, sort_by_parameter_order=True),
            [{"run_id": self.run_id} for _ in natural_keys],
        ).scalars().all()
        self.conn.execute(insert(entity_origin), [
            {"entity_type": entity_type, "natural_key": k, "entity_id": i, "run_id": self.run_id}
            for k, i in zip(natural_keys, ids, strict=True)])
        self.report.created[entity_type] += len(ids)
        return list(ids)

    def _named_entities(self, table: Table, entity_type: str,
                        wanted: dict[str, str]) -> None:
        """Create missing persons or albums. `wanted` maps natural key -> display name."""
        new_keys = [k for k in wanted if (entity_type, k) not in self.origins]
        ids = self._create(table, entity_type, new_keys)
        names = []
        for k, i in zip(new_keys, ids, strict=True):
            self.origins[(entity_type, k)] = i
            name = wanted[k]
            names.append(NewValue(entity_type, i, "name", name, script=script_name(name),
                                  key_text=name))
        for value, value_id in zip(names, self._insert_values(names), strict=True):
            self.name_values[(entity_type, value.entity_id)] = value_id

    # -- values ----------------------------------------------------------------------------

    def _insert_values(self, values: list[NewValue]) -> list[int]:
        if not values:
            return []
        ids = self.conn.execute(
            insert(field_value).returning(field_value.c.id, sort_by_parameter_order=True),
            [{"entity_type": v.entity_type, "entity_id": v.entity_id, "field": v.field,
              "script": None if v.script == "none" else v.script, "value": v.value,
              "status": "proposed", "method": METHOD,
              "method_version": self.mapping.method_version, "run_id": self.run_id}
             for v in values],
        ).scalars().all()
        sources, checks, keys = [], [], []
        for v, value_id in zip(values, ids, strict=True):
            self.report.values[f"{v.entity_type}.{v.field}"] += 1
            sources += [{"field_value_id": value_id, "source_record_id": s, "role": "supports"}
                        for s in dict.fromkeys(v.sources)]
            for name, result, evidence in v.checks:
                checks.append({"field_value_id": value_id, "check_name": name, "result": result,
                               "evidence": evidence, "run_id": self.run_id})
                if result == "fail":
                    self.report.checks_failed[f"{v.field}.{name}"] += 1
            if v.key_text:
                key = make_key(v.key_text)
                if key:
                    keys.append({"field_value_id": value_id, "key_version": KEY_VERSION,
                                 "key": key})
        for table, rows in ((field_value_source, sources), (field_value_check, checks),
                            (comparison_key, keys)):
            if rows:
                self.conn.execute(insert(table), rows)
        return list(ids)

    def _link_name_sources(self, links: set[tuple[str, int, int]]) -> None:
        """Every source record that spells a person or album name supports its name value."""
        rows = [{"field_value_id": self.name_values[(t, e)], "source_record_id": r,
                 "role": "supports"}
                for t, e, r in sorted(links) if (t, e) in self.name_values]
        for batch in _chunks(rows, 5000):
            self.conn.execute(pg_insert(field_value_source).on_conflict_do_nothing(), batch)

    # -- one chunk of song rows ------------------------------------------------------------

    def _lyrics_records(self, script: str, song_keys: list[str]) -> dict[str, Any]:
        snapshot = self.lyrics_snapshots.get(script)
        if snapshot is None:
            return {}
        names = [f"{k}{lyrics_files.EXPECTED_SUFFIX}" for k in song_keys]
        rows = self.conn.execute(
            select(source_record.c.id, source_record.c.source_record_key,
                   source_record.c.payload)
            .where(source_record.c.snapshot_id == snapshot,
                   source_record.c.source_record_key.in_(names)))
        return {r.payload["song_key"]: r for r in rows}

    def seed_chunk(self, rows: list[Any]) -> None:
        m = self.mapping
        songs = [(r.id, r.source_record_key[len(self.prefix):], r.payload) for r in rows]
        self.seen_song_keys.update(k for _, k, _ in songs)

        # Recordings: one per song row.
        keys = [r.source_record_key for r in rows]
        existing = dict(self.conn.execute(
            select(entity_origin.c.natural_key, entity_origin.c.entity_id)
            .where(entity_origin.c.entity_type == "recording",
                   entity_origin.c.natural_key.in_(keys))).all())
        new_keys = [k for k in keys if k not in existing]
        existing.update(zip(new_keys, self._create(recording, "recording", new_keys),
                            strict=True))
        rec_of = {k: existing[r.source_record_key] for r, (_, k, _) in zip(rows, songs,
                                                                           strict=True)}

        # Persons and albums: create the missing ones first.
        persons: dict[str, str] = {}
        albums: dict[str, str] = {}
        credits: dict[str, dict[str, list[str]]] = {}
        album_of: dict[str, str] = {}
        for _, song_key, p in songs:
            per_song: dict[str, list[str]] = {}
            for fld in CREDIT_FIELDS:
                col = m.columns.get(fld)
                names = list(dict.fromkeys(n for n in (clean(x) for x in (p.get(col) or []))
                                           if n)) if col else []
                if names:
                    per_song[fld] = names
                    persons.update((n, n) for n in names)
            credits[song_key] = per_song
            name = clean(p.get(m.columns.get("album", ""), ""))
            if name:
                year = p.get(m.columns.get("release_year", ""))
                natural = f"{name}|{year if year is not None else ''}"
                albums[natural] = name
                album_of[song_key] = natural
        self._named_entities(person, "person", persons)
        self._named_entities(album, "album", albums)

        links: set[tuple[str, int, int]] = set()
        for record_id, song_key, _ in songs:
            for names in credits[song_key].values():
                links.update(("person", self.origins[("person", n)], record_id) for n in names)
            if song_key in album_of:
                links.add(("album", self.origins[("album", album_of[song_key])], record_id))
        self._link_name_sources(links)

        # Attributes that already have a value are left alone.
        have = {(r[0], r[1]) for r in self.conn.execute(
            select(field_value.c.entity_id, field_value.c.field).distinct()
            .where(field_value.c.entity_type == "recording",
                   field_value.c.entity_id.in_(list(rec_of.values()))))}

        lyrics = {s: self._lyrics_records(s, [k for _, k, _ in songs])
                  for s in ("roman", "devanagari")}
        values: list[NewValue] = []
        for record_id, song_key, p in songs:
            rec = rec_of[song_key]
            for v in self._recording_values(rec, record_id, song_key, p, credits[song_key],
                                            album_of.get(song_key), lyrics):
                if (rec, v.field) in have:
                    self.report.already_present += 1
                else:
                    values.append(v)
        self._insert_values(values)

    def _recording_values(self, rec: int, record_id: int, song_key: str, p: dict[str, Any],
                          credits: dict[str, list[str]], album_key: str | None,
                          lyrics: dict[str, dict[str, Any]]) -> Iterator[NewValue]:
        m = self.mapping

        def value(fld: str, val: Any, **kw: Any) -> NewValue:
            kw.setdefault("sources", [record_id])
            return NewValue("recording", rec, fld, val, **kw)

        title = clean(p.get(m.columns.get("title_roman", "")))
        if title:
            script = script_name(title)
            checks = ([] if script == Script.ROMAN.value else
                      [("title_script", "fail", {"expected": "roman", "found": script})])
            yield value("title_roman", title, script=script, checks=checks, key_text=title)
        else:
            self.report.skip("title_roman_empty", song_key)

        title = clean(p.get(m.columns.get("title_devanagari", "")))
        if title:
            script = script_name(title)
            action = m.title_devanagari_rules[script]
            if action == "skip":
                self.report.skip(f"title_devanagari_{script}", song_key)
            else:
                checks = ([("title_script", "fail", {"expected": "devanagari", "found": script})]
                          if action == "propose_and_flag" else [])
                yield value("title_devanagari", title, script=script, checks=checks,
                            key_text=title)

        if album_key is not None:
            yield value("album", {"album_id": self.origins[("album", album_key)]})

        year = p.get(m.columns.get("release_year", ""))
        if isinstance(year, int) and YEAR_RANGE[0] <= year <= YEAR_RANGE[1]:
            yield value("release_year", year)
        elif year is not None:
            self.report.skip("release_year_out_of_range", song_key)

        for fld, names in credits.items():
            yield value(fld, {"persons": [self.origins[("person", n)] for n in names],
                              "order_status": "unspecified"})

        if m.categories_column:
            tags = list(dict.fromkeys(t for t in (clean(x) for x in
                                                  (p.get(m.categories_column) or [])) if t))
            if tags:
                yield value("categories", tags, checks=[("subjective", "not_checkable", {})])

        if m.provenance_column:
            links = [clean(x) for x in (p.get(m.provenance_column) or []) if clean(x)]
            if links:
                yield value("source_page", links[0] if len(links) == 1 else links)

        for script in ("roman", "devanagari"):
            yield from self._lyrics_value(value, script, song_key, p, lyrics[script])

    def _lyrics_value(self, value: Any, script: str, song_key: str, p: dict[str, Any],
                      files: dict[str, Any]) -> Iterator[NewValue]:
        fld = f"lyrics_{script}"
        db_column = self.mapping.lyrics_cross_check.get(script)
        db_text = p.get(db_column) if db_column else None
        db_has = bool(comparable_text(db_text))
        record = files.get(song_key)
        file_text = record.payload["text"] if record is not None else None

        if record is not None and comparable_text(file_text):
            checks = []
            if not record.payload.get("utf8_valid", True):
                checks.append(("utf8_valid", "fail", {"path": record.source_record_key}))
            if record.payload.get("nul_bytes"):
                checks.append(("nul_bytes", "fail", {"path": record.source_record_key,
                                                     "removed": record.payload["nul_bytes"]}))
            if db_column:
                if not db_has:
                    checks.append(("db_cross_check", "fail", {"reason": "missing_in_db"}))
                elif comparable_text(db_text) == comparable_text(file_text):
                    checks.append(("db_cross_check", "pass", {}))
                else:
                    checks.append(("db_cross_check", "fail", {
                        "reason": "differs",
                        "whitespace_only": " ".join(comparable_text(db_text).split())
                        == " ".join(comparable_text(file_text).split()),
                        "file_chars": len(file_text), "db_chars": len(db_text)}))
            yield value(fld, file_text, script=script_name(file_text), sources=[record.id],
                        checks=checks)
        elif db_has:
            yield value(fld, db_text, script=script_name(db_text),
                        checks=[("db_cross_check", "fail", {"reason": "missing_file"})])
        elif record is not None:
            self.report.skip(f"{fld}_empty_file", song_key)

    # -- the whole run ---------------------------------------------------------------------

    def run(self) -> SeedReport:
        # Streamed in chunks through a server-side cursor; the writes for each chunk run on
        # the same connection and transaction.
        result = self.conn.execute(
            select(source_record.c.id, source_record.c.source_record_key,
                   source_record.c.payload)
            .where(source_record.c.snapshot_id == self.pg_snapshot,
                   source_record.c.source_record_key.startswith(self.prefix, autoescape=True))
            .order_by(source_record.c.source_record_key),
            execution_options={"stream_results": True, "yield_per": CHUNK})
        for batch in result.partitions(CHUNK):
            self.seed_chunk(list(batch))
        for script, snapshot in self.lyrics_snapshots.items():
            payload_keys = self.conn.execute(
                select(source_record.c.payload["song_key"].astext)
                .where(source_record.c.snapshot_id == snapshot)).scalars()
            self.report.lyrics_orphans[script] = sum(
                1 for k in payload_keys if k not in self.seen_song_keys)
        return self.report


def seed(conn: Connection, mapping: Mapping, run_id: int) -> tuple[SeedReport, list[int]]:
    seeder = Seeder(conn, mapping, run_id)
    return seeder.run(), seeder.snapshot_ids

