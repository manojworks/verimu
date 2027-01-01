"""The `verimu catalog` command group."""

import json
from datetime import date
from pathlib import Path
from typing import Annotated

import typer
import yaml

from verimu.catalog import db, stages
from verimu.catalog.adapters import pg_source, survey, youtube_views
from verimu.catalog.config import get_settings
from verimu.catalog.history.snapshots import SnapshotError, frozen_snapshots
from verimu.catalog.normalize import categories as category_list
from verimu.catalog.popularity import collect
from verimu.catalog.registry import parameters, sources
from verimu.catalog.review import label_apply
from verimu.catalog.seed.mapping import MappingError, load_mapping
from verimu.catalog.seed.seed import SeedError

app = typer.Typer(no_args_is_help=True, help="Build and curate the golden catalog.")
db_app = typer.Typer(no_args_is_help=True, help="Catalog DB administration.")
source_app = typer.Typer(no_args_is_help=True, help="Source registry (FR-02).")
params_app = typer.Typer(no_args_is_help=True, help="Parameter sets (spec \u00a710).")
app.add_typer(db_app, name="db")
app.add_typer(source_app, name="source")
app.add_typer(params_app, name="params")
survey_app = typer.Typer(no_args_is_help=True, help="Read-only survey of a source (G-7).")
ingest_app = typer.Typer(no_args_is_help=True, help="Snapshot a source (design \u00a74).")
snapshot_app = typer.Typer(no_args_is_help=True, help="Snapshots and the frozen baseline.")
app.add_typer(survey_app, name="survey")
app.add_typer(ingest_app, name="ingest")
app.add_typer(snapshot_app, name="snapshot")
views_app = typer.Typer(no_args_is_help=True,
                        help="Upload search and upload-count checks (design \u00a714.1).")
app.add_typer(views_app, name="views")
curator_app = typer.Typer(no_args_is_help=True, help="Curator accounts (design \u00a711.4).")
app.add_typer(curator_app, name="curator")
lists_app = typer.Typer(no_args_is_help=True, help="Curated popularity lists (design \u00a714.1).")
app.add_typer(lists_app, name="lists")
focus_app = typer.Typer(no_args_is_help=True, help="The focus set (design \u00a714.2).")
app.add_typer(focus_app, name="focus")
baseline_app = typer.Typer(no_args_is_help=True, help="The baseline sample (design \u00a714).")
app.add_typer(baseline_app, name="baseline")
names_app = typer.Typer(no_args_is_help=True,
                        help="Name links: typed names a reviewer links (design \u00a711.7).")
app.add_typer(names_app, name="names")
people_app = typer.Typer(no_args_is_help=True,
                         help="Person checks: each person confirmed once (design \u00a713).")
app.add_typer(people_app, name="people")
songs_app = typer.Typer(no_args_is_help=True,
                        help="Song review: each focus song's open attributes (design \u00a711.1).")
app.add_typer(songs_app, name="songs")
export_app = typer.Typer(no_args_is_help=True, help="Write catalog data to files.")
app.add_typer(export_app, name="export")
import_app = typer.Typer(no_args_is_help=True, help="Load catalog data from files.")
app.add_typer(import_app, name="import")

EvidenceOpt = Annotated[str, typer.Option("--evidence", help="Why the change is made.")]
ByOpt = Annotated[str, typer.Option("--by", help="Who makes the change.")]


def _tier(value: str | None) -> int | None:
    if value is None or value.lower() in ("none", "n/a"):
        return None
    return int(value)


def _app_engine():
    url = get_settings().catalog_db_url
    if not url:
        _fail("VERIMU_CATALOG_DB_URL is not set.")
    return db.make_engine(url)


def _source_engine():
    url = get_settings().source_db_url
    if not url:
        _fail("VERIMU_SOURCE_DB_URL is not set.")
    return pg_source.make_source_engine(url)


def _fail(message: str) -> None:
    typer.secho(message, fg=typer.colors.RED, err=True)
    raise typer.Exit(1)


@db_app.command("upgrade")
def db_upgrade() -> None:
    """Apply migrations to the catalog DB, as the owner role."""
    owner_url = get_settings().catalog_owner_db_url
    if not owner_url:
        _fail("VERIMU_CATALOG_OWNER_DB_URL is not set.")
    db.upgrade(owner_url)
    typer.echo("Catalog DB is up to date.")


@source_app.command("list")
def source_list() -> None:
    """List registered sources."""
    with _app_engine().connect() as conn:
        for s in sources.list_sources(conn):
            tier = "n/a" if s.tier is None else s.tier
            typer.echo(
                f"{s.name:28} tier {tier:<4} group {s.independence_group:18} {s.usage_notes}"
            )


@source_app.command("add")
def source_add(
    name: str,
    group: Annotated[str, typer.Option("--group", help="Independence group.")],
    evidence: EvidenceOpt,
    by: ByOpt,
    tier: Annotated[str | None, typer.Option(help="1, 2, 3 or none.")] = None,
    notes: Annotated[str, typer.Option(help="Usage notes.")] = "",
) -> None:
    """Register a new source."""
    with _app_engine().begin() as conn:
        try:
            s = sources.add_source(conn, name=name, tier=_tier(tier), independence_group=group,
                                   usage_notes=notes, evidence=evidence, changed_by=by)
        except sources.RegistryError as e:
            _fail(str(e))
    typer.echo(f"Added source {s.name}.")


@source_app.command("set")
def source_set(
    name: str,
    evidence: EvidenceOpt,
    by: ByOpt,
    tier: Annotated[str | None, typer.Option(help="1, 2, 3 or none.")] = None,
    group: Annotated[str | None, typer.Option("--group", help="Independence group.")] = None,
    notes: Annotated[str | None, typer.Option(help="Usage notes.")] = None,
) -> None:
    """Change a source's tier, independence group or usage notes."""
    kwargs = {}
    if tier is not None:
        kwargs["tier"] = _tier(tier)
    if group is not None:
        kwargs["independence_group"] = group
    if notes is not None:
        kwargs["usage_notes"] = notes
    with _app_engine().begin() as conn:
        try:
            s = sources.set_source(conn, name, evidence=evidence, changed_by=by, **kwargs)
        except sources.RegistryError as e:
            _fail(str(e))
    typer.echo(f"Updated source {s.name}.")


@source_app.command("history")
def source_history(name: str) -> None:
    """Show every recorded change to a source."""
    with _app_engine().connect() as conn:
        try:
            rows = sources.history(conn, name)
        except sources.RegistryError as e:
            _fail(str(e))
    for r in rows:
        typer.echo(f"{r['created_at']:%Y-%m-%d %H:%M} {r['changed_by']}: "
                   f"{json.dumps(r['change'], ensure_ascii=False)} ({r['evidence']})")


@params_app.command("show")
def params_show() -> None:
    """Show the current parameter set."""
    with _app_engine().connect() as conn:
        set_id, values = parameters.current_parameter_set(conn)
    typer.echo(f"Parameter set {set_id}")
    typer.echo(json.dumps(values, indent=2, ensure_ascii=False))


@survey_app.command("pg")
def survey_pg(
    report_dir: Annotated[Path, typer.Option(help="Where to write the report.")] = Path("reports"),
    force: Annotated[bool, typer.Option(help="Overwrite an existing mapping file.")] = False,
) -> None:
    """Survey the source database and draft the column-to-field mapping."""
    mapping_path = get_settings().mapping_path
    if mapping_path.exists() and not force:
        _fail(f"{mapping_path} exists and may have been reviewed; use --force to replace it.")
    with _source_engine().connect() as conn:
        facts = survey.server_facts(conn)
        tables = [survey.survey_table(conn, t) for t in survey.list_tables(conn)]
    if not tables:
        _fail("The source account can see no tables.")
    song_table = max(tables, key=lambda t: t.rows)
    mapping, warnings = survey.draft_mapping(song_table)
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"source-survey-{date.today():%Y-%m-%d}.md"
    report_path.write_text(survey.report_markdown(facts, tables, warnings), encoding="utf-8")
    mapping_path.parent.mkdir(parents=True, exist_ok=True)
    header = ("# Draft mapping written by `verimu catalog survey pg`. Review every field, then\n"
              "# set reviewed: true. Bump version on every later change.\n")
    mapping_path.write_text(header + yaml.safe_dump(mapping, sort_keys=False, allow_unicode=True),
                            encoding="utf-8")
    typer.echo(f"Report: {report_path}")
    typer.echo(f"Draft mapping: {mapping_path} (song table {song_table.table}, "
               f"{song_table.rows} rows)")
    for w in warnings:
        typer.secho(f"Check: {w}", fg=typer.colors.YELLOW)


@ingest_app.command("pg")
def ingest_pg() -> None:
    """Snapshot the mapped source tables, read-only and consistent."""
    try:
        mapping = stages.load_mapping(get_settings().mapping_path)
    except stages.StageError as e:
        _fail(str(e))
    summary = stages.ingest_pg(_app_engine(), _source_engine(), mapping)
    typer.echo(f"Snapshot {summary.id} of {summary.source}: {summary.record_count} records.")


@ingest_app.command("lyrics")
def ingest_lyrics(
    roman: Annotated[Path | None, typer.Option(help="Roman lyrics folder.")] = None,
    devanagari: Annotated[Path | None, typer.Option(help="Devanagari lyrics folder.")] = None,
) -> None:
    """Snapshot the lyrics folders. Files are matched to songs by file name."""
    settings = get_settings()
    folders = {"roman": roman or settings.lyrics_roman_dir,
               "devanagari": devanagari or settings.lyrics_devanagari_dir}
    if not any(folders.values()):
        _fail("No lyrics folder given (--roman, --devanagari or VERIMU_LYRICS_*_DIR).")
    engine = _app_engine()
    song_table = None
    if settings.mapping_path.exists():
        song_table = stages.load_mapping(settings.mapping_path).get("song_table")
    known = stages.song_keys(engine, song_table) if song_table else None
    if known is None:
        typer.secho("No source snapshot yet: orphan files are not checked.",
                    fg=typer.colors.YELLOW)
    for script, folder in folders.items():
        if folder is None:
            continue
        try:
            summary, report = stages.ingest_lyrics(engine, script, Path(folder), known)
        except stages.StageError as e:
            _fail(str(e))
        typer.echo(f"Snapshot {summary.id} of {summary.source}: {summary.record_count} files.")
        for problem in ("invalid_utf8", "nul_bytes", "empty", "orphans", "unexpected_suffix",
                        "skipped_hidden", "duplicate_keys"):
            count = report[problem]["count"]
            if count:
                typer.secho(f"  {problem}: {count}", fg=typer.colors.YELLOW)


@ingest_app.command("views")
def ingest_views(
    column: Annotated[str, typer.Option(help="Source column holding the video link.")]
    = "video_url",
) -> None:
    """Snapshot the view counts of the videos linked in the frozen source snapshot."""
    key = get_settings().youtube_api_key
    if not key:
        _fail("VERIMU_YOUTUBE_API_KEY is not set.")

    def progress(done: int, total: int) -> None:
        if done % 100 == 0 or done == total:
            typer.echo(f"  {done}/{total} requests")

    try:
        summary, report = stages.ingest_views(_app_engine(), youtube_views.api_fetcher(key),
                                              column, progress)
    except (stages.StageError, youtube_views.ViewsError) as e:
        _fail(str(e))
    typer.echo(f"Snapshot {summary.id} of {summary.source}: {report['videos']} videos, "
               f"{report['available']} available, {report['unavailable']} unavailable "
               f"({report['api_requests']} API requests).")
    if report["unparsed_links"]:
        typer.secho(f"  links not recognised as YouTube videos: {report['unparsed_links']}",
                    fg=typer.colors.YELLOW)


@views_app.command("sample")
def views_sample(
    size: Annotated[int, typer.Option(help="Number of songs.")] = 500,
    seed: Annotated[int, typer.Option(help="Random seed, recorded with the sample.")] = 20261215,
    extend: Annotated[bool, typer.Option(
        help="Extend the sample to --per-decade songs in each decade, 1950s to 2010s "
             "(D-1 §6a). Give a new --seed.")] = False,
    per_decade: Annotated[int, typer.Option(help="With --extend: songs per decade.")]
    = 300,
) -> None:
    """Draw the pre-1990 songs whose other uploads are searched (drawn once), or extend it."""
    try:
        if extend:
            sample = stages.views_sample_extend(_app_engine(), seed, per_decade)
            if not sample:
                typer.echo(f"Every decade already has {per_decade} songs; nothing added.")
                return
        else:
            sample = stages.views_sample(_app_engine(), size, seed)
    except stages.StageError as e:
        _fail(str(e))
    by: dict[str, int] = {}
    for e in sample:
        by[e["decade"]] = by.get(e["decade"], 0) + 1
    label = "Added to the sample" if extend else "Sample of"
    typer.echo(f"{label} {len(sample)} songs: " + ", ".join(f"{d} {n}" for d, n in
                                                          sorted(by.items())))


@views_app.command("search")
def views_search(
    limit: Annotated[int, typer.Option(help="Songs to search in this run (101 units each; "
                                            "the free quota is 10,000 units a day).")] = 95,
) -> None:
    """Search other uploads for sampled songs not yet searched. Run it once a day."""
    key = get_settings().youtube_api_key
    if not key:
        _fail("VERIMU_YOUTUBE_API_KEY is not set.")
    try:
        report = stages.views_search(_app_engine(), youtube_views.api_searcher(key),
                                     youtube_views.api_fetcher(key), limit)
    except (stages.StageError, youtube_views.ViewsError) as e:
        _fail(str(e))
    if not report["searched"] and not report["remaining"]:
        typer.echo("The whole sample is searched; nothing to do.")
        return
    typer.echo(f"Searched {report['searched']} songs (about {report['quota_units']} quota "
               f"units); {report['remaining']} left in the sample.")
    if report["stopped_by_quota"]:
        typer.secho("Stopped: today's quota is used up. Run again tomorrow.",
                    fg=typer.colors.YELLOW)


@views_app.command("checks")
def views_checks(
    count: Annotated[int, typer.Option(
        help="New check items to create, not a total; songs already checked are skipped.")]
    = 100,
) -> None:
    """Create upload-count check items for curators (1950s to 1980s, band 5)."""
    try:
        n = stages.views_checks(_app_engine(), count)
    except stages.StageError as e:
        _fail(str(e))
    typer.echo(f"Created {n} upload-count check items.")


@app.command("segment")
def segment(
    trial: Annotated[bool, typer.Option("--trial", help="Report only; change nothing.")]
    = False,
    out: Annotated[Path, typer.Option(help="Folder for the trial's CSV files.")]
    = Path("reports/popularity-trial"),
    column: Annotated[str, typer.Option(help="Source column holding the video link.")]
    = "video_url",
) -> None:
    """Popular / long-tail cut (design §14.1). `--trial` reports only; without it, every
    recording's segment is written as one run."""
    if not trial:
        try:
            report = stages.segment(_app_engine(), column)
        except stages.StageError as e:
            _fail(str(e))
        if report.get("unchanged"):
            typer.echo(f"Inputs unchanged since run {report['same_as_run']}: nothing written.")
        _print_segments(report)
        return
    try:
        report = stages.segment_trial(_app_engine(), out, column)
    except stages.StageError as e:
        _fail(str(e))
    typer.echo(f"{report['recordings']} recordings form {report['songs']} songs "
               f"({report['songs_with_several_recordings']} with several recordings).")
    v = report["videos"]
    typer.echo(f"Videos: {v['credited']} credited, {v['medley']} medleys, {v['unavailable']} "
               f"unavailable, {v['shared_between_songs']} shared between different songs.")
    typer.echo(f"Links: {v['links_to_a_different_song']} name a different song (not credited), "
               f"{v['accepted_by_lyrics']} accepted because the video names a lyric.")
    g = report["grouping"]
    typer.echo(f"Near-identical titles: {g['near_title_pairs']} pairs, "
               f"{g['joined_by_near_title']} joins.")
    cols = ["songs", "with view signal", "1M or more", "100k to 1M", "under 100k",
            "popular by views %"]
    typer.echo(f"{'decade':<8}" + "".join(f"{c:>18}" for c in cols))
    for row in report["per_decade"]:
        typer.echo(f"{row['decade']:<8}" + "".join(f"{row[c]:>18}" for c in cols))
    typer.echo(f"Popular by views: {report['popular_by_views']} songs. Files in {out}/.")
    if "lists" in report:
        typer.echo("Lists (matched in memory; nothing stored):")
        for name, x in report["lists"]["entries"].items():
            typer.echo(f"  {name}: {x['entries']} entries, {x['matched']} matched, "
                       f"{x['ambiguous']} ambiguous, {x['weak']} weak, "
                       f"{x['unmatched']} unmatched, {x['bad']} bad rows")
        _print_segments(report["lists"])


def _print_segments(report: dict) -> None:
    from verimu.catalog.popularity.lists_trial import DECADE_COLUMNS

    typer.echo(f"{'decade':<8}" + "".join(f"{c:>17}" for c in DECADE_COLUMNS))
    for row in report["per_decade"]:
        typer.echo(f"{row['decade']:<8}" + "".join(f"{row[c]:>17}" for c in DECADE_COLUMNS))
    typer.echo(f"Popular originals: {report['popular_originals']}, long-tail: "
               f"{report['long_tail_originals']} (P-11 = {report['P-11']}).")
    if report["popular_exceeds_P11"]:
        typer.echo("Popular originals exceed P-11: the product owner decides whether to raise "
                   "P-11 or keep the highest-ranked (FR-05).")


@ingest_app.command("lists")
def ingest_lists(
    file: Annotated[Path, typer.Argument(help="A list file made from "
                                              "config/popularity_list_template.csv.")],
) -> None:
    """Snapshot the curated lists in a UTF-8 CSV file (design \u00a714.1 step 2)."""
    try:
        report = stages.ingest_lists(_app_engine(), file)
    except stages.StageError as e:
        _fail(str(e))
    for name, x in report["lists"].items():
        state = "unchanged" if x["unchanged"] else f"snapshot {x['snapshot']}"
        typer.echo(f"{name}: {x['entries']} entries, {x['bad_rows']} bad rows ({state}).")
    for bad in report["bad_rows"][:50]:
        typer.echo(f"  line {bad['line']}: {bad['list']} entry {bad['entry_no']}: "
                   f"{'; '.join(bad['problems'])}")
    if len(report["bad_rows"]) > 50:
        typer.echo(f"  ... and {len(report['bad_rows']) - 50} more (see the run report).")


@focus_app.command("draw")
def focus_draw(
    seed: Annotated[int, typer.Option(help="Seed for the long-tail draw; stored.")],
    approval: Annotated[str, typer.Option(
        help="The product owner's approval of the trial cut, e.g. 'product owner, "
             "2027-01-10'.")],
) -> None:
    """Draw focus set version 1 from the latest segments (design \u00a714.2)."""
    try:
        r = stages.focus_draw(_app_engine(), seed, approval)
    except stages.StageError as e:
        _fail(str(e))
    typer.echo(f"Focus set version 1: {r['members']} recordings ({r['popular']} popular, "
               f"{r['drawn']} long-tail drawn, P-11 = {r['P-11']}).")
    typer.echo("Long-tail per decade: " + ", ".join(f"{k} {v}" for k, v in r["quotas"].items()))


@focus_app.command("grow")
def focus_grow(
    reason: Annotated[str, typer.Option(help="Why, e.g. the list that was added.")],
) -> None:
    """Add newly popular originals as a new version; nothing is removed (FR-06)."""
    try:
        r = stages.focus_grow(_app_engine(), reason)
    except stages.StageError as e:
        _fail(str(e))
    if r.get("unchanged"):
        typer.echo(f"Nothing to add: version {r['version']} stays ({r['members']} recordings).")
    else:
        typer.echo(f"Focus set version {r['version']}: {r['members']} recordings "
                   f"({r['added']} added).")


@baseline_app.command("draw")
def baseline_draw(
    seed: Annotated[int, typer.Option(help="Seed for the draw; stored.")],
) -> None:
    """Draw the baseline sample (P-10) from the focus set; one band-3 item per record."""
    try:
        r = stages.baseline_draw(_app_engine(), seed)
    except stages.StageError as e:
        _fail(str(e))
    typer.echo(f"Baseline sample {r['sample']}: {r['records']} records from focus set "
               f"version {r['focus_version']}.")
    for segment, per in r["per_segment_decade"].items():
        typer.echo(f"  {segment}: " + ", ".join(f"{k} {v}" for k, v in per.items()))


@baseline_app.command("apply")
def baseline_apply(
    path: Annotated[Path, typer.Option(help="The category list.")] = category_list.DEFAULT_PATH,
) -> None:
    """Apply the curator's baseline answers to the catalog (spec FR-60, design §11.2). Runs
    nightly before the grader; a rerun writes nothing new."""
    try:
        vocabulary = category_list.load(path)
    except (OSError, category_list.VocabularyError) as e:
        _fail(str(e))
    r = stages.baseline_apply(_app_engine(), vocabulary)
    typer.echo(f"{r['applied']} answers applied on {r['songs']} baseline songs"
               + (": " + ", ".join(f"{k} {v}" for k, v in r["by_status"].items())
                  if r["by_status"] else "."))
    for fld, n in r["by_field"].items():
        typer.echo(f"  {fld}: {n}")
    for reason, held in r["held"].items():
        if not held:
            continue
        line = f"  not applied, {label_apply.HELD[reason]}: {len(held)}"
        if reason != "waiting_for_link":
            line += " (" + "; ".join(held) + ")"
        typer.secho(line, fg=typer.colors.YELLOW)


@export_app.command("trial")
def export_trial(
    out: Annotated[Path, typer.Option(help="The file to write (gzipped JSON).")],
) -> None:
    """Write the trial's view counts, searches, search sample and finished upload checks,
    keyed by source song key (plan-m1 WP10)."""
    from verimu.catalog import transfer

    try:
        with _app_engine().connect() as conn:
            s = transfer.export_trial(conn, out)
    except transfer.TransferError as e:
        _fail(str(e))
    for snap in s["snapshots"]:
        typer.echo(f"{snap['source']} snapshot {snap['trial_snapshot']}: {snap['records']} "
                   f"records, taken {snap['taken_at'][:10]}.")
    typer.echo(f"Search sample: {s['sample_songs']} songs. Upload checks: {s['checks']} "
               f"({s['seconds']} seconds logged). Written to {out}.")


@import_app.command("trial")
def import_trial(
    file: Annotated[Path, typer.Argument(help="A file written by `export trial`.")],
    skip_unmatched: Annotated[bool, typer.Option(
        help="Leave out songs this catalog lacks, and list them, instead of refusing.")]
    = False,
) -> None:
    """Load a trial export after the freeze and seed (plan-m1 WP10)."""
    from verimu.catalog import transfer

    try:
        r = transfer.import_trial(_app_engine(), file, skip_unmatched)
    except transfer.TransferError as e:
        _fail(str(e))
    for snap in r["snapshots"]:
        state = "unchanged" if snap["unchanged"] else f"snapshot {snap['snapshot']}"
        typer.echo(f"{snap['source']}: {snap['records']} records ({state}); "
                   f"{len(snap['left_out'])} left out.")
    typer.echo(f"Upload checks imported: {r['checks_imported']} ({r['seconds_imported']} "
               f"seconds); already imported: {r['checks_already_imported']}.")
    if r["unmatched_checks"]:
        typer.echo(f"Left out, song not in this catalog: trial items {r['unmatched_checks']}.")


@lists_app.command("collect")
def lists_collect(
    name: Annotated[str, typer.Argument(help=f"The list: {', '.join(collect.COLLECTORS)}.")],
    out: Annotated[Path, typer.Option(help="Folder for collections (kept out of the repo); "
                                           "a new dated subfolder is made in it.")],
    rebuild_from: Annotated[Path | None, typer.Option(
        help="An earlier collection folder: rebuild from its raw pages, without the "
             "network.")] = None,
) -> None:
    """Read a list's web pages into a template CSV, with the raw pages and a manifest
    (design \u00a714.1 step 2). Writes nothing to the catalog."""
    try:
        folder, coll, fetched = collect.collect(name, out, rebuild_from)
    except (collect.CollectError, OSError, UnicodeDecodeError, ValueError, KeyError) as e:
        _fail(str(e))
    r = coll.report
    typer.echo(f"{coll.list_name}: {r['entries']} entries, {r['skipped']} left out, "
               f"{r['with_film']} with a film, {r['with_year']} with a year.")
    for k, v in r.items():
        if k not in ("entries", "skipped", "with_film", "with_year", "without_the_programme"):
            typer.echo(f"  {k}: {v}")
    for s in coll.skipped[:20]:
        typer.echo(f"  left out ({s['reason']}): {s.get('cells') or s.get('text')}")
    if len(coll.skipped) > 20:
        typer.echo(f"  ... and {len(coll.skipped) - 20} more (see manifest.json).")
    if fetched.not_fetched:
        typer.secho(f"{len(fetched.not_fetched)} pages could not be fetched (see "
                    "manifest.json); rerun to collect them.", fg=typer.colors.YELLOW)
    typer.echo(f"Written to {folder}. Next: verimu catalog ingest lists {folder / 'list.csv'}")


@lists_app.command("match")
def lists_match(
    dry_run: Annotated[bool, typer.Option(
        "--dry-run", help="Write nothing: report what would be stored, with a sample of the "
                          "new matches for a spot check.")] = False,
) -> None:
    """Match list entries to recordings; store the clear matches (design \u00a714.1)."""
    try:
        report = stages.lists_match(_app_engine(), dry_run=dry_run)
    except stages.StageError as e:
        _fail(str(e))
    for name, x in report["per_list"].items():
        typer.echo(f"{name}: {x['entries']} entries, {x['matched']} matched, "
                   f"{x['ambiguous']} ambiguous, {x['weak']} weak, {x['unmatched']} unmatched, "
                   f"{x['bad']} bad rows.")
    if not dry_run:
        typer.echo(f"New matches stored: {report['new_matches']}.")
        return
    typer.echo(f"Dry run ({report['matcher']}), nothing written. New matches: "
               f"{report['new_matches']} plays, {report['new_distinct']} distinct entries; "
               f"by rule {report['new_by_rule']}.")
    for name, x in report["open_distinct"].items():
        typer.echo(f"  still open, distinct entries, {name}: {x}")
    for heading, shown in (
            (f"Sample of {len(report['sample'])} new matches (seed {report['sample_seed']}):",
             report["sample"]),
            (f"The {len(report['lowest'])} new matches with the lowest scores:",
             report["lowest"])):
        typer.echo(heading)
        for i, m in enumerate(shown, 1):
            songs = "; ".join(f"{s['title']} \u00b7 {s['album']} ({s['year']})"
                              for s in m["songs"])
            typer.echo(f"{i:3}. {m['title']} \u00b7 {m['film']} ({m['year']}) "
                       f"\u00d7{m['plays']}\n     -> {songs}  [{m['rule']} {m['score']}]")


@snapshot_app.command("freeze")
def snapshot_freeze() -> None:
    """Freeze the baseline (FR-60): the latest complete snapshot of each baseline source."""
    try:
        frozen = stages.freeze(_app_engine())
    except SnapshotError as e:
        _fail(str(e))
    for s in frozen:
        typer.echo(f"Frozen: snapshot {s.id} of {s.source} ({s.record_count} records).")


@snapshot_app.command("frozen")
def snapshot_frozen() -> None:
    """Show the frozen baseline."""
    with _app_engine().connect() as conn:
        frozen = frozen_snapshots(conn)
    if not frozen:
        typer.echo("No frozen baseline yet.")
    for s in frozen:
        typer.echo(f"Snapshot {s.id} of {s.source}: {s.record_count} records, {s.content_hash}")


@app.command("seed")
def seed() -> None:
    """Seed proposed catalog values from the frozen snapshots (design §5.6)."""
    try:
        mapping = load_mapping(get_settings().mapping_path)
        report = stages.seed(_app_engine(), mapping)
    except (MappingError, SeedError) as e:
        _fail(str(e))
    typer.echo(f"Seeded with mapping version {report['mapping_version']}.")
    for kind, count in report["created"].items():
        typer.echo(f"  {kind}: {count} created")
    typer.echo(f"  values: {sum(report['values'].values())} proposed, "
               f"{report['already_present']} already present")
    for reason, info in report["skipped"].items():
        typer.secho(f"  skipped {reason}: {info['count']}", fg=typer.colors.YELLOW)
    for check, count in report["checks_failed"].items():
        typer.secho(f"  check failed {check}: {count}", fg=typer.colors.YELLOW)


@app.command("categories")
def categories(
    path: Annotated[Path, typer.Option(help="The category list.")] = category_list.DEFAULT_PATH,
) -> None:
    """Rename categories to the category list's names (spec FR-25, design §6.1)."""
    try:
        vocabulary = category_list.load(path)
    except (OSError, category_list.VocabularyError) as e:
        _fail(str(e))
    r = stages.categories(_app_engine(), vocabulary)
    if r.get("unchanged"):
        typer.echo(f"Categories already match list version {r['vocabulary_version']} "
                   f"({r['values']} values).")
    else:
        typer.echo(f"List version {r['vocabulary_version']}: {r['renamed']} of {r['values']} "
                   "values renamed.")
    typer.echo(f"  curator values kept as they are: {r['curator_values_kept']}")
    for what in ("source", "curator"):
        tags = r[f"unknown_{what}_tags"]
        if tags:
            typer.secho(f"  {what} tags not on the list: " + ", ".join(
                f"{t} ({n})" for t, n in tags.items()), fg=typer.colors.YELLOW)


@app.command("grade")
def grade() -> None:
    """Grade every song: text golden or not golden, with reasons and the priority score
    (design §13). Run before the publish; a rerun writes nothing new."""
    r = stages.grade(_app_engine())
    typer.echo(f"{r['graded']} songs graded: {r['grade_rows']} grade rows added, "
               f"{r['scores_written']} scores written, {r['scores_removed']} removed.")
    for scope, row in r["buckets"].items():
        typer.echo(f"  {scope}: " + ", ".join(f"{k} {v}" for k, v in row.items()))


@app.command("publish")
def publish(
    path: Annotated[Path, typer.Option(help="The category list.")] = category_list.DEFAULT_PATH,
) -> None:
    """Publish the reviewed songs for the music player (music player plan §5)."""
    try:
        vocabulary = category_list.load(path)
    except (OSError, category_list.VocabularyError) as e:
        _fail(str(e))
    r = stages.publish(_app_engine(), vocabulary, get_settings().publish_change_log)
    if r.get("unchanged"):
        typer.echo(f"Nothing changed: {r['published']} songs published.")
    else:
        typer.echo(f"{r['published']} songs published: {r['added']} added, {r['changed']} "
                   f"changed, {r['removed']} removed.")
    for what, label in (("matched_by_name", "matched by name (check)"),
                        ("unlinked", "not linked")):
        if r[what]:
            typer.secho(f"  {len(r[what])} names {label}: " + "; ".join(r[what]),
                        fg=typer.colors.YELLOW)



@names_app.command("queue")
def names_queue(
    path: Annotated[Path, typer.Option(help="The category list.")] = category_list.DEFAULT_PATH,
) -> None:
    """Create name-link items for typed names the publish could not link (design §11.7).
    Run after each publish; a rerun creates nothing new."""
    try:
        vocabulary = category_list.load(path)
    except (OSError, category_list.VocabularyError) as e:
        _fail(str(e))
    r = stages.names_queue(_app_engine(), vocabulary)
    typer.echo(f"{r['created']} name-link items created ({r['names']} names need a link; "
               f"the rest already have an item).")


@people_app.command("queue")
def people_queue() -> None:
    """Create person checks for unconfirmed people on focus songs that are not golden
    (design \u00a713). Run after the grader; a rerun creates nothing new."""
    r = stages.people_queue(_app_engine())
    typer.echo(f"{r['created']} person checks created, {r['refreshed']} refreshed, "
               f"{r['superseded']} closed as no longer needed ({r['people']} people to check; "
               f"{r['waiting_people']} on songs that wait only for people).")


@songs_app.command("queue")
def songs_queue() -> None:
    """Create song reviews for focus songs that are not golden and have an attribute to ask
    (spec FR-41). Run after the people queue; a rerun creates nothing new."""
    r = stages.songs_queue(_app_engine())
    typer.echo(f"{r['created']} song reviews created, {r['refreshed']} refreshed, "
               f"{r['superseded']} closed as no longer needed ({r['songs']} songs to review: "
               f"{r['popular']} popular, {r['long_tail']} long-tail; {r['in_baseline']} wait "
               f"for their baseline record; {r['left_out']} left out, only unknowns remain).")


def _password() -> str:
    return typer.prompt("Password", hide_input=True, confirmation_prompt=True)


@curator_app.command("add")
def curator_add(
    name: str,
    role: Annotated[str, typer.Option(help="curator or adjudicator.")] = "curator",
) -> None:
    """Create a curator account. Prompts for the password."""
    from verimu.catalog.review import auth

    password = _password()
    try:
        with _app_engine().begin() as conn:
            auth.add_curator(conn, name, password, role)
    except auth.AccountError as e:
        _fail(str(e))
    typer.echo(f"Curator {name} created.")


@curator_app.command("password")
def curator_password(name: str) -> None:
    """Set a new password for a curator. Prompts for it."""
    from verimu.catalog.review import auth

    password = _password()
    try:
        with _app_engine().begin() as conn:
            auth.set_password(conn, name, password)
    except auth.AccountError as e:
        _fail(str(e))
    typer.echo(f"Password of {name} changed.")


@curator_app.command("disable")
def curator_disable(name: str) -> None:
    """Deactivate an account. Its decisions stay attributed to it."""
    from verimu.catalog.review import auth

    try:
        with _app_engine().begin() as conn:
            auth.set_active(conn, name, False)
    except auth.AccountError as e:
        _fail(str(e))
    typer.echo(f"Curator {name} disabled.")


@curator_app.command("enable")
def curator_enable(name: str) -> None:
    """Reactivate an account."""
    from verimu.catalog.review import auth

    try:
        with _app_engine().begin() as conn:
            auth.set_active(conn, name, True)
    except auth.AccountError as e:
        _fail(str(e))
    typer.echo(f"Curator {name} enabled.")


@curator_app.command("list")
def curator_list() -> None:
    """List curator accounts."""
    from verimu.catalog.review import auth

    with _app_engine().connect() as conn:
        for c in auth.list_curators(conn):
            typer.echo(f"{c.name:24} {c.role:12} {'active' if c.active else 'disabled'}")


@app.command("serve")
def serve(
    host: Annotated[str, typer.Option(help="Address to listen on: the server's LAN address.")]
    = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port.")] = 8000,
) -> None:
    """Run the curator app (design \u00a711). LAN only: never expose it to the internet."""
    import uvicorn

    from verimu.catalog.review.app import create_app

    settings = get_settings()
    if not settings.session_secret:
        _fail("VERIMU_SESSION_SECRET is not set. Generate one with: "
              "python -c 'import secrets; print(secrets.token_urlsafe(32))'")
    raw_columns = {}
    if settings.mapping_path.exists():
        raw_columns = load_mapping(settings.mapping_path, require_reviewed=False).columns
    uvicorn.run(create_app(_app_engine(), settings.session_secret, raw_columns),
                host=host, port=port, proxy_headers=False)
