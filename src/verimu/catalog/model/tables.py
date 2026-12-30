"""SQLAlchemy Core table definitions for the catalog DB.

The migrations (model/migrations/versions/*.sql) are the source of truth for the schema,
including triggers and grants. These definitions mirror them for queries; a database test
checks that the two agree.
"""

from sqlalchemy import (
    ARRAY,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    Numeric,
    SmallInteger,
    Table,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB

from verimu.catalog.db import SCHEMA

metadata = MetaData(schema=SCHEMA)


def _ts(name: str = "created_at", nullable: bool = False) -> Column:
    return Column(name, DateTime(timezone=True), nullable=nullable)


def _run() -> Column:
    return Column("run_id", BigInteger, ForeignKey("pipeline_run.id"))


def _decision() -> Column:
    return Column("decision_id", BigInteger, ForeignKey("decision.id"))


parameter_set = Table(
    "parameter_set", metadata,
    Column("id", Integer, primary_key=True),
    Column("values", JSONB, nullable=False),
    Column("note", Text, nullable=False),
    _ts(),
)

pipeline_run = Table(
    "pipeline_run", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("stage", Text, nullable=False),
    Column("code_sha", Text, nullable=False),
    Column("parameter_set_id", Integer, ForeignKey("parameter_set.id"), nullable=False),
    Column("snapshot_ids", ARRAY(BigInteger), nullable=False),
    Column("model_versions", JSONB, nullable=False),
    _ts("started_at"),
    _ts("finished_at", nullable=True),
    Column("status", Text, nullable=False),
    Column("report", JSONB, nullable=False),
)

source = Table(
    "source", metadata,
    Column("id", Integer, primary_key=True),
    Column("name", Text, nullable=False, unique=True),
    Column("tier", SmallInteger),
    Column("independence_group", Text, nullable=False),
    Column("usage_notes", Text, nullable=False),
    _ts(),
)

source_history = Table(
    "source_history", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("source_id", Integer, ForeignKey("source.id"), nullable=False),
    Column("change", JSONB, nullable=False),
    Column("evidence", Text, nullable=False),
    Column("changed_by", Text, nullable=False),
    _ts(),
)

source_snapshot = Table(
    "source_snapshot", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("source_id", Integer, ForeignKey("source.id"), nullable=False),
    _run(),
    _ts("taken_at"),
    Column("adapter_version", Text, nullable=False),
    Column("record_count", Integer),
    Column("content_hash", Text),
    _ts("closed_at", nullable=True),
)

source_record = Table(
    "source_record", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("snapshot_id", BigInteger, ForeignKey("source_snapshot.id"), nullable=False),
    Column("source_record_key", Text, nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("content_hash", Text, nullable=False),
)

snapshot_freeze = Table(
    "snapshot_freeze", metadata,
    Column("snapshot_id", BigInteger, ForeignKey("source_snapshot.id"), primary_key=True),
    _ts("frozen_at"),
    _run(),
)

curator = Table(
    "curator", metadata,
    Column("id", Integer, primary_key=True),
    Column("name", Text, nullable=False, unique=True),
    Column("password_hash", Text, nullable=False),
    Column("role", Text, nullable=False),
    Column("active", Boolean, nullable=False),
    _ts(),
)

review_item = Table(
    "review_item", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("kind", Text, nullable=False),
    Column("band", SmallInteger, nullable=False),
    Column("target", JSONB, nullable=False),
    Column("is_core", Boolean, nullable=False),
    Column("records_affected", Integer, nullable=False),
    Column("segment", Text),
    Column("created_by_run", BigInteger, ForeignKey("pipeline_run.id")),
    Column("created_by_curator", Integer, ForeignKey("curator.id")),
    Column("state", Text, nullable=False),
    _ts(),
    _ts("closed_at", nullable=True),
)

decision = Table(
    "decision", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("review_item_id", BigInteger, ForeignKey("review_item.id"), nullable=False),
    Column("curator_id", Integer, ForeignKey("curator.id"), nullable=False),
    Column("action", Text, nullable=False),
    Column("evidence_kind", Text, nullable=False),
    Column("citation", Text),
    Column("citation_url", Text),
    Column("justification", Text),
    Column("seconds_spent", Integer, nullable=False),
    Column("seconds_capped", Boolean, nullable=False),
    Column("single_reviewer", Boolean, nullable=False),
    _ts(),
)


def _entity(name: str) -> Table:
    return Table(
        name, metadata,
        Column("id", BigInteger, primary_key=True),
        _run(),
        _decision(),
        _ts(),
    )


recording = _entity("recording")
work = _entity("work")
album = _entity("album")
person = _entity("person")

field_value = Table(
    "field_value", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("entity_type", Text, nullable=False),
    Column("entity_id", BigInteger, nullable=False),
    Column("field", Text, nullable=False),
    Column("script", Text),
    Column("value", JSONB),
    Column("status", Text, nullable=False),
    Column("confidence", Numeric(5, 4)),
    Column("method", Text, nullable=False),
    Column("method_version", Text, nullable=False),
    _run(),
    _decision(),
    Column("supersedes_id", BigInteger, ForeignKey("field_value.id"), unique=True),
    _ts(),
)

field_value_source = Table(
    "field_value_source", metadata,
    Column("field_value_id", BigInteger, ForeignKey("field_value.id"), primary_key=True),
    Column("source_record_id", BigInteger, ForeignKey("source_record.id"), primary_key=True),
    Column("role", Text, primary_key=True),
)

field_value_check = Table(
    "field_value_check", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("field_value_id", BigInteger, ForeignKey("field_value.id"), nullable=False),
    Column("check_name", Text, nullable=False),
    Column("result", Text, nullable=False),
    Column("evidence", JSONB, nullable=False),
    _run(),
    _ts(),
)

merge_event = Table(
    "merge_event", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("entity_type", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("survivor_id", BigInteger, nullable=False),
    Column("merged_ids", ARRAY(BigInteger), nullable=False),
    Column("confidence", Numeric(5, 4)),
    Column("evidence", JSONB, nullable=False),
    _run(),
    _decision(),
    _ts(),
)

grade = Table(
    "grade", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("recording_id", BigInteger, ForeignKey("recording.id"), nullable=False),
    Column("grade", Text),  # text_golden, golden, not_golden; None: left out (not a song)
    Column("reasons", JSONB, nullable=False),
    Column("score", Numeric(5, 4)),
    Column("parameter_set_id", Integer, ForeignKey("parameter_set.id")),
    _run(),
    _decision(),
    _ts(),
)

song_priority = Table(
    "song_priority", metadata,
    Column("recording_id", BigInteger, ForeignKey("recording.id"), primary_key=True),
    Column("readiness", Numeric(5, 4), nullable=False),
    Column("popularity", Numeric(5, 4), nullable=False),
    Column("audio", Numeric(5, 4), nullable=False),
    Column("score", Numeric(5, 4), nullable=False),
    Column("parameter_set_id", Integer, ForeignKey("parameter_set.id"), nullable=False),
    _run(),
    _decision(),
    _ts("updated_at"),
)
"""The current priority score of each focus song that is not golden (design §13, migration
0014). A working table, rebuilt by the grader; not history."""

baseline_sample = Table(
    "baseline_sample", metadata,
    Column("id", Integer, primary_key=True),
    Column("kind", Text, nullable=False),
    Column("seed", BigInteger, nullable=False),
    Column("parameter_set_id", Integer, ForeignKey("parameter_set.id"), nullable=False),
    _run(),
    _ts("drawn_at"),
)

baseline_member = Table(
    "baseline_member", metadata,
    Column("sample_id", Integer, ForeignKey("baseline_sample.id"), primary_key=True),
    Column("recording_id", BigInteger, ForeignKey("recording.id"), primary_key=True),
    Column("source_record_id", BigInteger, ForeignKey("source_record.id"), nullable=False),
    Column("segment", Text, nullable=False),
    Column("decade", Integer),
    Column("review_item_id", BigInteger, ForeignKey("review_item.id"), nullable=False),
)

baseline_label = Table(
    "baseline_label", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("sample_id", Integer, nullable=False),
    Column("recording_id", BigInteger, nullable=False),
    Column("field", Text, nullable=False),
    Column("value", JSONB),
    Column("decision_id", BigInteger, ForeignKey("decision.id"), nullable=False),
    _ts(),
)

popularity_match = Table(
    "popularity_match", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("list_entry_record_id", BigInteger, ForeignKey("source_record.id"), nullable=False),
    Column("recording_id", BigInteger, ForeignKey("recording.id"), nullable=False),
    Column("score", Numeric(5, 4)),
    _run(),
    _decision(),
    _ts(),
)

popularity = Table(
    "popularity", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("run_id", BigInteger, ForeignKey("pipeline_run.id"), nullable=False),
    Column("recording_id", BigInteger, ForeignKey("recording.id"), nullable=False),
    Column("song_id", BigInteger, ForeignKey("recording.id"), nullable=False),
    Column("is_original", Boolean, nullable=False),
    Column("decade", Text, nullable=False),
    Column("views", BigInteger),
    Column("list_score", Integer, nullable=False),
    Column("lists", ARRAY(Text), nullable=False),
    Column("popular_by_views", Boolean, nullable=False),
    Column("popular_by_lists", Boolean, nullable=False),
    Column("segment", Text, nullable=False),
    _ts(),
)
"""One row per recording per segment run (design §14.1, migration 0008)."""

focus_set = Table(
    "focus_set", metadata,
    Column("id", Integer, primary_key=True),
    Column("version", Integer, nullable=False),
    Column("rules", JSONB, nullable=False),
    Column("seed", BigInteger, nullable=False),
    Column("parameter_set_id", Integer, ForeignKey("parameter_set.id"), nullable=False),
    Column("reason", Text, nullable=False),
    Column("run_id", BigInteger, ForeignKey("pipeline_run.id"), nullable=False),
    _ts(),
)
"""One row per focus-set version (design §14.2, migration 0009)."""

focus_member = Table(
    "focus_member", metadata,
    Column("focus_set_id", Integer, ForeignKey("focus_set.id"), primary_key=True),
    Column("recording_id", BigInteger, ForeignKey("recording.id"), primary_key=True),
    Column("reason", Text, nullable=False),
)

entity_origin = Table(
    "entity_origin", metadata,
    Column("entity_type", Text, primary_key=True),
    Column("natural_key", Text, primary_key=True),
    Column("entity_id", BigInteger, nullable=False),
    Column("run_id", BigInteger, ForeignKey("pipeline_run.id"), nullable=False),
    _ts(),
)

comparison_key = Table(
    "comparison_key", metadata,
    Column("field_value_id", BigInteger, ForeignKey("field_value.id"), primary_key=True),
    Column("key_version", Text, primary_key=True),
    Column("key", Text, nullable=False),
    _ts(),
)

review_timer = Table(
    "review_timer", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("review_item_id", BigInteger, ForeignKey("review_item.id"), nullable=False),
    Column("curator_id", Integer, ForeignKey("curator.id"), nullable=False),
    _ts("opened_at"),
    _ts("last_beat_at"),
    Column("seconds", Integer, nullable=False),
    Column("capped", Boolean, nullable=False),
    _decision(),
)

view_check = Table(
    "view_check", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("review_item_id", BigInteger, ForeignKey("review_item.id"), nullable=False),
    Column("recording_id", BigInteger, ForeignKey("recording.id"), nullable=False),
    Column("automated_views", BigInteger, nullable=False),
    Column("automated_uploads", JSONB, nullable=False),
    Column("verdict", Text, nullable=False),
    Column("curator_views", BigInteger),
    Column("curator_uploads", ARRAY(Text)),
    _decision(),
    _ts(),
)

name_link = Table(
    "name_link", metadata,
    Column("id", BigInteger, primary_key=True),
    Column("review_item_id", BigInteger, ForeignKey("review_item.id"), nullable=False),
    Column("recording_id", BigInteger, ForeignKey("recording.id"), nullable=False),
    Column("field", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("name_key", Text, nullable=False),
    Column("outcome", Text, nullable=False),
    Column("person_id", BigInteger, ForeignKey("person.id")),
    Column("album_id", BigInteger, ForeignKey("album.id")),
    _decision(),
    Column("supersedes_id", BigInteger, ForeignKey("name_link.id")),
    _ts(),
)
"""A reviewer's link of a typed name to a catalog person or album (design §11.7)."""

HISTORY_TABLES: tuple[str, ...] = (
    "parameter_set", "source_history", "source_record", "snapshot_freeze",
    "recording", "work", "album", "person",
    "field_value", "field_value_source", "field_value_check",
    "decision", "merge_event", "grade",
    "baseline_sample", "baseline_member", "baseline_label", "popularity_match",
    "entity_origin", "comparison_key", "view_check", "popularity",
    "focus_set", "focus_member", "name_link",
)
"""Append-only tables (design §5.2, G-6). source_snapshot is append-only once closed."""

WORKING_TABLES: tuple[str, ...] = (
    "source", "source_snapshot", "pipeline_run", "review_item", "curator", "review_timer",
)
"""Tables the application role may update (G-6)."""

DERIVED_TABLES: tuple[str, ...] = ("song_priority",)
"""Tables a stage rebuilds from history: the application role may also delete rows. Nothing
in them is the only record of anything (design §13: the score can be recomputed)."""
