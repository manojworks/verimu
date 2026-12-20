"""Source snapshots (design §4): one immutable copy of one source at one time."""

import base64
import datetime as dt
import decimal
import hashlib
import json
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, func, insert, select, update

from verimu.catalog.model.tables import (
    snapshot_freeze,
    source,
    source_record,
    source_snapshot,
)
from verimu.catalog.registry.sources import get_source

BATCH = 1000

FROZEN_BASELINE_SOURCES = ("source_postgresql", "lyrics_files_roman", "lyrics_files_devanagari")
"""The sources whose first complete snapshots form the frozen baseline (FR-60)."""


class SnapshotError(RuntimeError):
    """A snapshot operation was refused."""


def _json_default(value: Any) -> Any:
    if isinstance(value, dt.datetime | dt.date | dt.time):
        return value.isoformat()
    if isinstance(value, decimal.Decimal | uuid.UUID):
        return str(value)
    if isinstance(value, bytes | bytearray | memoryview):
        return {"base64": base64.b64encode(bytes(value)).decode("ascii")}
    raise TypeError(f"Cannot store {type(value).__name__} in a snapshot")


def canonical_json(value: Any) -> str:
    """Deterministic JSON: sorted keys, no extra spaces, Unicode kept as is."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                      default=_json_default)


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SnapshotSummary:
    id: int
    source: str
    record_count: int
    content_hash: str


def open_snapshot(conn: Connection, source_name: str, adapter_version: str,
                  run_id: int | None, taken_at: Any = None) -> int:
    """Open a snapshot. `taken_at` is given only when importing one taken elsewhere."""
    src = get_source(conn, source_name)
    values = {"source_id": src.id, "adapter_version": adapter_version, "run_id": run_id}
    if taken_at is not None:
        values["taken_at"] = taken_at
    return conn.execute(
        insert(source_snapshot)
        .values(**values)
        .returning(source_snapshot.c.id)
    ).scalar_one()


def snapshot_digest(records: Iterable[tuple[str, Any]]) -> str:
    """The hash `write_records` would give these records, without writing them."""
    digest = hashlib.sha256()
    for key, payload in records:
        digest.update(f"{key}\x1f{content_hash(canonical_json(payload))}\n".encode())
    return digest.hexdigest()


def write_records(conn: Connection, snapshot_id: int,
                  records: Iterable[tuple[str, Any]]) -> tuple[int, str]:
    """Store (key, payload) records in the order given. Returns the record count and the
    snapshot hash, which covers every key and record hash in that order."""
    snapshot_digest = hashlib.sha256()
    batch: list[dict[str, Any]] = []
    count = 0
    for key, payload in records:
        text = canonical_json(payload)
        record_hash = content_hash(text)
        snapshot_digest.update(f"{key}\x1f{record_hash}\n".encode())
        batch.append({"snapshot_id": snapshot_id, "source_record_key": key,
                      "payload": json.loads(text), "content_hash": record_hash})
        count += 1
        if len(batch) >= BATCH:
            conn.execute(insert(source_record), batch)
            batch = []
    if batch:
        conn.execute(insert(source_record), batch)
    return count, snapshot_digest.hexdigest()


def close_snapshot(conn: Connection, snapshot_id: int, record_count: int,
                   snapshot_hash: str) -> None:
    conn.execute(
        update(source_snapshot)
        .where(source_snapshot.c.id == snapshot_id)
        .values(record_count=record_count, content_hash=snapshot_hash, closed_at=func.now())
    )


def take_snapshot(conn: Connection, source_name: str, adapter_version: str, run_id: int | None,
                  records: Iterable[tuple[str, Any]], taken_at: Any = None) -> SnapshotSummary:
    """Open, fill and close one snapshot inside the caller's transaction."""
    snapshot_id = open_snapshot(conn, source_name, adapter_version, run_id, taken_at)
    count, digest = write_records(conn, snapshot_id, records)
    close_snapshot(conn, snapshot_id, count, digest)
    return SnapshotSummary(snapshot_id, source_name, count, digest)


def latest_closed(conn: Connection, source_name: str) -> SnapshotSummary | None:
    row = conn.execute(
        select(source_snapshot.c.id, source_snapshot.c.record_count,
               source_snapshot.c.content_hash)
        .join(source, source.c.id == source_snapshot.c.source_id)
        .where(source.c.name == source_name, source_snapshot.c.closed_at.is_not(None))
        .order_by(source_snapshot.c.id.desc())
        .limit(1)
    ).one_or_none()
    return None if row is None else SnapshotSummary(row.id, source_name, row.record_count,
                                                    row.content_hash)


def record_keys(conn: Connection, snapshot_id: int) -> set[str]:
    return set(conn.execute(
        select(source_record.c.source_record_key).where(source_record.c.snapshot_id == snapshot_id)
    ).scalars())


def frozen_snapshots(conn: Connection) -> list[SnapshotSummary]:
    rows = conn.execute(
        select(source_snapshot.c.id, source.c.name, source_snapshot.c.record_count,
               source_snapshot.c.content_hash)
        .join(snapshot_freeze, snapshot_freeze.c.snapshot_id == source_snapshot.c.id)
        .join(source, source.c.id == source_snapshot.c.source_id)
        .order_by(source_snapshot.c.id)
    )
    return [SnapshotSummary(r.id, r.name, r.record_count, r.content_hash) for r in rows]


def freeze_baseline(conn: Connection, run_id: int | None) -> list[SnapshotSummary]:
    """Freeze the latest closed snapshot of each baseline source (FR-60). Only once."""
    if frozen_snapshots(conn):
        raise SnapshotError("A frozen baseline already exists; it is never replaced.")
    chosen = []
    for name in FROZEN_BASELINE_SOURCES:
        snap = latest_closed(conn, name)
        if snap is None:
            raise SnapshotError(f"No complete snapshot of {name} yet: ingest it first.")
        chosen.append(snap)
    for snap in chosen:
        conn.execute(insert(snapshot_freeze).values(snapshot_id=snap.id, run_id=run_id))
    return chosen
