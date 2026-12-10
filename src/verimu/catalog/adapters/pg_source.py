"""The `pg_source` adapter (design §4): copies the source database's song tables into a
snapshot. The source is only ever read, through a read-only account and a read-only,
REPEATABLE READ transaction, so the copy is consistent even if the source changes meanwhile.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, Engine, create_engine, text

ADAPTER_VERSION = "pg_source-1"
SOURCE_NAME = "source_postgresql"


def make_source_engine(url: str) -> Engine:
    """An engine whose sessions are read-only by default, as a second guard."""
    return create_engine(url, connect_args={"options": "-c default_transaction_read_only=on"})


@dataclass(frozen=True)
class TableName:
    schema: str
    name: str

    @classmethod
    def parse(cls, qualified: str) -> "TableName":
        schema, _, name = qualified.rpartition(".")
        return cls(schema or "public", name)

    def __str__(self) -> str:
        return f"{self.schema}.{self.name}"


def primary_key(conn: Connection, table: TableName) -> list[str]:
    rows = conn.execute(text("""
        SELECT a.attname
        FROM pg_index i
        JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey)
        WHERE i.indrelid = CAST(:t AS regclass) AND i.indisprimary
        ORDER BY array_position(i.indkey, a.attnum)
    """), {"t": f'"{table.schema}"."{table.name}"'}).scalars().all()
    if not rows:
        raise ValueError(f"{table} has no primary key; records need a stable key.")
    return list(rows)


def read_only_snapshot_connection(engine: Engine) -> Connection:
    """A connection in a REPEATABLE READ, READ ONLY transaction (caller closes it)."""
    conn = engine.connect().execution_options(isolation_level="REPEATABLE READ")
    conn.exec_driver_sql("SET TRANSACTION READ ONLY")
    return conn


def iter_records(conn: Connection, tables: list[TableName]) -> Iterator[tuple[str, Any]]:
    """Yield (key, row) for every row of every table, ordered by table and primary key.

    The key is "schema.table:pk", with the parts of a composite key joined by "|".
    """
    quote = conn.dialect.identifier_preparer.quote
    for table in tables:
        pk = primary_key(conn, table)
        order = ", ".join(quote(c) for c in pk)
        result = conn.execution_options(stream_results=True, yield_per=1000).execute(
            text(f"SELECT * FROM {quote(table.schema)}.{quote(table.name)} ORDER BY {order}")
        )
        for row in result:
            data = dict(row._mapping)
            key = "|".join(str(data[c]) for c in pk)
            yield f"{table}:{key}", data
