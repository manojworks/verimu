"""Settings for the catalog package, read from VERIMU_* environment variables or `.env`."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VERIMU_", env_file=".env", extra="ignore")

    catalog_db_url: str | None = None
    """Catalog DB as the application role (no UPDATE or DELETE on history tables)."""

    catalog_owner_db_url: str | None = None
    """Catalog DB as the owner role. Used only to run migrations."""

    source_db_url: str | None = None
    """Source database, read-only account."""

    lyrics_roman_dir: Path | None = None
    lyrics_devanagari_dir: Path | None = None

    session_secret: str | None = None
    """Signs the curator app's session cookie (design §11.4). Keep it secret; changing it
    logs everyone out."""

    youtube_api_key: str | None = None
    """YouTube Data API key, public data only (design §14.1). Keep it secret."""

    publish_change_log: bool = True
    """Write `published.song_change` on every publish (music player plan §8, 2). On for
    testing; may be turned off in production."""

    mapping_path: Path = Path("config/source_mapping.yaml")
    """Column-to-field mapping for the source database (design §4, G-7)."""


@lru_cache
def get_settings() -> Settings:
    return Settings()
