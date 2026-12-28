"""The player's read API (music player plan §6; slice P2). JSON only; no logins while it
is on the home network (§8, 5).

`?internal=true` adds the internal view's fields, but only when the server allows it
(`VERIMU_PLAYER_INTERNAL`, plan §7.1). Otherwise the parameter is ignored.
"""

from collections.abc import Iterator
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Path, Query
from sqlalchemy import Connection, Engine, create_engine

from verimu.player import queries

SCHEMA = "published"
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


def make_engine(url: str) -> Engine:
    """Read-only connections that see the published schema (and pg_trgm, installed there)."""
    return create_engine(url, connect_args={
        "options": f"-c search_path={SCHEMA} -c default_transaction_read_only=on"})


def create_app(engine: Engine, internal_allowed: bool = False) -> FastAPI:
    app = FastAPI(title="Verimu player", docs_url="/api/docs", openapi_url="/api/openapi.json",
                  redoc_url=None)

    def conn() -> Iterator[Connection]:
        with engine.connect() as c:
            yield c

    Conn = Annotated[Connection, Depends(conn)]

    def view(internal: bool = False) -> bool:
        return internal_allowed and internal

    Internal = Annotated[bool, Depends(view)]

    def found(value):
        if value is None:
            raise HTTPException(404, "Not found")
        return value

    @app.get("/api/config")
    def config() -> dict:
        return {"internal_available": internal_allowed}

    @app.get("/api/home")
    def home(c: Conn, internal: Internal) -> dict:
        return queries.home(c, internal)

    @app.get("/api/search")
    def search(c: Conn, internal: Internal, q: str = "",
               type: Literal["all", "songs", "artists", "films", "lyrics"] = "all",
               limit: Limit = 20) -> dict:
        return queries.search(c, q, type, limit, internal)

    @app.get("/api/songs/{song_id}")
    def song(c: Conn, internal: Internal, song_id: int) -> dict:
        return found(queries.song(c, song_id, internal))

    @app.get("/api/people/{person_id}")
    def person(c: Conn, internal: Internal, person_id: int) -> dict:
        return found(queries.person(c, person_id, internal))

    @app.get("/api/films/{film_id}")
    def film(c: Conn, internal: Internal, film_id: int) -> dict:
        return found(queries.film(c, film_id, internal))

    @app.get("/api/categories")
    def categories(c: Conn) -> list:
        return queries.categories(c)

    @app.get("/api/categories/{category_id}")
    def category(c: Conn, internal: Internal, category_id: int, limit: Limit = 50,
                 offset: Offset = 0) -> dict:
        return found(queries.category(c, category_id, limit, offset, internal))

    @app.get("/api/decades")
    def decades(c: Conn) -> list:
        return queries.decades(c)

    @app.get("/api/decades/{start}")
    def decade(c: Conn, internal: Internal,
               start: Annotated[int, Path(ge=1900, le=2100, multiple_of=10)],
               limit: Limit = 50, offset: Offset = 0) -> dict:
        return queries.decade(c, start, limit, offset, internal)

    return app
