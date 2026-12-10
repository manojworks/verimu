"""The `verimu catalog` command group."""

import json
from typing import Annotated

import typer

from verimu.catalog import db
from verimu.catalog.config import get_settings
from verimu.catalog.registry import parameters, sources

app = typer.Typer(no_args_is_help=True, help="Build and curate the golden catalog.")
db_app = typer.Typer(no_args_is_help=True, help="Catalog DB administration.")
source_app = typer.Typer(no_args_is_help=True, help="Source registry (FR-02).")
params_app = typer.Typer(no_args_is_help=True, help="Parameter sets (spec §10).")
app.add_typer(db_app, name="db")
app.add_typer(source_app, name="source")
app.add_typer(params_app, name="params")

EvidenceOpt = Annotated[str, typer.Option("--evidence", help="Why the change is made.")]
ByOpt = Annotated[str, typer.Option("--by", help="Who makes the change.")]


def _tier(value: str | None) -> int | None:
    if value is None or value.lower() in ("none", "n/a"):
        return None
    return int(value)


def _app_engine():
    return db.make_engine(get_settings().catalog_db_url)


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
