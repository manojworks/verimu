"""Pipeline stages for slice 3: ingest the source database and lyrics folders, and freeze.

Each stage records a pipeline run (history/runs.py). The snapshot itself is written in one
transaction, so a failed ingest leaves no partial snapshot behind.
"""

from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import Engine

from verimu.catalog.adapters import lyrics_files, pg_source
from verimu.catalog.adapters.pg_source import TableName
from verimu.catalog.history.runs import pipeline_run
from verimu.catalog.history.snapshots import (
    SnapshotSummary,
    freeze_baseline,
    latest_closed,
    record_keys,
    take_snapshot,
)
from verimu.catalog.seed import seed as seed_module
from verimu.catalog.seed.mapping import Mapping


class StageError(RuntimeError):
    """A stage was refused before it started."""


def load_mapping(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise StageError(f"No mapping file at {path}: run `verimu catalog survey pg` first.")
    mapping = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not mapping or not mapping.get("tables"):
        raise StageError(f"{path} lists no source tables.")
    return mapping


def ingest_pg(catalog: Engine, source: Engine, mapping: dict[str, Any]) -> SnapshotSummary:
    """Snapshot the mapped source tables (design §4, `pg_source`)."""
    tables = [TableName.parse(t) for t in mapping["tables"]]
    with pipeline_run(catalog, "ingest_pg") as run:
        src = pg_source.read_only_snapshot_connection(source)
        try:
            with catalog.begin() as conn:
                summary = take_snapshot(conn, pg_source.SOURCE_NAME, pg_source.ADAPTER_VERSION,
                                        run.id, pg_source.iter_records(src, tables))
        finally:
            src.rollback()
            src.close()
        run.snapshot_ids.append(summary.id)
        run.report.update({"tables": [str(t) for t in tables],
                           "records": summary.record_count})
    return summary


def song_keys(catalog: Engine, song_table: str) -> set[str] | None:
    """Primary keys of the song table in the latest source snapshot, or None if none yet."""
    with catalog.connect() as conn:
        snap = latest_closed(conn, pg_source.SOURCE_NAME)
        if snap is None:
            return None
        prefix = f"{TableName.parse(song_table)}:"
        return {k[len(prefix):] for k in record_keys(conn, snap.id) if k.startswith(prefix)}


def ingest_lyrics(catalog: Engine, script: str, folder: Path,
                  known_keys: set[str] | None) -> tuple[SnapshotSummary, dict[str, Any]]:
    """Snapshot one lyrics folder (design §4, `lyrics_files`)."""
    if script not in lyrics_files.SOURCE_NAMES:
        raise StageError(f"Unknown lyrics script {script!r}.")
    if not folder.is_dir():
        raise StageError(f"{folder} is not a folder.")
    source_name = lyrics_files.SOURCE_NAMES[script]
    report = lyrics_files.FolderReport()
    with pipeline_run(catalog, f"ingest_lyrics_{script}") as run:
        with catalog.begin() as conn:
            summary = take_snapshot(conn, source_name, lyrics_files.ADAPTER_VERSION, run.id,
                                    lyrics_files.scan_folder(folder, known_keys, report))
        run.snapshot_ids.append(summary.id)
        run.report.update(report.summary())
        run.report["orphan_check"] = known_keys is not None
    return summary, run.report


def freeze(catalog: Engine) -> list[SnapshotSummary]:
    """Freeze the baseline snapshots (FR-60). Refused if already frozen or incomplete."""
    with pipeline_run(catalog, "snapshot_freeze") as run:
        with catalog.begin() as conn:
            frozen = freeze_baseline(conn, run.id)
        run.snapshot_ids.extend(s.id for s in frozen)
        run.report["frozen"] = [{"source": s.source, "snapshot": s.id,
                                 "records": s.record_count} for s in frozen]
    return frozen


def seed(catalog: Engine, mapping: Mapping) -> dict[str, Any]:
    """Seed proposed values from the frozen snapshots (design §5.6), in one transaction."""
    with pipeline_run(catalog, "seed") as run:
        run.report["mapping_version"] = mapping.version
        with catalog.begin() as conn:
            report, snapshot_ids = seed_module.seed(conn, mapping, run.id)
        run.snapshot_ids.extend(snapshot_ids)
        run.report.update(report.as_dict())
    return run.report
