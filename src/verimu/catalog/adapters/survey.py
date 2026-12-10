"""Read-only survey of the source database (design §4, G-7).

The survey reports every table's columns, keys, row counts, fill rates and scripts, and drafts
the column-to-field mapping that the seed (design §5.6) uses. The draft is reviewed by hand.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Connection, text

from verimu.catalog.adapters.pg_source import TableName, primary_key
from verimu.catalog.normalize import Script, detect_script

SAMPLE_ROWS = 2000

# Catalog field -> column-name pattern. The first matching column wins; order matters.
FIELD_PATTERNS: list[tuple[str, str]] = [
    ("title_devanagari", r"title.*(_dn|_dev|_hi|devanagari|hindi)"),
    ("title_roman", r"title.*(_en|_roman|_latin)|^(song_)?(title|name)$"),
    ("album", r"album|film|movie"),
    ("release_year", r"year"),
    ("singers", r"singer"),
    ("music_director", r"music.?director|composer"),
    ("lyricist", r"lyricist|lyrics?_?writer"),
    ("on_screen_performers", r"actor|cast|performer"),
    ("lyrics_devanagari", r"lyric.*(_dn|_dev|_hi|devanagari|hindi)$"),
    ("lyrics_roman", r"lyric.*(_en|_roman|_latin)$"),
    ("categories", r"categor|genre|^tags?$"),
]
LIST_FIELDS = {"singers", "music_director", "lyricist", "on_screen_performers", "categories"}
TEXT_FIELDS = {"title_roman": Script.ROMAN, "title_devanagari": Script.DEVANAGARI,
               "lyrics_roman": Script.ROMAN, "lyrics_devanagari": Script.DEVANAGARI}


@dataclass
class ColumnSurvey:
    name: str
    data_type: str
    nullable: bool
    filled: int = 0
    avg_length: float | None = None
    scripts: dict[str, int] = field(default_factory=dict)


@dataclass
class TableSurvey:
    table: TableName
    primary_key: list[str]
    rows: int
    columns: list[ColumnSurvey]


def list_tables(conn: Connection) -> list[TableName]:
    rows = conn.execute(text("""
        SELECT table_schema, table_name FROM information_schema.tables
        WHERE table_type = 'BASE TABLE'
          AND table_schema NOT IN ('pg_catalog', 'information_schema')
        ORDER BY 1, 2
    """))
    return [TableName(r[0], r[1]) for r in rows]


def survey_table(conn: Connection, table: TableName) -> TableSurvey:
    quote = conn.dialect.identifier_preparer.quote
    cols = conn.execute(text("""
        SELECT column_name, data_type, is_nullable = 'YES'
        FROM information_schema.columns
        WHERE table_schema = :s AND table_name = :t ORDER BY ordinal_position
    """), {"s": table.schema, "t": table.name}).all()
    columns = [ColumnSurvey(c[0], c[1], c[2]) for c in cols]
    qualified = f"{quote(table.schema)}.{quote(table.name)}"

    parts = ["count(*)"]
    for c in columns:
        q = quote(c.name)
        if c.data_type == "ARRAY":
            parts.append(f"count(*) FILTER (WHERE coalesce(cardinality({q}), 0) > 0)")
        elif c.data_type in ("text", "character varying", "character"):
            parts.append(f"count(*) FILTER (WHERE coalesce(trim({q}), '') <> '')")
        else:
            parts.append(f"count({q})")
        if c.data_type in ("text", "character varying", "character"):
            parts.append(f"avg(length({q}))")
        else:
            parts.append("NULL")
    stats = conn.execute(text(f"SELECT {', '.join(parts)} FROM {qualified}")).one()
    rows = stats[0]
    for i, c in enumerate(columns):
        c.filled = stats[1 + 2 * i]
        avg = stats[2 + 2 * i]
        c.avg_length = None if avg is None else round(float(avg), 1)

    pk = primary_key(conn, table)
    order = ", ".join(quote(k) for k in pk)
    textual = [c for c in columns if c.data_type in ("text", "character varying", "ARRAY")]
    if textual:
        select_list = ", ".join(quote(c.name) for c in textual)
        sample = conn.execute(text(
            f"SELECT {select_list} FROM {qualified} ORDER BY {order} LIMIT {SAMPLE_ROWS}"
        )).all()
        for idx, c in enumerate(textual):
            counts: dict[str, int] = {}
            for row in sample:
                value = row[idx]
                if isinstance(value, list):
                    value = " ".join(str(v) for v in value if v)
                if not value:
                    continue
                script = detect_script(str(value))
                key = script.value if script else "none"
                counts[key] = counts.get(key, 0) + 1
            c.scripts = counts
    return TableSurvey(table, pk, rows, columns)


def guess_mapping(survey: TableSurvey) -> tuple[dict[str, Any], list[str]]:
    """Draft field mapping for the song table, plus warnings for the reviewer."""
    fields: dict[str, Any] = {}
    used: set[str] = set()
    warnings: list[str] = []
    by_name = {c.name: c for c in survey.columns}
    for field_name, pattern in FIELD_PATTERNS:
        for c in survey.columns:
            if c.name in used or c.name in survey.primary_key:
                continue
            if re.search(pattern, c.name, re.IGNORECASE):
                spec: dict[str, Any] = {"column": c.name}
                if field_name in LIST_FIELDS:
                    spec["type"] = "list" if c.data_type == "ARRAY" else "delimited"
                    if c.data_type != "ARRAY":
                        spec["separators"] = [",", ";", "&", " and "]
                if field_name == "release_year":
                    spec["type"] = "year"
                fields[field_name] = spec
                used.add(c.name)
                break
    for field_name, expected in TEXT_FIELDS.items():
        if field_name in fields:
            col = by_name[fields[field_name]["column"]]
            total = sum(col.scripts.values())
            share = col.scripts.get(expected.value, 0) / total if total else 0
            if total and share < 0.8:
                warnings.append(f"{field_name} -> {col.name}: only {share:.0%} of sampled values "
                                f"are {expected.value}; check the mapping.")
    for required in ("title_roman", "album", "release_year", "singers", "music_director",
                     "lyricist"):
        if required not in fields and not (required == "title_roman"
                                           and "title_devanagari" in fields):
            warnings.append(f"No column found for core field {required}.")
    unmapped = [c.name for c in survey.columns
                if c.name not in used and c.name not in survey.primary_key]
    return {"fields": fields, "unmapped": unmapped}, warnings


def draft_mapping(survey: TableSurvey) -> tuple[dict[str, Any], list[str]]:
    guessed, warnings = guess_mapping(survey)
    mapping = {
        "version": 1,
        "reviewed": False,
        "source": "source_postgresql",
        "tables": [str(survey.table)],
        "song_table": str(survey.table),
        "primary_key": survey.primary_key,
        "fields": guessed["fields"],
        "unmapped": guessed["unmapped"],
        "lyrics_files": {"filename": "{song_key}.txt"},
    }
    return mapping, warnings


def report_markdown(server: dict[str, str], tables: list[TableSurvey],
                    warnings: list[str]) -> str:
    lines = ["# Source database survey", ""]
    lines += [f"- {k}: {v}" for k, v in server.items()]
    for t in tables:
        lines += ["", f"## {t.table}", "",
                  f"Rows: {t.rows}. Primary key: {', '.join(t.primary_key)}.", "",
                  "| Column | Type | Filled | Avg length | Scripts in sample |",
                  "|---|---|---|---|---|"]
        for c in t.columns:
            filled = f"{c.filled} ({c.filled / t.rows:.0%})" if t.rows else "0"
            scripts = ", ".join(f"{k} {v}" for k, v in sorted(c.scripts.items())) or ""
            avg = "" if c.avg_length is None else str(c.avg_length)
            lines.append(f"| {c.name} | {c.data_type} | {filled} | {avg} | {scripts} |")
    if warnings:
        lines += ["", "## Check before using the mapping", ""] + [f"- {w}" for w in warnings]
    return "\n".join(lines) + "\n"


def server_facts(conn: Connection) -> dict[str, str]:
    return {
        "Server": conn.execute(text("SHOW server_version")).scalar_one(),
        "Encoding": conn.execute(text("SHOW server_encoding")).scalar_one(),
        "Database": conn.execute(text("SELECT current_database()")).scalar_one(),
        "Read-only session": conn.execute(
            text("SHOW transaction_read_only")).scalar_one(),
    }
