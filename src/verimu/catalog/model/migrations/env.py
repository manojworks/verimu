"""Alembic environment: runs migrations online, as the owner role, in schema `catalog`."""

from alembic import context
from sqlalchemy import create_engine, text

from verimu.catalog.db import SCHEMA

url = context.config.attributes["url"]
engine = create_engine(url)

with engine.connect() as connection:
    connection.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
    connection.commit()
    context.configure(
        connection=connection,
        version_table_schema=SCHEMA,
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
