"""Popularity lists, parameter set 2 and segments (design §14.1, D-1 step 2)."""

from pathlib import Path

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    # Multi-statement SQL with no parameters: run it on the driver connection, inside the
    # migration's transaction, so psycopg neither splits nor interpolates it.
    op.get_bind().connection.driver_connection.execute(
        Path(__file__).with_suffix(".sql").read_text()
    )


def downgrade() -> None:
    raise NotImplementedError("The catalog DB is append-only; migrations are not reversed.")
