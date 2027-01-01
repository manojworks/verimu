"""Pipeline stages for slice 3: ingest the source database and lyrics folders, and freeze.

Each stage records a pipeline run (history/runs.py). The snapshot itself is written in one
transaction, so a failed ingest leaves no partial snapshot behind.
"""

import random
from collections import Counter
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import Engine, insert, select

from verimu.catalog import transfer
from verimu.catalog.adapters import lyrics_files, pg_source, popularity_lists, youtube_views
from verimu.catalog.adapters.pg_source import TableName
from verimu.catalog.grade import stage as grade_stage
from verimu.catalog.history.runs import pipeline_run
from verimu.catalog.history.snapshots import (
    SnapshotSummary,
    freeze_baseline,
    frozen_snapshots,
    latest_closed,
    record_keys,
    snapshot_digest,
    take_snapshot,
)
from verimu.catalog.model.tables import (
    baseline_label,
    baseline_member,
    baseline_sample,
    entity_origin,
    field_value,
    field_value_check,
    field_value_source,
    focus_member,
    focus_set,
    popularity,
    popularity_match,
    review_item,
    source_record,
)
from verimu.catalog.model.tables import pipeline_run as run_table
from verimu.catalog.normalize import categories as category_list
from verimu.catalog.popularity import focus, lists, lists_trial, trial
from verimu.catalog.publish import sync as publish_sync
from verimu.catalog.registry.parameters import current_parameter_set
from verimu.catalog.registry.sources import RegistryError, get_source
from verimu.catalog.review import label_apply, namelink, people, songs, view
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
    """The songs of the upload-search sample (D-1 §6), drawn here or imported from the
    trial (slice 7), or None."""
    return transfer.latest_sample(conn)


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
        with catalog.connect() as conn:
            snaps = lists.latest_list_snapshots(conn)
            if snaps:
                param_id, values = current_parameter_set(conn)
                try:
                    rule = lists.Rule.from_parameters(param_id, values)
                except ValueError as e:
                    raise StageError(str(e)) from None
                if lists.LIST_THRESHOLD not in values:
                    raise StageError(f"Parameter set {param_id} has no "
                                     f"{lists.LIST_THRESHOLD}: run `verimu catalog db upgrade`.")
                entries, payloads = lists.entries_and_payloads(conn, snaps)
                credit_keys = lists.recording_credit_keys(conn, sorted(r.id for r in data.recs))
        if snaps:
            c = trial.compute(data)
            cat = lists.Catalog(c.recs, data.album_names, c.grouping.song_of, c.originals,
                                credit_keys)
            outcomes = lists.match_all(entries, cat, float(values["P-05"]),
                                       float(values[lists.LIST_THRESHOLD]))
            run.snapshot_ids.extend(s.id for s in snaps)
            run.report["lists"] = lists_trial.run_lists_trial(
                data, c, entries, payloads, outcomes, rule, values.get("P-11"), out_dir)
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


def views_sample_extend(catalog: Engine, seed: int,
                        per_decade: int = trial.EXTEND_PER_DECADE,
                        decades: tuple[str, ...] = trial.EXTEND_DECADES,
                        video_column: str = "video_url") -> list[dict[str, Any]]:
    """Extend the upload-search sample to `per_decade` songs in each of `decades` (D-1 §6a
    add-on, product owner 2026-12-20). The existing songs stay; the added ones are drawn with
    `seed`. Returns the added songs; when every decade is full, nothing is written."""
    with catalog.connect() as conn:
        found = transfer.latest_sample_run(conn)
    if found is None:
        raise StageError("No upload-search sample yet: draw it with `views sample` first.")
    prev_run, existing = found
    data = _load(catalog, video_column)
    added = trial.extend_sample(trial.compute(data), existing, per_decade, seed, decades)
    if not added:
        return []
    with pipeline_run(catalog, SAMPLE_STAGE) as run:
        run.snapshot_ids.append(data.views_snapshot)
        songs = existing + added
        run.report.update({
            "seed": seed, "size": len(songs),
            "decades": sorted({e["decade"] for e in songs}),
            "rule": f"extended to {per_decade} songs per decade, {decades[0]} to "
                    f"{decades[-1]}, from songs under 1,000,000 linked views (D-1 §6a)",
            "extends": {"run": prev_run, "size": len(existing)},
            "per_decade": per_decade, "added": len(added), "songs": songs})
    return added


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
    aid = view.album_id(album_value.value) if album_value is not None else None
    if aid is not None:
        album_name = names(conn, "album", [aid]).get(aid, "")
    return " ".join(str(x) for x in (title.value if title else "", album_name) if x).strip()


def views_search(catalog: Engine, search: youtube_views.Search, fetch: youtube_views.Fetch,
                 limit: int) -> dict[str, Any]:
    """Search other uploads for up to `limit` sampled songs not yet searched, and snapshot
    them with their view counts. Stops cleanly when the day's quota runs out. Once the whole
    sample is searched it records nothing (rule 10), so the daily timer can keep running."""
    with catalog.connect() as conn:
        sample = latest_sample(conn)
        if sample is None:
            raise StageError("No upload-search sample: run `verimu catalog views sample`.")
        done = set(trial.searches(conn))
        todo = _round_robin([e for e in sample if e["recording"] not in done])[:limit]
        queries = {e["recording"]: search_query(conn, e["recording"]) for e in todo}
    if not todo:
        return {"searched": 0, "stopped_by_quota": False,
                "remaining": len(sample) - len(done), "quota_units": 0}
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
                song = c.grouping.song_of[e["recording"]]
                uploads = trial.uploads_of(c, data, song)
                conn.execute(insert(review_item).values(
                    kind="view_check", band=5, created_by_run=run.id, is_core=False,
                    target={"entity_type": "recording", "entity_id": e["recording"],
                            "check": "views", "song": song, "decade": e["decade"],
                            "automated": {"views": sum(u["views"] for u in uploads),
                                          "uploads": uploads[:30]}}))
        run.report["created"] = len(chosen)
    return len(chosen)


# --- Popularity lists and segments (design §14.1, slice 6a) -------------------------------


def ingest_lists(catalog: Engine, path: Path) -> dict[str, Any]:
    """Snapshot each list in a list file (design §14.1 step 2). A list whose entries are
    unchanged since its latest snapshot gets no new snapshot."""
    if not path.is_file():
        raise StageError(f"{path} is not a file.")
    parsed = popularity_lists.read_file(path)
    if parsed.refusals:
        more = len(parsed.refusals) - 20
        raise StageError(f"{path.name} refused:\n" + "\n".join(parsed.refusals[:20])
                         + (f"\n... and {more} more." if more > 0 else ""))
    if not parsed.lists:
        raise StageError(f"{path.name} has no entries.")
    with catalog.connect() as conn:
        unknown = sorted(set(parsed.lists) - set(lists.list_sources(conn)))
        if unknown:
            raise StageError(
                f"Not a registered popularity list: {', '.join(unknown)}. Register it with "
                "`verimu catalog source add` and usage notes starting "
                f"'{popularity_lists.POPULARITY_ONLY}'.")
        latest = {n: latest_closed(conn, n) for n in parsed.lists}
    with pipeline_run(catalog, "ingest_lists") as run:
        per: dict[str, dict[str, Any]] = {}
        with catalog.begin() as conn:
            for name in sorted(parsed.lists):
                records = parsed.lists[name]
                row = {"entries": len(records),
                       "bad_rows": sum(1 for _, p in records if p["problems"])}
                prev = latest[name]
                if prev is not None and prev.content_hash == snapshot_digest(records):
                    per[name] = {**row, "snapshot": prev.id, "unchanged": True}
                    continue
                snap = take_snapshot(conn, name, popularity_lists.ADAPTER_VERSION, run.id,
                                     records)
                run.snapshot_ids.append(snap.id)
                per[name] = {**row, "snapshot": snap.id, "unchanged": False}
        run.report.update({"file": path.name, "lists": per, "bad_rows": parsed.bad_rows})
    return run.report


def _list_inputs(catalog: Engine, require_views: bool, video_column: str = "video_url"):
    with catalog.connect() as conn:
        snaps = lists.latest_list_snapshots(conn)
        if not snaps:
            raise StageError("No list snapshots yet: run `verimu catalog ingest lists` first.")
        try:
            data = trial.load(conn, video_column, require_views=require_views)
        except trial.TrialError as e:
            raise StageError(str(e)) from None
        param_id, values = current_parameter_set(conn)
        if lists.LIST_THRESHOLD not in values:
            raise StageError(f"Parameter set {param_id} has no {lists.LIST_THRESHOLD} "
                             "(list-match threshold): run `verimu catalog db upgrade`.")
        entries = lists.entries(conn, snaps)
        credit_keys = lists.recording_credit_keys(conn, sorted(r.id for r in data.recs))
    c = trial.compute(data)
    cat = lists.Catalog(c.recs, data.album_names, c.grouping.song_of, c.originals, credit_keys)
    return snaps, data, c, cat, param_id, values, entries


def _outcome_rows(outcomes: list[lists.Outcome], status: str) -> list[dict[str, Any]]:
    return [{"entry": o.entry.record_id, "list": o.entry.list, "key": o.entry.key,
             "candidates": [[r, s] for r, s in o.candidates]}
            for o in outcomes if o.status == status]


DRY_RUN_SAMPLE = 50
"""New matches shown for the spot check of a dry run (slice 8b, slice 11a)."""
DRY_RUN_SEED = 11
"""The dry run's sample seed, so the same inputs show the same sample (rule 10)."""
DRY_RUN_LOWEST = 20
"""The new matches with the lowest scores, shown as well: the likeliest to be wrong."""
"""The dry run's sample seed, so the same inputs show the same sample (rule 10)."""


def lists_match(catalog: Engine, dry_run: bool = False) -> dict[str, Any]:
    """Match the entries of each list's latest snapshot to recordings (design §14.1 step 3)
    and store the clear matches in `popularity_match`. Ambiguous and weaker entries count
    for no song; their review items come after the focus draw (spec FR-06).

    A dry run writes nothing, not even a run: it reports what would be stored, with a
    sample of the new matches for a spot check before the product owner agrees."""
    snaps, data, c, cat, _, values, entries = _list_inputs(catalog, require_views=False)
    threshold = float(values["P-05"])
    list_threshold = float(values[lists.LIST_THRESHOLD])
    outcomes = lists.match_all(entries, cat, threshold, list_threshold)
    with catalog.connect() as conn:
        have = lists.matched_entry_ids(conn, [e.record_id for e in entries])
    new = [o for o in outcomes if o.status == "matched" and o.entry.record_id not in have]
    if dry_run:
        return _lists_dry_run(catalog, data, cat, outcomes, new, threshold, list_threshold)
    with pipeline_run(catalog, "lists_match") as run:
        run.snapshot_ids.extend(s.id for s in snaps)
        if new:
            # A version family counts for each of its songs: one row per recording.
            with catalog.begin() as conn:
                conn.execute(insert(popularity_match), [
                    {"list_entry_record_id": o.entry.record_id, "recording_id": rid,
                     "score": o.score, "run_id": run.id} for o in new for rid in o.recordings])
        run.report.update({
            "matcher": lists.MATCHER_VERSION, "threshold": threshold,
            "list_threshold": list_threshold,
            "candidate_similarity": lists.CANDIDATE,
            "per_list": lists.outcome_counts(outcomes), "new_matches": len(new),
            "ambiguous": _outcome_rows(outcomes, "ambiguous"),
            "weak": _outcome_rows(outcomes, "weak"),
            "unmatched": [o.entry.record_id for o in outcomes if o.status == "unmatched"]})
    return run.report


def _distinct(o: lists.Outcome) -> tuple[str, str, str]:
    """A distinct list entry: its list, title key and film key (one per song the list
    names, however often it was played)."""
    return (o.entry.list, lists.key_of(o.entry.title), lists.key_of(o.entry.film))


def _lists_dry_run(catalog: Engine, data, cat: lists.Catalog, outcomes: list[lists.Outcome],
                   new: list[lists.Outcome], threshold: float, list_threshold: float
                   ) -> dict[str, Any]:
    by_key: dict[tuple[str, str, str], list[lists.Outcome]] = {}
    for o in new:
        by_key.setdefault(_distinct(o), []).append(o)
    keys = sorted(by_key)
    picked = sorted(random.Random(DRY_RUN_SEED).sample(keys, min(DRY_RUN_SAMPLE, len(keys))))
    lowest = sorted(keys, key=lambda k: (by_key[k][0].score, k))[:DRY_RUN_LOWEST]
    rids = sorted({r for k in {*picked, *lowest} for r in by_key[k][0].recordings})
    with catalog.connect() as conn:
        titles = {r.entity_id: r.value for r in trial._current(conn, "title_roman", rids)}

    def shown(k: tuple[str, str, str]) -> dict[str, Any]:
        o = by_key[k][0]
        return {"list": o.entry.list, "title": o.entry.title, "film": o.entry.film,
                "year": o.entry.year, "plays": len(by_key[k]), "rule": o.rule,
                "score": o.score,
                "songs": [{"recording": r, "title": titles.get(r),
                           "album": data.album_names.get(cat.recs[r].album_id),
                           "year": cat.recs[r].year} for r in o.recordings]}

    sample = [shown(k) for k in picked]
    open_keys: dict[str, dict[str, set]] = {}
    placed = {_distinct(o) for o in outcomes if o.status == "matched"}
    for o in outcomes:
        k = _distinct(o)
        if o.status in ("ambiguous", "weak", "unmatched") and k not in placed:
            per = open_keys.setdefault(o.entry.list, {"ambiguous": set(), "weak": set(),
                                                      "unmatched": set()})
            per[o.status].add(k)
    return {
        "dry_run": True, "matcher": lists.MATCHER_VERSION, "threshold": threshold,
        "list_threshold": list_threshold, "weak_candidate": lists.WEAK_CANDIDATE,
        "per_list": lists.outcome_counts(outcomes), "new_matches": len(new),
        "new_distinct": len(keys),
        "new_by_rule": dict(sorted(Counter(o.rule for o in new).items())),
        "new_by_list": dict(sorted(Counter(o.entry.list for o in new).items())),
        "open_distinct": {n: {s: len(v) for s, v in per.items()}
                          for n, per in sorted(open_keys.items())},
        "sample_seed": DRY_RUN_SEED, "sample": sample, "lowest": [shown(k) for k in lowest]}


def _segment_inputs(conn, param_id: int, snaps, newest_match: int, views_snapshot: int | None
                    ) -> dict[str, Any]:
    # Searches are not an input: searched uploads count for no song (D-1 §6a, option 1).
    return {"parameter_set": param_id, "frozen": [s.id for s in frozen_snapshots(conn)],
            "views": views_snapshot,
            "lists": sorted(s.id for s in snaps), "newest_match": newest_match,
            "method": SEGMENT_METHOD}


# segment-2: searched uploads count for no song (D-1 §6a, option 1, 2026-12-20).
SEGMENT_METHOD = "segment-2"


def last_segment_run(conn) -> tuple[int, dict[str, Any]] | None:
    row = conn.execute(
        select(run_table.c.id, run_table.c.report)
        .where(run_table.c.stage == "segment", run_table.c.status == "succeeded")
        .order_by(run_table.c.id.desc()).limit(1)).one_or_none()
    return None if row is None else (row.id, row.report)


def segment(catalog: Engine, video_column: str = "video_url") -> dict[str, Any]:
    """Write every recording's popularity segment (design §14.1 step 5) as one run of
    `popularity` rows. Nothing is written when the inputs are those of the last run."""
    with catalog.connect() as conn:
        param_id, values = current_parameter_set(conn)
        try:
            rule = lists.Rule.from_parameters(param_id, values)
        except ValueError as e:
            raise StageError(str(e)) from None
        snaps = lists.latest_list_snapshots(conn)
        matched, newest = lists.stored_matches(conn, snaps)
        try:
            data = trial.load(conn, video_column)
        except trial.TrialError as e:
            raise StageError(str(e)) from None
        inputs = _segment_inputs(conn, param_id, snaps, newest, data.views_snapshot)
        last = last_segment_run(conn)
    if last is not None and last[1].get("inputs") == inputs:
        return {"unchanged": True, "same_as_run": last[0], **last[1]}
    c = trial.compute(data)
    segs = lists.segments(list(c.members), c.views,
                          lists.song_lists(c.grouping.song_of, matched), rule)
    with pipeline_run(catalog, "segment") as run:
        run.snapshot_ids.extend(sorted({*inputs["frozen"], *inputs["lists"],
                                        *([data.views_snapshot] if data.views_snapshot else [])}))
        rows = []
        for rid in sorted(c.recs):
            song = c.grouping.song_of[rid]
            sg = segs[song]
            rows.append({"run_id": run.id, "recording_id": rid, "song_id": song,
                         "is_original": c.originals[song] == rid,
                         "decade": trial.song_decade(c, song), "views": sg.views,
                         "list_score": sg.list_score, "lists": list(sg.lists),
                         "popular_by_views": sg.by_views, "popular_by_lists": sg.by_lists,
                         "segment": sg.segment})
        with catalog.begin() as conn:
            for i in range(0, len(rows), 5000):
                conn.execute(insert(popularity), rows[i:i + 5000])
        run.report.update({"inputs": inputs, "rule": {"views": rule.views, "lists": rule.lists},
                           **lists_trial.segment_summary(c, segs, values.get("P-11"))})
    return run.report


# --- Focus set and baseline draw (design §14.2, §14; slice 6b) ----------------------------

FOCUS_METHOD = "focus-1"
BASELINE_METHOD = "baseline-1"


def _segment_rows(conn, run_id: int, recordings: set[int] | None = None):
    q = select(popularity.c.recording_id, popularity.c.segment, popularity.c.decade,
               popularity.c.is_original).where(popularity.c.run_id == run_id)
    return [r for r in conn.execute(q.order_by(popularity.c.recording_id))
            if recordings is None or r.recording_id in recordings]


def _focus_candidates(conn, run_id: int) -> list[focus.Candidate]:
    """Originals of the segment run, remix recordings excluded (design §14.2 step 1), and
    records a curator decided are not songs (product owner, 2026-12-25)."""
    remixes = trial.remix_recordings(conn)
    not_songs = view.not_songs(conn)
    return [focus.Candidate(r.recording_id, r.segment, r.decade)
            for r in _segment_rows(conn, run_id)
            if r.is_original and r.recording_id not in remixes
            and r.recording_id not in not_songs]


def latest_focus_set(conn):
    return conn.execute(select(focus_set).order_by(focus_set.c.version.desc()).limit(1)
                        ).one_or_none()


def focus_members(conn, focus_set_id: int) -> dict[int, str]:
    return dict(conn.execute(select(focus_member.c.recording_id, focus_member.c.reason)
                             .where(focus_member.c.focus_set_id == focus_set_id)
                             .order_by(focus_member.c.recording_id)).all())


def _run_snapshots(conn, run_id: int) -> list[int]:
    return list(conn.execute(select(run_table.c.snapshot_ids)
                             .where(run_table.c.id == run_id)).scalar_one())


def _write_focus(conn, run_id: int, version: int, rules: dict[str, Any], seed: int,
                 param_id: int, reason: str, members: dict[int, str]) -> int:
    set_id = conn.execute(insert(focus_set).values(
        version=version, rules=rules, seed=seed, parameter_set_id=param_id, reason=reason,
        run_id=run_id).returning(focus_set.c.id)).scalar_one()
    rows = [{"focus_set_id": set_id, "recording_id": r, "reason": why}
            for r, why in sorted(members.items())]
    for i in range(0, len(rows), 5000):
        conn.execute(insert(focus_member), rows[i:i + 5000])
    return set_id


def focus_draw(catalog: Engine, seed: int, approval: str) -> dict[str, Any]:
    """Draw focus set version 1 (design §14.2) from the latest segment run. `approval`
    records the product owner's approval of the trial cut, which releases the segments."""
    if not approval.strip():
        raise StageError("Give the product owner's approval of the trial cut "
                         "(for example \"product owner, 2027-01-10\").")
    with catalog.connect() as conn:
        existing = latest_focus_set(conn)
        if existing is not None:
            raise StageError(f"Focus set version {existing.version} exists; it is never "
                             "redrawn. Use `verimu catalog focus grow` to add to it.")
        last = last_segment_run(conn)
        if last is None:
            raise StageError("No segments yet: run `verimu catalog segment` first.")
        param_id, values = current_parameter_set(conn)
        size = values.get("P-11")
        if not isinstance(size, int):
            raise StageError(f"Parameter set {param_id} has no focus-set size P-11.")
        candidates = _focus_candidates(conn, last[0])
        snapshots = _run_snapshots(conn, last[0])
    try:
        drawn = focus.draw_focus(candidates, size, seed)
    except focus.DrawError as e:
        raise StageError(str(e)) from None
    rules = {"method": FOCUS_METHOD, "segment_run": last[0], "P-11": size,
             "candidates": "originals of the segment run; remix recordings excluded",
             "long_tail": "seeded draw stratified by decade, proportional to the long-tail "
                          "candidates; no year is its own stratum",
             "candidate_count": len(candidates), "popular": drawn.popular,
             "drawn": drawn.drawn, "quotas": drawn.quotas, "approval": approval.strip()}
    with pipeline_run(catalog, "focus_draw") as run:
        run.snapshot_ids.extend(snapshots)
        with catalog.begin() as conn:
            set_id = _write_focus(conn, run.id, 1, rules, seed, param_id, "initial draw",
                                  drawn.members)
        run.report.update({"focus_set": set_id, "version": 1, "seed": seed, **rules,
                           "members": len(drawn.members)})
    return run.report


def focus_grow(catalog: Engine, reason: str) -> dict[str, Any]:
    """A new focus-set version: every member kept, newly popular originals of the latest
    segment run added (spec FR-06). Nothing is written when there is nothing to add."""
    if not reason.strip():
        raise StageError("Give the reason for the new version (for example, the list added).")
    with catalog.connect() as conn:
        prev = latest_focus_set(conn)
        if prev is None:
            raise StageError("No focus set yet: run `verimu catalog focus draw` first.")
        last = last_segment_run(conn)
        param_id, _ = current_parameter_set(conn)
        before = focus_members(conn, prev.id)
        not_songs = frozenset(view.not_songs(conn, list(before)))
        members = focus.grow(before, _focus_candidates(conn, last[0]), not_songs)
        snapshots = _run_snapshots(conn, last[0])
    added = len(set(members) - set(before))
    removed = len(set(before) - set(members))
    if not added and not removed:
        return {"unchanged": True, "version": prev.version, "members": len(before)}
    rules = {**prev.rules, "segment_run": last[0], "previous_version": prev.version,
             "added": added, "removed_not_songs": removed}
    with pipeline_run(catalog, "focus_grow") as run:
        run.snapshot_ids.extend(snapshots)
        with catalog.begin() as conn:
            set_id = _write_focus(conn, run.id, prev.version + 1, rules, prev.seed, param_id,
                                  reason.strip(), members)
        run.report.update({"focus_set": set_id, "version": prev.version + 1,
                           "reason": reason.strip(), "added": added,
                           "removed_not_songs": removed, "members": len(members)})
    return run.report


def _frozen_records(conn, recordings: list[int]) -> dict[int, int]:
    """Recording -> its record in the frozen source snapshot."""
    frozen = {s.source: s.id for s in frozen_snapshots(conn)}
    snap = frozen.get(pg_source.SOURCE_NAME)
    if snap is None:
        raise StageError("No frozen snapshot: the baseline is drawn after the freeze (FR-60).")
    out: dict[int, int] = {}
    for i in range(0, len(recordings), 5000):
        out.update(conn.execute(
            select(entity_origin.c.entity_id, source_record.c.id)
            .join(source_record, source_record.c.source_record_key == entity_origin.c.natural_key)
            .where(entity_origin.c.entity_type == "recording",
                   entity_origin.c.entity_id.in_(recordings[i:i + 5000]),
                   source_record.c.snapshot_id == snap)).all())
    return out


def baseline_draw(catalog: Engine, seed: int) -> dict[str, Any]:
    """Draw the initial baseline sample (P-10) from the latest focus set, with one band-3
    review item per record (design §14, baseline workflow; spec FR-60, FR-61)."""
    with catalog.connect() as conn:
        if conn.execute(select(baseline_sample.c.id)
                        .where(baseline_sample.c.kind == "initial")).first():
            raise StageError("The initial baseline sample exists; it is never redrawn.")
        fs = latest_focus_set(conn)
        if fs is None:
            raise StageError("No focus set yet: run `verimu catalog focus draw` first.")
        last = last_segment_run(conn)
        param_id, values = current_parameter_set(conn)
        p10 = values["P-10"]
        members = set(focus_members(conn, fs.id))
        candidates = [focus.Candidate(r.recording_id, r.segment, r.decade)
                      for r in _segment_rows(conn, last[0], members)]
        snapshots = _run_snapshots(conn, last[0])
    try:
        chosen = focus.draw_baseline(candidates, {"popular": p10["popular"],
                                                  "long_tail": p10["long_tail"]}, seed)
    except focus.DrawError as e:
        raise StageError(str(e)) from None
    with pipeline_run(catalog, "baseline_draw") as run:
        run.snapshot_ids.extend(snapshots)
        with catalog.begin() as conn:
            records = _frozen_records(conn, [c.recording for c in chosen])
            missing = [c.recording for c in chosen if c.recording not in records]
            if missing:
                raise StageError(f"{len(missing)} drawn recordings have no frozen source "
                                 f"record, e.g. {missing[:5]}.")
            sample_id = conn.execute(insert(baseline_sample).values(
                kind="initial", seed=seed, parameter_set_id=param_id, run_id=run.id)
                .returning(baseline_sample.c.id)).scalar_one()
            for c in chosen:
                item_id = conn.execute(insert(review_item).values(
                    kind="baseline", band=3, is_core=True, records_affected=1,
                    segment=c.segment, created_by_run=run.id,
                    target={"entity_type": "recording", "entity_id": c.recording,
                            "sample_id": sample_id, "segment": c.segment,
                            "decade": c.decade}).returning(review_item.c.id)).scalar_one()
                conn.execute(insert(baseline_member).values(
                    sample_id=sample_id, recording_id=c.recording,
                    source_record_id=records[c.recording], segment=c.segment,
                    decade=focus.decade_number(c.decade), review_item_id=item_id))
        per: dict[str, dict[str, int]] = {}
        for c in chosen:
            per.setdefault(c.segment, {}).setdefault(c.decade, 0)
            per[c.segment][c.decade] += 1
        run.report.update({"method": BASELINE_METHOD, "sample": sample_id, "seed": seed,
                           "focus_set": fs.id, "focus_version": fs.version,
                           "segment_run": last[0], "records": len(chosen),
                           "per_segment_decade": {k: dict(sorted(v.items()))
                                                  for k, v in sorted(per.items())}})
    return run.report


def categories(catalog: Engine, vocabulary: category_list.Vocabulary) -> dict[str, Any]:
    """Bring every recording's categories to the category list (spec FR-25, design §6.1).

    A value whose tags the list renames gets a new proposed value under the list's names,
    superseding it, with the same sources. A value set by a curator decision is never
    changed (FR-47); its unknown tags are reported. Rerunning with the same list writes
    nothing. Tags the list does not know, from the source or typed by curators, are
    reported so the list can grow."""
    newer = field_value.alias("newer")
    with catalog.connect() as conn:
        rows = conn.execute(
            select(field_value.c.id, field_value.c.entity_id, field_value.c.value,
                   field_value.c.decision_id)
            .where(field_value.c.entity_type == "recording", field_value.c.field == "categories",
                   ~select(newer.c.id).where(newer.c.supersedes_id == field_value.c.id).exists())
            .order_by(field_value.c.entity_id)).all()
        labels = conn.execute(select(baseline_label.c.value)
                              .where(baseline_label.c.field == "categories")).scalars().all()
    changes, unknown_source, unknown_curator = [], Counter(), Counter()
    human = 0
    for r in rows:
        tags = r.value if isinstance(r.value, list) else []
        if r.decision_id is not None:
            human += 1
            unknown_curator.update(vocabulary.unknown(tags))
            continue
        unknown_source.update(vocabulary.unknown(tags))
        new = vocabulary.normalize(tags)
        if new and new != tags:
            changes.append((r.id, r.entity_id, new))
    for v in labels:
        if isinstance(v, dict):
            unknown_curator.update(vocabulary.unknown(v.get("tags") or []))
    report = {"vocabulary_version": vocabulary.version, "values": len(rows),
              "renamed": len(changes), "curator_values_kept": human,
              "unknown_source_tags": dict(unknown_source.most_common()),
              "unknown_curator_tags": dict(unknown_curator.most_common())}
    if not changes:
        return {"unchanged": True, **report}
    with pipeline_run(catalog, "categories") as run:
        with catalog.begin() as conn:
            for chunk in range(0, len(changes), 2000):
                batch = changes[chunk:chunk + 2000]
                ids = conn.execute(
                    insert(field_value).returning(field_value.c.id,
                                                  sort_by_parameter_order=True),
                    [{"entity_type": "recording", "entity_id": rid, "field": "categories",
                      "value": new, "status": "proposed", "method": category_list.METHOD,
                      "method_version": str(vocabulary.version), "run_id": run.id,
                      "supersedes_id": old} for old, rid, new in batch]).scalars().all()
                old_to_new = {old: new_id for (old, _, _), new_id in zip(batch, ids,
                                                                          strict=True)}
                sources = conn.execute(
                    select(field_value_source.c.field_value_id,
                           field_value_source.c.source_record_id, field_value_source.c.role)
                    .where(field_value_source.c.field_value_id.in_(list(old_to_new)))).all()
                if sources:
                    conn.execute(insert(field_value_source), [
                        {"field_value_id": old_to_new[s.field_value_id],
                         "source_record_id": s.source_record_id, "role": s.role}
                        for s in sources])
                conn.execute(insert(field_value_check), [
                    {"field_value_id": i, "check_name": "subjective",
                     "result": "not_checkable", "evidence": {}, "run_id": run.id}
                    for i in ids])
        run.report.update(report)
    return run.report


def publish(catalog: Engine, vocabulary: category_list.Vocabulary,
            change_log: bool = True) -> dict[str, Any]:
    """Bring the published schema to the reviewed songs (music player plan §5.3).

    Writes only what differs, in one transaction, and records a run only when something
    changed. The catalog schema is not changed."""
    with catalog.connect() as conn:
        plan = publish_sync.plan(conn, vocabulary)
    report = {**plan.report(), "change_log": change_log}
    if plan.empty:
        return {"unchanged": True, **report}
    with pipeline_run(catalog, "publish") as run:
        with catalog.begin() as conn:
            publish_sync.apply(conn, plan, run.id, change_log)
        run.report.update(report)
    return run.report


def names_queue(catalog: Engine, vocabulary: category_list.Vocabulary) -> dict[str, Any]:
    """Name-link items for typed names the publish could not link to the credited person or
    film (design §11.7; slice 15). One per song, field and name; band 5. Records a run only
    when it creates items (rule 10). Reviewed songs are baseline songs, so all are in the
    focus set (FR-06)."""
    with catalog.connect() as conn:
        found = namelink.pending(publish_sync.desired(conn, vocabulary))
        new = namelink.new_items(conn, found)
    report = {"names": len(found), "created": len(new),
              "by_step": {s: sum(1 for p in new if p.step == s) for s in namelink.STEPS}}
    if not new:
        return report
    with pipeline_run(catalog, "names_queue") as run:
        with catalog.begin() as conn:
            report["created"] = namelink.create_items(conn, run.id, new)
        run.report.update(report)
    return run.report


def people_queue(catalog: Engine) -> dict[str, Any]:
    """Person checks (design §11.2, §13; slice 10a): one band-2 item per unconfirmed person
    credited on a focus song that is not golden (FR-06). Run after the grader. It refreshes
    the counts that order open items and closes, as superseded, those no longer needed.
    Records a run only when it writes something (rule 10)."""
    with catalog.connect() as conn:
        found = people.needs(conn)
        p = people.plan_items(conn, found)
    report: dict[str, Any] = {
        "people": len(found), "waiting_people": sum(1 for n in found.values() if n.waiting),
        "created": len(p.new), "refreshed": len(p.refresh), "superseded": len(p.superseded)}
    if p.empty:
        return report
    with pipeline_run(catalog, "people_queue") as run:
        with catalog.begin() as conn:
            p = people.plan_items(conn, people.needs(conn))
            people.write_items(conn, p, run.id)
            report.update(created=len(p.new), refreshed=len(p.refresh),
                          superseded=len(p.superseded))
        run.report.update(report)
    return run.report


def songs_queue(catalog: Engine) -> dict[str, Any]:
    """Song reviews (design §11.1, §11.2; spec FR-41; slice 10b): one band-1 item per focus
    song that is not golden and has an attribute to ask (FR-06). Run after the people queue.
    It refreshes what open items ask and closes, as superseded, those no longer needed.
    Records a run only when it writes something (rule 10). Counts are split popular and
    long-tail (rule 9)."""
    with catalog.connect() as conn:
        found = songs.find(conn)
        p = songs.plan_items(conn, found.needs)
    by_segment: dict[str, int] = {}
    for n in found.needs.values():
        by_segment[n.segment or "none"] = by_segment.get(n.segment or "none", 0) + 1
    report: dict[str, Any] = {
        "songs": len(found.needs), "popular": by_segment.get("popular", 0),
        "long_tail": by_segment.get("long_tail", 0), "left_out": found.left_out,
        "in_baseline": found.in_baseline, "created": len(p.new), "refreshed": len(p.refresh),
        "superseded": len(p.superseded)}
    if p.empty:
        return report
    with pipeline_run(catalog, "songs_queue") as run:
        with catalog.begin() as conn:
            p = songs.plan_items(conn, songs.find(conn).needs)
            songs.write_items(conn, p, run.id)
            report.update(created=len(p.new), refreshed=len(p.refresh),
                          superseded=len(p.superseded))
        run.report.update(report)
    return run.report


def grade(catalog: Engine) -> dict[str, Any]:
    """Grade every record: text golden or not golden, with reasons, and the priority score of
    focus songs that are not golden (design §13; slice 9). Records a run only when a grade row
    is added or a score changes; a rerun on the same inputs writes nothing (rule 10)."""
    with catalog.connect() as conn:
        changes = grade_stage.plan(conn)
        report: dict[str, Any] = {
            "graded": sum(1 for b in changes.buckets.values() if b is not None),
            "grade_rows": len(changes.grades), "scores_written": len(changes.upserts),
            "scores_removed": len(changes.removed),
            "buckets": grade_stage.counts(conn, changes.buckets)}
    if changes.empty:
        return report
    with pipeline_run(catalog, "grade") as run:
        with catalog.begin() as conn:
            grade_stage.write(conn, changes, run_id=run.id)
        run.report.update(report)
    return run.report


def baseline_apply(catalog: Engine, vocabulary: category_list.Vocabulary) -> dict[str, Any]:
    """Apply the baseline labels to the catalog (spec FR-60 "Label reuse", design §11.2;
    slice 16; product owner, 2026-12-31). Each answer becomes a catalog value decided by the
    curator's own baseline decision; no new decision, no curator time. The songs touched are
    regraded in the same transaction. Records a run only when it writes (rule 10)."""
    with catalog.connect() as conn:
        report = label_apply.plan(conn, vocabulary).report()
    if not report["applied"]:
        return report
    with pipeline_run(catalog, "baseline_apply") as run:
        with catalog.begin() as conn:  # planned again inside the transaction that writes
            p = label_apply.plan(conn, vocabulary)
            touched = label_apply.write(conn, p)
            grade_stage.write(conn, grade_stage.plan(conn, touched), run_id=run.id)
            report = {**p.report(), "regraded": len(touched)}
        run.report.update(report)
    return run.report
