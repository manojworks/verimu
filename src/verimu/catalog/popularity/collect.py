"""Collectors for the curated popularity lists (design §14.1 step 2; d1-popularity-proposal §5).

A collector reads a list's public web page and writes a collection folder:
- `raw/`: the page bytes exactly as fetched, so the list can be rebuilt (CLAUDE.md rule 10);
- `list.csv`: the list in the `config/popularity_list_template.csv` format, ready for
  `verimu catalog ingest lists`;
- `manifest.json`: where and when the page was read, its SHA-256, the collector version, and
  the counts in the collection report.

A collector never writes to the catalog or to any source (rule 2). It never fills a gap from
another site, least of all hindigeetmala.net, the origin of the source database (rule 6). A row
it cannot read is reported and left out, never guessed (rule 4). List data is popularity only
(rule 7).

Collections hold third-party data, so they are kept out of the repository.
"""

import csv
import datetime as dt
import hashlib
import io
import json
import re
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from verimu.catalog.adapters.popularity_lists import OPTIONAL, REQUIRED

USER_AGENT = "verimu-catalog list collector (one request at a time)"
TIMEOUT_SECONDS = 60
COLUMNS = (*REQUIRED, *OPTIONAL)


class CollectError(RuntimeError):
    """The page could not be fetched, or does not have the expected layout."""


@dataclass
class Collection:
    list_name: str
    collector: str
    source_url: str
    entries: list[dict[str, Any]] = field(default_factory=list)
    """Template rows, in page order."""
    skipped: list[dict[str, Any]] = field(default_factory=list)
    """Rows left out: the cells as read and the reason."""
    report: dict[str, Any] = field(default_factory=dict)


def fetch(url: str) -> bytes:
    """One plain GET, with no retries. A collector is run by hand, and rerun if it fails."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:  # noqa: S310
            return resp.read()
    except OSError as e:
        raise CollectError(f"Could not fetch {url}: {e}") from e


class _Tables(HTMLParser):
    """Every table on a page: header cells and body rows, as plain text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[dict[str, Any]] = []
        self._cell: list[str] | None = None
        self._row: list[str] | None = None
        self._in_head = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self.tables.append({"id": dict(attrs).get("id"), "header": [], "rows": []})
        elif not self.tables:
            return
        elif tag == "thead":
            self._in_head = True
        elif tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(re.sub(r"\s+", " ", unescape("".join(self._cell))).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None and self.tables:
            table = self.tables[-1]
            if self._in_head:
                table["header"] = self._row
            elif self._row:
                table["rows"].append(self._row)
            self._row = None
        elif tag == "thead":
            self._in_head = False

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def names(text: str) -> str:
    """Comma-separated names as the template wants them: separated by semicolons."""
    return ";".join(n.strip() for n in text.split(",") if n.strip())


# --- Binaca Geetmala ----------------------------------------------------------------------

BINACA_LIST = "Binaca Geetmala"
BINACA_COLLECTOR = "binaca_sunilslists-1"
BINACA_URL = ("https://sunilslists.com/hindi-songs/binaca-geetmala-2/"
              "binaca-geetmala-collection-all-ranked-songs/")
BINACA_HEADER = {"rank": "Rank", "film": "Movie", "year": "Year", "title": "Song",
                 "singers": "Singer(s)", "music_director": "Music Director(s)"}
_BINACA_RANK = re.compile(r"B(?P<chart_year>\d{4})\.(?P<rank>\d{1,3})(?P<tie>\s*\(T\))?")


def parse_binaca(page: bytes, source_url: str = BINACA_URL) -> Collection:
    """The year-end countdowns 1954-1980 compiled on Sunil's Lists (d1 proposal §5, decision
    of 2026-12-17). Only presence counts; the countdown position is kept as `rank`. A song
    that charted in two years appears twice here and counts once per list downstream."""
    parser = _Tables()
    parser.feed(page.decode("utf-8", errors="strict"))
    tables = [t for t in parser.tables if set(BINACA_HEADER.values()) <= set(t["header"])]
    if len(tables) != 1:
        raise CollectError(f"Expected one table with the columns {list(BINACA_HEADER.values())}"
                           f"; found {len(tables)}. The page layout has changed.")
    table = tables[0]
    col = {k: table["header"].index(v) for k, v in BINACA_HEADER.items()}
    out = Collection(BINACA_LIST, BINACA_COLLECTOR, source_url)
    per_chart_year: Counter[str] = Counter()
    ties = 0
    for cells in table["rows"]:
        if cells == table["header"]:
            continue  # the footer repeats the header
        if len(cells) != len(table["header"]):
            out.skipped.append({"cells": cells, "reason": f"{len(cells)} cells, expected "
                                                          f"{len(table['header'])}"})
            continue
        m = _BINACA_RANK.fullmatch(cells[col["rank"]])
        if not m:
            out.skipped.append({"cells": cells, "reason": "rank is not like B1954.01"})
            continue
        ties += bool(m["tie"])
        per_chart_year[m["chart_year"]] += 1
        out.entries.append({
            "list": BINACA_LIST, "entry_no": len(out.entries) + 1,
            "title": cells[col["title"]], "film": cells[col["film"]],
            "year": cells[col["year"]], "singers": names(cells[col["singers"]]),
            "music_director": names(cells[col["music_director"]]),
            "rank": str(int(m["rank"])), "episode_date": "", "source_url": source_url,
        })
    out.report = {
        "entries": len(out.entries), "skipped": len(out.skipped), "tied_ranks": ties,
        "with_film": sum(1 for e in out.entries if e["film"]),
        "with_year": sum(1 for e in out.entries if e["year"]),
        "chart_years": dict(sorted(per_chart_year.items())),
        "distinct_title_film": len({(e["title"].lower(), e["film"].lower())
                                    for e in out.entries}),
    }
    return out


COLLECTORS = {"binaca": (BINACA_URL, parse_binaca)}


# --- Output -------------------------------------------------------------------------------

def to_csv(entries: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for e in entries:
        writer.writerow({c: e.get(c, "") for c in COLUMNS})
    return buf.getvalue()


def write_collection(folder: Path, page: bytes, raw_name: str, coll: Collection,
                     fetched_at: dt.datetime) -> dict[str, Any]:
    """Write raw page, list.csv and manifest.json into a new folder. Refuses an existing
    folder, so a collection is never changed after it is written."""
    if folder.exists():
        raise CollectError(f"{folder} already exists; a collection is never overwritten.")
    (folder / "raw").mkdir(parents=True)
    (folder / "raw" / raw_name).write_bytes(page)
    csv_text = to_csv(coll.entries)
    (folder / "list.csv").write_text(csv_text, encoding="utf-8")
    manifest = {
        "list": coll.list_name, "collector": coll.collector,
        "pages": [{"url": coll.source_url, "file": f"raw/{raw_name}",
                   "fetched_at": fetched_at.isoformat(timespec="seconds"),
                   "sha256": hashlib.sha256(page).hexdigest(), "bytes": len(page)}],
        "list_csv_sha256": hashlib.sha256(csv_text.encode("utf-8")).hexdigest(),
        "report": coll.report, "skipped": coll.skipped,
    }
    (folder / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    return manifest
