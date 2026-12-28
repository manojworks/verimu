"""`verimu player`: run the music player (intent/music-player/plan.md)."""

from typing import Annotated

import typer

from verimu.player.config import get_settings

app = typer.Typer(no_args_is_help=True, help="The music player (plan: intent/music-player).")


@app.command("serve")
def serve(
    host: Annotated[str, typer.Option(help="Address to listen on: the server's LAN address.")]
    = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port.")] = 8770,
) -> None:
    """Run the player's API. Home network only: never expose it to the internet (plan §8, 5)."""
    import uvicorn

    from verimu.player.app import create_app, make_engine

    settings = get_settings()
    if not settings.db_url:
        typer.echo("VERIMU_PLAYER_DB_URL is not set: the catalog DB as verimu_reader.",
                   err=True)
        raise typer.Exit(1)
    uvicorn.run(create_app(make_engine(settings.db_url), settings.internal),
                host=host, port=port, proxy_headers=False)
