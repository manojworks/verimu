"""Settings for the player, read from VERIMU_PLAYER_* environment variables or `.env`."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VERIMU_PLAYER_", env_file=".env",
                                      extra="ignore")

    db_url: str | None = None
    """Catalog DB as `verimu_reader`: SELECT on the published schema only (plan §3)."""

    internal: bool = False
    """Allow the internal view (plan §7.1). Off in production: the API then never returns
    the internal fields, whatever the request asks."""


@lru_cache
def get_settings() -> Settings:
    return Settings()
