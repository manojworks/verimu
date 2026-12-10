"""Parameter sets (spec §10, design §5.4). A change is a new set; old sets never change."""

from typing import Any

from sqlalchemy import Connection, insert, select

from verimu.catalog.model.tables import parameter_set


def current_parameter_set(conn: Connection) -> tuple[int, dict[str, Any]]:
    """The newest parameter set: (id, values)."""
    row = conn.execute(
        select(parameter_set.c.id, parameter_set.c["values"])
        .order_by(parameter_set.c.id.desc())
        .limit(1)
    ).one()
    return row.id, row[1]


def add_parameter_set(conn: Connection, values: dict[str, Any], note: str) -> int:
    """Store a new parameter set and return its id."""
    if not note.strip():
        raise ValueError("A parameter set needs a note saying why it changed.")
    return conn.execute(
        insert(parameter_set).values(values=values, note=note).returning(parameter_set.c.id)
    ).scalar_one()
