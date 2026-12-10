"""Source registry (FR-02, design §4). Every change appends a row to source_history."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, insert, select, update

from verimu.catalog.model.tables import source, source_history

UNCHANGED: Any = object()
"""Marker for "leave this attribute as it is" in set_source."""


class RegistryError(ValueError):
    """A registry change was refused."""


@dataclass(frozen=True)
class Source:
    id: int
    name: str
    tier: int | None
    independence_group: str
    usage_notes: str


def _row_to_source(row) -> Source:
    return Source(row.id, row.name, row.tier, row.independence_group, row.usage_notes)


def _require(evidence: str, changed_by: str) -> None:
    if not evidence.strip():
        raise RegistryError("Every registry change needs evidence.")
    if not changed_by.strip():
        raise RegistryError("Every registry change needs the name of who made it.")


def _check_tier(tier: int | None) -> None:
    if tier is not None and tier not in (1, 2, 3):
        raise RegistryError("Tier must be 1, 2, 3 or none.")


def list_sources(conn: Connection) -> list[Source]:
    rows = conn.execute(select(source).order_by(source.c.id))
    return [_row_to_source(r) for r in rows]


def get_source(conn: Connection, name: str) -> Source:
    row = conn.execute(select(source).where(source.c.name == name)).one_or_none()
    if row is None:
        raise RegistryError(f"No source named {name!r}.")
    return _row_to_source(row)


def add_source(
    conn: Connection,
    *,
    name: str,
    tier: int | None,
    independence_group: str,
    usage_notes: str = "",
    evidence: str,
    changed_by: str,
) -> Source:
    _require(evidence, changed_by)
    _check_tier(tier)
    if not name.strip() or not independence_group.strip():
        raise RegistryError("A source needs a name and an independence group.")
    if conn.execute(select(source.c.id).where(source.c.name == name)).first():
        raise RegistryError(f"A source named {name!r} already exists.")
    row = conn.execute(
        insert(source)
        .values(name=name, tier=tier, independence_group=independence_group,
                usage_notes=usage_notes)
        .returning(source)
    ).one()
    conn.execute(insert(source_history).values(
        source_id=row.id,
        change={"action": "add", "tier": tier, "independence_group": independence_group,
                "usage_notes": usage_notes},
        evidence=evidence,
        changed_by=changed_by,
    ))
    return _row_to_source(row)


def set_source(
    conn: Connection,
    name: str,
    *,
    tier: int | None = UNCHANGED,
    independence_group: str = UNCHANGED,
    usage_notes: str = UNCHANGED,
    evidence: str,
    changed_by: str,
) -> Source:
    _require(evidence, changed_by)
    current = get_source(conn, name)
    changes: dict[str, Any] = {}
    if tier is not UNCHANGED:
        _check_tier(tier)
        changes["tier"] = tier
    if independence_group is not UNCHANGED:
        if not independence_group.strip():
            raise RegistryError("The independence group cannot be empty.")
        changes["independence_group"] = independence_group
    if usage_notes is not UNCHANGED:
        changes["usage_notes"] = usage_notes
    changes = {k: v for k, v in changes.items() if getattr(current, k) != v}
    if not changes:
        raise RegistryError("Nothing to change.")
    row = conn.execute(
        update(source).where(source.c.id == current.id).values(**changes).returning(source)
    ).one()
    conn.execute(insert(source_history).values(
        source_id=current.id,
        change={"action": "set", **changes,
                "previous": {k: getattr(current, k) for k in changes}},
        evidence=evidence,
        changed_by=changed_by,
    ))
    return _row_to_source(row)


def history(conn: Connection, name: str) -> list[dict]:
    current = get_source(conn, name)
    rows = conn.execute(
        select(source_history)
        .where(source_history.c.source_id == current.id)
        .order_by(source_history.c.id)
    )
    return [dict(r._mapping) for r in rows]
