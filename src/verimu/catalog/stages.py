"""Pipeline stages for slice 3: ingest the source database and lyrics folders, and freeze.

Each stage records a pipeline run (history/runs.py). The snapshot itself is written in one
transaction, so a failed ingest leaves no partial snapshot behind.
"""

from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import Engine, insert, select

from verimu.catalog.adapters import lyrics_files, pg_source, youtube_views
from verimu.catalog.adapters.pg_source import TableName
from verimu.catalog.history.runs import pipeline_run
from verimu.catalog.history.snapshots import (
    SnapshotSummary,
    freeze_baseline,
    latest_closed,
    record_keys,
    take_snapshot,
)
from verimu.catalog.model.tables import pipeline_run as run_table
from verimu.catalog.model.tables import review_item
from verimu.catalog.popularity import trial
from verimu.catalog.registry.sources import RegistryError, get_source
from verimu.catalog.review.view import current_value, names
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


def ingest_views(catalog: Engine, fetch: youtube_views.Fetch, video_column: str = "video_url",
                 progress=None) -> tuple[SnapshotSummary, dict[str, Any]]:
    """Snapshot the view counts of the videos linked in the frozen source snapshot
    (design §14.1, `youtube_views`). The API is called before the snapshot transaction."""
    with pipeline_run(catalog, "ingest_views") as run:
        with catalog.connect() as conn:
            try:
                links, unparsed = trial.video_links(conn, video_column)
                get_source(conn, youtube_views.SOURCE_NAME)  # before spending API quota
            except (trial.TrialError, RegistryError) as e:
                raise StageError(str(e)) from None
        ids = set(links.values())
        records = list(youtube_views.fetch_records(ids, fetch, progress=progress))
        with catalog.begin() as conn:
            summary = take_snapshot(conn, youtube_views.SOURCE_NAME,
                                    youtube_views.ADAPTER_VERSION, run.id, records)
        run.snapshot_ids.append(summary.id)
        available = [p for _, p in records if p["available"]]
        run.report.update({
            "video_column": video_column, "linked_recordings": len(links),
            "unparsed_links": unparsed, "videos": len(ids), "available": len(available),
            "unavailable": len(ids) - len(available),
            "api_requests": -(-len(ids) // youtube_views.BATCH)})
    return summary, run.report


def _load(catalog: Engine, video_column: str) -> trial.Loaded:
    with catalog.connect() as conn:
        try:
            return trial.load(conn, video_column)
        except trial.TrialError as e:
            raise StageError(str(e)) from None


SAMPLE_STAGE = "view_search_sample"


def latest_sample(conn) -> list[dict[str, Any]] | None:
    """The songs of the upload-search sample (D-1 §6), or None if none was drawn."""
    report = conn.execute(
        select(run_table.c.report).where(run_table.c.stage == SAMPLE_STAGE,
                                         run_table.c.status == "succeeded")
        .order_by(run_table.c.id.desc()).limit(1)).scalar_one_or_none()
    return None if report is None else report["songs"]


def segment_trial(catalog: Engine, out_dir: Path, video_column: str = "video_url"
                  ) -> dict[str, Any]:
    """Trial cut, part 1 (views). Writes nothing to the catalog but its run record."""
    with pipeline_run(catalog, "segment_trial") as run:
        data = _load(catalog, video_column)
        with catalog.connect() as conn:
            sample = latest_sample(conn)
        run.snapshot_ids.append(data.views_snapshot)
        run.report.update(trial.run_trial(data, out_dir, sample))
        run.report["output"] = str(out_dir)
    return run.report


def views_sample(catalog: Engine, size: int, seed: int, video_column: str = "video_url"
                 ) -> list[dict[str, Any]]:
    """Draw the sample of pre-1990 songs whose other uploads are searched (D-1 §6). Once."""
    with catalog.connect() as conn:
        if latest_sample(conn) is not None:
            raise StageError("An upload-search sample already exists; it is not redrawn.")
    with pipeline_run(catalog, SAMPLE_STAGE) as run:
        data = _load(catalog, video_column)
        sample = trial.draw_sample(trial.compute(data), size, seed)
        run.snapshot_ids.append(data.views_snapshot)
        run.report.update({"seed": seed, "size": size, "decades": list(trial.PRE_1990),
                           "rule": "pre-1990 songs under 1,000,000 linked views, "
                                   "proportional to each decade", "songs": sample})
    return sample


def _round_robin(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Interleave the decades, so a day's partial batch covers all of them."""
    by: dict[str, list[dict[str, Any]]] = {}
    for e in entries:
        by.setdefault(e["decade"], []).append(e)
    out: list[dict[str, Any]] = []
    while any(by.values()):
        for d in sorted(by):
            if by[d]:
                out.append(by[d].pop(0))
    return out


def search_query(conn, recording_id: int) -> str:
    """Song title and film or album name, as a listener would search."""
    title = current_value(conn, "recording", recording_id, "title_roman")
    album_value = current_value(conn, "recording", recording_id, "album")
    album_name = ""
    if album_value is not None and isinstance(album_value.value, dict):
        album_name = names(conn, "album", [album_value.value["album_id"]]).get(
            album_value.value["album_id"], "")
    return " ".join(str(x) for x in (title.value if title else "", album_name) if x).strip()


def views_search(catalog: Engine, search: youtube_views.Search, fetch: youtube_views.Fetch,
                 limit: int) -> dict[str, Any]:
    """Search other uploads for up to `limit` sampled songs not yet searched, and snapshot
    them with their view counts. Stops cleanly when the day's quota runs out."""
    with catalog.connect() as conn:
        sample = latest_sample(conn)
        if sample is None:
            raise StageError("No upload-search sample: run `verimu catalog views sample`.")
        done = set(trial.searches(conn))
        todo = _round_robin([e for e in sample if e["recording"] not in done])[:limit]
        queries = {e["recording"]: search_query(conn, e["recording"]) for e in todo}
    with pipeline_run(catalog, "view_search") as run:
        records, stopped = [], False
        for e in todo:
            rid = e["recording"]
            try:
                ids = search(queries[rid])
                results = [p for _, p in youtube_views.fetch_records(ids, fetch, workers=1)]
            except youtube_views.QuotaExceeded:
                stopped = True
                break
            records.append((f"recording:{rid}", {"query": queries[rid], "results": results}))
        if records:
            with catalog.begin() as conn:
                summary = take_snapshot(conn, youtube_views.SEARCH_SOURCE,
                                        youtube_views.SEARCH_ADAPTER_VERSION, run.id, records)
            run.snapshot_ids.append(summary.id)
        run.report.update({
            "searched": len(records), "stopped_by_quota": stopped,
            "remaining": len(sample) - len(done) - len(records),
            "quota_units": len(records) * (youtube_views.SEARCH_COST + 1)})
    return run.report


def views_checks(catalog: Engine, count: int, video_column: str = "video_url") -> int:
    """Create upload-count check items (band 5) for searched sample songs from the 1950s to
    the 1980s, spread evenly over those decades. Songs already checked are skipped."""
    with catalog.connect() as conn:
        sample = latest_sample(conn) or []
        searched = set(trial.searches(conn))
        have = set(conn.execute(
            select(review_item.c.target["entity_id"].astext)
            .where(review_item.c.kind == "view_check")).scalars())
    by_decade: dict[str, list[dict]] = {d: [] for d in trial.CHECK_DECADES}
    for e in sample:
        if (e["decade"] in by_decade and e["recording"] in searched
                and str(e["recording"]) not in have):
            by_decade[e["decade"]].append(e)
    chosen: list[dict] = []
    while len(chosen) < count and any(by_decade.values()):
        for d in trial.CHECK_DECADES:
            if by_decade[d] and len(chosen) < count:
                chosen.append(by_decade[d].pop(0))
    if not chosen:
        return 0
    with pipeline_run(catalog, "view_checks") as run:
        data = _load(catalog, video_column)
        c = trial.compute(data)
        with catalog.begin() as conn:
            for e in chosen:
                uploads = trial.uploads_of(c, data, e["song"])
                conn.execute(insert(review_item).values(
                    kind="view_check", band=5, created_by_run=run.id, is_core=False,
                    target={"entity_type": "recording", "entity_id": e["recording"],
                            "check": "views", "song": e["song"], "decade": e["decade"],
                            "automated": {"views": sum(u["views"] for u in uploads),
                                          "uploads": uploads[:30]}}))
        run.report["created"] = len(chosen)
    return len(chosen)
