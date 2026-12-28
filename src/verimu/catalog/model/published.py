"""SQLAlchemy Core definitions of the published schema (migration 0011; music player plan
§5.1). The migration is the source of truth; a database test checks that the two agree."""

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Integer,
    MetaData,
    SmallInteger,
    Table,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR

SCHEMA = "published"
metadata = MetaData(schema=SCHEMA)

film = Table(
    "film", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("catalog_album_id", BigInteger),
    Column("name_key", Text, nullable=False),
    Column("name_en", Text),
    Column("name_dn", Text),
    Column("album_type", Text),
    Column("linked", Boolean, nullable=False),
)

person = Table(
    "person", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("catalog_person_id", BigInteger),
    Column("name_key", Text, nullable=False),
    Column("name_en", Text),
    Column("name_dn", Text),
    Column("linked", Boolean, nullable=False),
)

category = Table(
    "category", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("name", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("position", SmallInteger, nullable=False),
)

song = Table(
    "song", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("title_en", Text),
    Column("title_dn", Text),
    Column("film_id", BigInteger),
    Column("release_year", SmallInteger),
    Column("status", Text, nullable=False),
    Column("reviewed_at", DateTime(timezone=True), nullable=False),
    Column("published_at", DateTime(timezone=True), nullable=False),
    Column("publish_run", BigInteger, nullable=False),
)

song_credit = Table(
    "song_credit", metadata,
    Column("song_id", BigInteger, primary_key=True),
    Column("role", Text, primary_key=True),
    Column("position", SmallInteger, primary_key=True),
    Column("person_id", BigInteger, nullable=False),
)

song_category = Table(
    "song_category", metadata,
    Column("song_id", BigInteger, primary_key=True),
    Column("category_id", BigInteger, primary_key=True),
)

song_lyrics = Table(
    "song_lyrics", metadata,
    Column("song_id", BigInteger, primary_key=True),
    Column("script", Text, primary_key=True),
    Column("text", Text),
    Column("verdict", Text, nullable=False),
    Column("problem", Text),
)

song_search = Table(
    "song_search", metadata,
    Column("song_id", BigInteger, primary_key=True),
    Column("keys", Text, nullable=False),
    Column("title_keys", Text, nullable=False),
    Column("lyrics", TSVECTOR),
    Column("views", BigInteger),
    Column("list_score", Integer),
)

song_attribute = Table(
    "song_attribute", metadata,
    Column("song_id", BigInteger, primary_key=True),
    Column("attribute", Text, primary_key=True),
    Column("origin", Text, nullable=False),
    Column("answer", Text),
    Column("evidence_kind", Text),
    Column("decided_at", DateTime(timezone=True)),
    Column("value", JSONB(none_as_null=True)),
    Column("matches", JSONB(none_as_null=True)),
    Column("source_value", JSONB(none_as_null=True)),
)

song_change = Table(
    "song_change", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("song_id", BigInteger, nullable=False),
    Column("attribute", Text, nullable=False),
    Column("old_value", JSONB(none_as_null=True)),
    Column("new_value", JSONB(none_as_null=True)),
    Column("reason", Text, nullable=False),
    Column("run_id", BigInteger, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

summary = Table(
    "summary", metadata,
    Column("id", SmallInteger, primary_key=True),
    Column("catalog_songs", Integer, nullable=False),
    Column("catalog_popular", Integer, nullable=False),
    Column("catalog_long_tail", Integer, nullable=False),
    Column("reviewed", Integer, nullable=False),
    Column("reviewed_popular", Integer, nullable=False),
    Column("reviewed_long_tail", Integer, nullable=False),
    Column("run_id", BigInteger, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
"""One row of catalog counts for the player's internal view (migration 0012)."""

PROJECTION_TABLES: tuple[str, ...] = (
    "film", "person", "category", "song", "song_credit", "song_category", "song_lyrics",
    "song_search", "song_attribute", "summary",
)
"""Rebuilt from the catalog by the sync; the app role may update them."""

DELETABLE_TABLES: tuple[str, ...] = (
    "song", "song_credit", "song_category", "song_lyrics", "song_search", "song_attribute",
)
"""The sync may delete these rows. People, films and categories are never deleted."""

HISTORY_TABLES: tuple[str, ...] = ("song_change",)
