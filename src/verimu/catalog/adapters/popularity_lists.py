"""The `popularity_lists` adapter (design §4, §14.1 step 2): curated popularity lists, read
from a UTF-8 CSV file made from `config/popularity_list_template.csv`.

One file may hold several lists; each list becomes one snapshot of its own registered source.
A file must hold the whole of each list it names, because the latest snapshot of a list
replaces the earlier ones.

- A file is refused outright for a missing or unknown column, a missing list name, an
  `entry_no` that is not a positive whole number, or a repeated (`list`, `entry_no`) pair.
- Any other bad row is kept in the snapshot with its problems listed, and reported. It is
  never matched (design §14.1 step 3), and never silently dropped.

Popularity only (CLAUDE.md rule 7): list entries are never field-value candidates.
"""

import csv
import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ADAPTER_VERSION = "popularity_lists-1"
SOURCE_PREFIX = "list_"
POPULARITY_ONLY = "Popularity only"
"""A list's source must have usage notes starting with this (design §14.1 step 2)."""

REQUIRED = ("list", "entry_no", "title", "film", "year")
OPTIONAL = ("singers", "music_director", "rank", "episode_date", "source_url")
NAME_LISTS = ("singers", "music_director")
"""Columns that may hold several names, separated by semicolons."""
YEARS = (1900, 2100)


def source_name(list_value: str) -> str:
    """The registry name of a list: `Bhoole Bisre Geet` -> `list_bhoole_bisre_geet`.
    A value already in that form is kept."""
    slug = re.sub(r"[^a-z0-9]+", "_", list_value.strip().lower()).strip("_")
    return slug if slug.startswith(SOURCE_PREFIX) else SOURCE_PREFIX + slug


def entry_key(entry_no: int) -> str:
    return f"entry:{entry_no:06d}"


@dataclass
class ListFile:
    lists: dict[str, list[tuple[str, dict[str, Any]]]] = field(default_factory=dict)
    """Source name -> (key, payload) records, in entry order."""
    refusals: list[str] = field(default_factory=list)
    """Faults that refuse the whole file."""
    bad_rows: list[dict[str, Any]] = field(default_factory=list)
    """Rows kept with problems: line, list, entry_no, problems."""


def _int(text: str) -> int | None:
    return int(text) if re.fullmatch(r"\d+", text) else None


def _payload(row: dict[str, str], list_value: str, entry_no: int, line: int
             ) -> dict[str, Any]:
    problems = []
    for col in ("title", "film"):
        if not row[col]:
            problems.append(f"no {col}")
    year = _int(row["year"])
    if not row["year"]:
        problems.append("no year")
    elif year is None or not YEARS[0] <= year <= YEARS[1]:
        problems.append(f"year {row['year']!r} is not a year")
        year = None
    rank = _int(row.get("rank", ""))
    if row.get("rank") and rank is None:
        problems.append(f"rank {row['rank']!r} is not a whole number")
    episode = row.get("episode_date") or None
    if episode:
        try:
            dt.date.fromisoformat(episode)
        except ValueError:
            problems.append(f"episode_date {episode!r} is not a date (YYYY-MM-DD)")
    return {
        "list": list_value, "entry_no": entry_no, "title": row["title"], "film": row["film"],
        "year": year, "year_as_given": row["year"],
        **{col: [n.strip() for n in row.get(col, "").split(";") if n.strip()]
           for col in NAME_LISTS},
        "rank": rank, "episode_date": episode, "source_url": row.get("source_url") or None,
        "line": line, "problems": problems,
    }


def read_file(path: Path) -> ListFile:
    """Read a list file. Check `refusals` before using `lists`."""
    out = ListFile()
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as e:
        out.refusals.append(f"{path.name} is not UTF-8 ({e.reason} at byte {e.start}).")
        return out
    reader = csv.DictReader(text.splitlines())
    header = [h.strip() for h in reader.fieldnames or []]
    missing = [c for c in REQUIRED if c not in header]
    unknown = [c for c in header if c not in REQUIRED + OPTIONAL]
    if missing:
        out.refusals.append(f"Missing columns: {', '.join(missing)}.")
    if unknown:
        out.refusals.append(f"Unknown columns: {', '.join(unknown)} "
                            f"(allowed: {', '.join(REQUIRED + OPTIONAL)}).")
    if out.refusals:
        return out
    reader.fieldnames = header
    seen: dict[tuple[str, int], int] = {}
    for line, raw in enumerate(reader, start=2):
        row = {k: (v or "").strip() for k, v in raw.items() if k is not None}
        if not any(row.values()):
            continue
        list_value, entry_no = row["list"], _int(row["entry_no"])
        if not list_value:
            out.refusals.append(f"Line {line}: no list name.")
            continue
        if entry_no is None or entry_no == 0:
            out.refusals.append(f"Line {line}: entry_no {row['entry_no']!r} is not a "
                                "positive whole number.")
            continue
        name = source_name(list_value)
        if (name, entry_no) in seen:
            out.refusals.append(f"Line {line}: {list_value} entry {entry_no} repeats "
                                f"line {seen[name, entry_no]}.")
            continue
        seen[name, entry_no] = line
        payload = _payload(row, list_value, entry_no, line)
        out.lists.setdefault(name, []).append((entry_key(entry_no), payload))
        if payload["problems"]:
            out.bad_rows.append({"line": line, "list": list_value, "entry_no": entry_no,
                                 "problems": payload["problems"]})
    for records in out.lists.values():
        records.sort(key=lambda r: r[0])
    return out
