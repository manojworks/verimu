"""Top-level `verimu` command. Each package mounts its commands as a group."""

import typer

from verimu.catalog.cli import app as catalog_app
from verimu.player.cli import app as player_app

app = typer.Typer(no_args_is_help=True, help="Verimu command-line tools.")
app.add_typer(catalog_app, name="catalog")
app.add_typer(player_app, name="player")
