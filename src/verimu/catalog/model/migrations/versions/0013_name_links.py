"""Name links: a reviewer links a typed name to a catalog person or album (design §11.7;
slice 15)."""

from pathlib import Path

from alembic import op

revision = "0013"
down_revision = "0012"


def upgrade() -> None:
    # Multi-statement SQL with no parameters: run it on the driver connection, inside the
    # migration's transaction, so psycopg neither splits nor interpolates it.
    op.get_bind().connection.driver_connection.execute(
        Path(__file__).with_suffix(".sql").read_text()
    )


def downgrade() -> None:
    raise NotImplementedError("The catalog DB is append-only; migrations are not reversed.")
