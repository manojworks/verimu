"""Database engines and migrations for the catalog DB."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine

SCHEMA = "catalog"
MIGRATIONS_DIR = Path(__file__).parent / "model" / "migrations"


def make_engine(url: str) -> Engine:
    """An engine whose connections use the catalog schema."""
    return create_engine(url, connect_args={"options": f"-c search_path={SCHEMA}"})


def upgrade(owner_url: str, revision: str = "head") -> None:
    """Run migrations as the owner role."""
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.attributes["url"] = owner_url
    command.upgrade(config, revision)
