"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
"""

from pathlib import Path

from alembic import op

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}


def upgrade() -> None:
    # Multi-statement SQL with no parameters: run it on the driver connection, inside the
    # migration's transaction, so psycopg neither splits nor interpolates it.
    op.get_bind().connection.driver_connection.execute(
        Path(__file__).with_suffix(".sql").read_text()
    )


def downgrade() -> None:
    raise NotImplementedError("The catalog DB is append-only; migrations are not reversed.")
