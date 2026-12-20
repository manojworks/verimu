"""Carry the trial's popularity data and curator upload checks to the catalog server
(plan-m1 WP10; product owner 2026-12-17; slice 7a).

`export_trial` writes one gzipped JSON file from the trial catalog:
- the `youtube_views` and `youtube_search` snapshots, with their original dates and adapter
  versions;
- the upload-search sample;
- every finished upload check with its decision.

Everything that names a recording is keyed by its source song key (`entity_origin.natural_key`,
such as "public.songs:12345"), because catalog ids differ between catalogs.

`import_trial` loads that file into another catalog after its freeze and seed, as one
pipeline run. Rerunning it with the same file creates nothing new.
"""

import datetime as dt
import gzip
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, Engine, insert, select

from verimu.catalog.adapters import youtube_views
from verimu.catalog.history.runs import pipeline_run
from verimu.catalog.history.snapshots import (
    canonical_json,
    frozen_snapshots,
    snapshot_digest,
    take_snapshot,
)
from verimu.catalog.model.tables import (
    curator,
    decision,
    entity_origin,
    review_item,
    source,
    source_record,
    source_snapshot,
    view_check,
)
from verimu.catalog.model.tables import pipeline_run as run_table

FORMAT = "verimu-trial-export-1"
SOURCES = (youtube_views.SOURCE_NAME, youtube_views.SEARCH_SOURCE)
SEARCH_PREFIX = "recording:"
SAMPLE_STAGES = ("view_search_sample", "import_trial")


class TransferError(RuntimeError):
    """The export or import was refused; nothing was written."""


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, dt.datetime | dt.date) else value


def _when(text: str | None) -> dt.datetime | None:
    return dt.datetime.fromisoformat(text) if text else None


def _keys_of(conn: Connection) -> dict[int, str]:
    return dict(conn.execute(select(entity_origin.c.entity_id, entity_origin.c.natural_key)
                             .where(entity_origin.c.entity_type == "recording")).all())


def _ids_of(conn: Connection) -> dict[str, int]:
    return {k: i for i, k in _keys_of(conn).items()}


def latest_sample_run(conn: Connection) -> tuple[int, list[dict[str, Any]]] | None:
    """The run holding the upload-search sample, drawn or extended here or imported from the
    trial, and its songs; or None."""
    rows = conn.execute(
        select(run_table.c.id, run_table.c.stage, run_table.c.report)
        .where(run_table.c.stage.in_(SAMPLE_STAGES), run_table.c.status == "succeeded")
        .order_by(run_table.c.id.desc())).all()
    for run_id, stage, report in rows:
        if stage == "view_search_sample":
            return run_id, report["songs"]
        if report.get("search_sample"):
            return run_id, report["search_sample"]["songs"]
    return None


def latest_sample(conn: Connection) -> list[dict[str, Any]] | None:
    """The upload-search sample's songs, or None."""
    found = latest_sample_run(conn)
    return None if found is None else found[1]


# --- Export ---------------------------------------------------------------------------------


def _snapshots(conn: Connection, keys: dict[int, str]) -> list[dict[str, Any]]:
    out = []
    snaps = conn.execute(
        select(source_snapshot, source.c.name)
        .join(source, source.c.id == source_snapshot.c.source_id)
        .where(source.c.name.in_(SOURCES), source_snapshot.c.closed_at.is_not(None))
        .order_by(source_snapshot.c.id)).all()
    for snap in snaps:
        records = []
        rows = conn.execute(select(source_record.c.source_record_key, source_record.c.payload)
                            .where(source_record.c.snapshot_id == snap.id)
                            .order_by(source_record.c.id))
        for key, payload in rows:
            if snap.name == youtube_views.SEARCH_SOURCE:
                rid = int(key.removeprefix(SEARCH_PREFIX))
                if rid not in keys:
                    raise TransferError(f"Search record {key} names no known recording.")
                key = keys[rid]
            records.append([key, payload])
        out.append({"source": snap.name, "trial_snapshot": snap.id,
                    "adapter_version": snap.adapter_version, "taken_at": _iso(snap.taken_at),
                    "closed_at": _iso(snap.closed_at), "content_hash": snap.content_hash,
                    "records": records})
    return out


def _checks(conn: Connection, keys: dict[int, str]) -> list[dict[str, Any]]:
    rows = conn.execute(
        select(review_item.c.id.label("item"), review_item.c.target, review_item.c.band,
               review_item.c.created_at.label("item_created"), review_item.c.closed_at,
               view_check, decision.c.action, decision.c.evidence_kind, decision.c.citation,
               decision.c.citation_url, decision.c.justification, decision.c.seconds_spent,
               decision.c.seconds_capped, decision.c.single_reviewer,
               decision.c.created_at.label("decided_at"), curator.c.name.label("curator"))
        .join(view_check, view_check.c.review_item_id == review_item.c.id)
        .join(decision, decision.c.id == view_check.c.decision_id)
        .join(curator, curator.c.id == decision.c.curator_id)
        .where(review_item.c.kind == "view_check")
        .order_by(review_item.c.id)).mappings().all()
    out = []
    for r in rows:
        target = {k: v for k, v in r["target"].items() if k not in ("entity_id", "song")}
        out.append({
            "trial_item": r["item"], "recording": keys[r["recording_id"]], "band": r["band"],
            "target": target, "item_created_at": _iso(r["item_created"]),
            "closed_at": _iso(r["closed_at"]),
            "view_check": {"automated_views": r["automated_views"],
                           "automated_uploads": r["automated_uploads"],
                           "verdict": r["verdict"], "curator_views": r["curator_views"],
                           "curator_uploads": r["curator_uploads"],
                           "created_at": _iso(r["created_at"])},
            "decision": {"curator": r["curator"], "action": r["action"],
                         "evidence_kind": r["evidence_kind"], "citation": r["citation"],
                         "citation_url": r["citation_url"], "justification": r["justification"],
                         "seconds_spent": r["seconds_spent"],
                         "seconds_capped": r["seconds_capped"],
                         "single_reviewer": r["single_reviewer"],
                         "created_at": _iso(r["decided_at"])}})
    return out


def _sample(conn: Connection, keys: dict[int, str]) -> dict[str, Any] | None:
    row = conn.execute(
        select(run_table.c.id, run_table.c.report)
        .where(run_table.c.stage == "view_search_sample", run_table.c.status == "succeeded")
        .order_by(run_table.c.id.desc()).limit(1)).one_or_none()
    if row is None:
        return None
    r = row.report
    return {"trial_run": row.id, "seed": r.get("seed"), "size": r.get("size"),
            "rule": r.get("rule"), "decades": r.get("decades"), "extends": r.get("extends"),
            "songs": [{"recording": keys[e["recording"]], "decade": e["decade"]}
                      for e in r["songs"]]}


def export_trial(conn: Connection, path: Path) -> dict[str, Any]:
    """Write the trial's popularity data and finished upload checks to `path` (gzipped
    JSON). Read-only on the trial."""
    keys = _keys_of(conn)
    data = {"format": FORMAT, "exported_at": dt.datetime.now(dt.UTC).isoformat(),
            "frozen": [{"source": s.source, "snapshot": s.id, "content_hash": s.content_hash}
                       for s in frozen_snapshots(conn)],
            "snapshots": _snapshots(conn, keys), "search_sample": _sample(conn, keys),
            "checks": _checks(conn, keys)}
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        f.write(canonical_json(data))
    return summary(data)


def summary(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "snapshots": [{"source": s["source"], "trial_snapshot": s["trial_snapshot"],
                       "records": len(s["records"]), "taken_at": s["taken_at"]}
                      for s in data["snapshots"]],
        "sample_songs": len((data.get("search_sample") or {}).get("songs", [])),
        "checks": len(data["checks"]),
        "seconds": sum(c["decision"]["seconds_spent"] for c in data["checks"]),
    }


def read_export(path: Path) -> dict[str, Any]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        data = json.load(f)
    if data.get("format") != FORMAT:
        raise TransferError(f"{path.name} is not a trial export ({data.get('format')!r}).")
    return data


# --- Import ---------------------------------------------------------------------------------


def _problems(conn: Connection, data: dict[str, Any], ids: dict[str, int]) -> list[str]:
    out = []
    names = set(conn.execute(select(curator.c.name).where(curator.c.active)).scalars())
    for c in data["checks"]:
        if c["decision"]["curator"] not in names:
            out.append(f"Check {c['trial_item']}: no active curator account named "
                       f"{c['decision']['curator']!r}.")
        if c["recording"] not in ids:
            out.append(f"Check {c['trial_item']}: song {c['recording']} is not in this catalog.")
    return out


def _search_records(snap: dict[str, Any], ids: dict[str, int]
                    ) -> tuple[list[tuple[str, Any]], list[str]]:
    records, missing = [], []
    for key, payload in snap["records"]:
        if key in ids:
            records.append((f"{SEARCH_PREFIX}{ids[key]}", payload))
        else:
            missing.append(key)
    return records, missing


def _imported_items(conn: Connection) -> set[int]:
    return {int(t) for t in conn.execute(
        select(review_item.c.target["imported_from_trial"]["item"].astext)
        .where(review_item.c.kind == "view_check",
               review_item.c.target.has_key("imported_from_trial"))).scalars()}


def _existing_hashes(conn: Connection) -> set[tuple[str, str]]:
    return set(conn.execute(
        select(source.c.name, source_snapshot.c.content_hash)
        .join(source, source.c.id == source_snapshot.c.source_id)
        .where(source.c.name.in_(SOURCES), source_snapshot.c.closed_at.is_not(None))).all())


def import_trial(catalog: Engine, path: Path, skip_unmatched: bool = False) -> dict[str, Any]:
    """Load a trial export after the freeze and seed (WP10). Refuses, writing nothing, when a
    check's curator has no account, or a song key has no recording (unless `skip_unmatched`,
    which leaves those out and lists them)."""
    data = read_export(path)
    with catalog.connect() as conn:
        if not frozen_snapshots(conn):
            raise TransferError("No frozen baseline yet: freeze and seed before importing.")
        ids = _ids_of(conn)
        if not ids:
            raise TransferError("No recordings yet: seed before importing.")
        problems = _problems(conn, data, ids)
        curator_ids = dict(conn.execute(select(curator.c.name, curator.c.id)).all())
        done = _imported_items(conn)
        have = _existing_hashes(conn)
    no_account = [p for p in problems if "curator account" in p]
    if no_account or (problems and not skip_unmatched):
        more = "" if len(problems) <= 20 else f"\n... and {len(problems) - 20} more."
        raise TransferError("Import refused:\n" + "\n".join(problems[:20]) + more)

    with pipeline_run(catalog, "import_trial") as run:
        report: dict[str, Any] = {
            "file": path.name, "exported_at": data["exported_at"],
            "trial_frozen": data["frozen"], "snapshots": [],
            "unmatched_checks": sorted(c["trial_item"] for c in data["checks"]
                                       if c["recording"] not in ids)}
        with catalog.begin() as conn:
            for snap in data["snapshots"]:
                if snap["source"] == youtube_views.SEARCH_SOURCE:
                    records, missing = _search_records(snap, ids)
                else:
                    records, missing = [tuple(r) for r in snap["records"]], []
                row = {"source": snap["source"], "trial_snapshot": snap["trial_snapshot"],
                       "taken_at": snap["taken_at"], "records": len(records),
                       "left_out": missing}
                if (snap["source"], snapshot_digest(records)) in have:
                    report["snapshots"].append({**row, "unchanged": True})
                    continue
                s = take_snapshot(conn, snap["source"], snap["adapter_version"], run.id,
                                  records, taken_at=_when(snap["taken_at"]))
                run.snapshot_ids.append(s.id)
                report["snapshots"].append({**row, "snapshot": s.id, "unchanged": False})
            imported = _import_checks(conn, data["checks"], ids, curator_ids, done, run.id,
                                      path.name)
        sample = data.get("search_sample")
        if sample:
            songs = [{"recording": ids[e["recording"]], "decade": e["decade"]}
                     for e in sample["songs"] if e["recording"] in ids]
            report["search_sample"] = {**{k: v for k, v in sample.items() if k != "songs"},
                                       "songs": songs,
                                       "left_out": len(sample["songs"]) - len(songs)}
        report.update(imported)
        run.report.update(report)
    return run.report


def _import_checks(conn: Connection, checks: Iterable[dict[str, Any]], ids: dict[str, int],
                   curator_ids: dict[str, int], done: set[int], run_id: int, file: str
                   ) -> dict[str, Any]:
    count = skipped = seconds = 0
    for c in checks:
        if c["trial_item"] in done:
            skipped += 1
            continue
        if c["recording"] not in ids:
            continue
        rid = ids[c["recording"]]
        target = {**c["target"], "entity_id": rid,
                  "imported_from_trial": {"item": c["trial_item"], "file": file}}
        item_id = conn.execute(insert(review_item).values(
            kind="view_check", band=c["band"], is_core=False, created_by_run=run_id,
            target=target, state="done", created_at=_when(c["item_created_at"]),
            closed_at=_when(c["closed_at"])).returning(review_item.c.id)).scalar_one()
        d = c["decision"]
        decision_id = conn.execute(insert(decision).values(
            review_item_id=item_id, curator_id=curator_ids[d["curator"]], action=d["action"],
            evidence_kind=d["evidence_kind"], citation=d["citation"],
            citation_url=d["citation_url"], justification=d["justification"],
            seconds_spent=d["seconds_spent"], seconds_capped=d["seconds_capped"],
            single_reviewer=d["single_reviewer"], created_at=_when(d["created_at"]),
        ).returning(decision.c.id)).scalar_one()
        v = c["view_check"]
        conn.execute(insert(view_check).values(
            review_item_id=item_id, recording_id=rid, automated_views=v["automated_views"],
            automated_uploads=v["automated_uploads"], verdict=v["verdict"],
            curator_views=v["curator_views"], curator_uploads=v["curator_uploads"],
            decision_id=decision_id, created_at=_when(v["created_at"])))
        count += 1
        seconds += d["seconds_spent"]
    return {"checks_imported": count, "checks_already_imported": skipped,
            "seconds_imported": seconds}
