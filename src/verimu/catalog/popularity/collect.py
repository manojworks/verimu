"""Collectors for the curated popularity lists (design §14.1 step 2; d1-popularity-proposal §5).

A collector reads a list's public web pages and writes a collection folder:
- `raw/`: every page exactly as fetched, so the list can be rebuilt (CLAUDE.md rule 10);
- `list.csv`: the list in the `config/popularity_list_template.csv` format, ready for
  `verimu catalog ingest lists`;
- `manifest.json`: where and when each page was read, its SHA-256, the collector version,
  pages that could not be fetched, and the counts in the collection report.

A collector never writes to the catalog or to any source (rule 2). It never fills a gap from
another site, least of all hindigeetmala.net, the origin of the source database (rule 6). An
entry it cannot read is reported and left out, never guessed (rule 4). List data is popularity
only (rule 7). Pages are read one at a time, in sorted order.

Collections hold third-party data, so they are kept out of the repository.
"""

import csv
import datetime as dt
import hashlib
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from verimu.catalog.adapters.popularity_lists import OPTIONAL, REQUIRED

USER_AGENT = "verimu-catalog list collector (one request at a time)"
TIMEOUT_SECONDS = 60
COLUMNS = (*REQUIRED, *OPTIONAL)

Get = Callable[[str], bytes]


class CollectError(RuntimeError):
    """A page could not be fetched, or does not have the expected layout."""


@dataclass
class RawPage:
    url: str
    file: str
    """Path under the collection's `raw/` folder."""
    body: bytes
    fetched_at: dt.datetime


@dataclass
class Fetched:
    pages: list[RawPage]
    not_fetched: list[dict[str, str]] = field(default_factory=list)
    """Pages that kept failing: url and error. Reported in the manifest, never hidden."""


@dataclass
class Collection:
    list_name: str
    collector: str
    entries: list[dict[str, Any]] = field(default_factory=list)
    """Template rows, in order."""
    skipped: list[dict[str, Any]] = field(default_factory=list)
    """Entries left out: what was read and the reason."""
    report: dict[str, Any] = field(default_factory=dict)


def now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def fetch(url: str) -> bytes:
    """One plain GET."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:  # noqa: S310
            return resp.read()
    except OSError as e:
        raise CollectError(f"Could not fetch {url}: {e}") from e


def names(text: str, separators: str = r",") -> str:
    """Names as the template wants them: separated by semicolons."""
    return ";".join(n.strip() for n in re.split(separators, text) if n.strip())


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


# --- Binaca Geetmala ----------------------------------------------------------------------

BINACA_LIST = "Binaca Geetmala"
BINACA_COLLECTOR = "binaca_sunilslists-1"
BINACA_URL = ("https://sunilslists.com/hindi-songs/binaca-geetmala-2/"
              "binaca-geetmala-collection-all-ranked-songs/")
BINACA_HEADER = {"rank": "Rank", "film": "Movie", "year": "Year", "title": "Song",
                 "singers": "Singer(s)", "music_director": "Music Director(s)"}
_BINACA_RANK = re.compile(r"B(?P<chart_year>\d{4})\.(?P<rank>\d{1,3})(?P<tie>\s*\(T\))?")


def fetch_binaca(get: Get = fetch, **_: Any) -> Fetched:
    return Fetched([RawPage(BINACA_URL, "page.html", get(BINACA_URL), now())])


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
    out = Collection(BINACA_LIST, BINACA_COLLECTOR)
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


def _parse_binaca_pages(pages: list[RawPage]) -> Collection:
    [page] = [p for p in pages if p.file == "page.html"]
    return parse_binaca(page.body, page.url)


# --- Purani Filmon Ka Sangeet (Radio Ceylon, archive.org) ---------------------------------

PFKS_LIST = "Purani Filmon Ka Sangeet"
PFKS_COLLECTOR = "pfks_archive_org-2"
ARCHIVE_SEARCH = "https://archive.org/advancedsearch.php"
ARCHIVE_METADATA = "https://archive.org/metadata/{id}/metadata"
ARCHIVE_DETAILS = "https://archive.org/details/{id}"
PFKS_QUERY = '"purani filmon ka sangeet"'
PAUSE_SECONDS = 1.0
ATTEMPTS = 3
MIN_EPISODES = 20
"""A programme list needs at least 20 captured episodes (d1 proposal §5)."""

_DASH = "[\u2013\u2014-]"
_PFKS_HEAD = re.compile(r"(?:Part\s*\d+\s*\.?\s*)?Purani\s+Filmo[n\u0902]?\s+Ka\s+Sangeet", re.I)
_PART = re.compile(r"\bPart\s*\d+\s*\.")
_ITEM_NO = re.compile(r"(?:^|\s)(\d{1,2})\s*\.\s+(?=\S)")
_HEAD = re.compile(rf"\s*(?P<film>[^\u2013\u2014()]+?)\s*\((?P<year>\d{{4}})\)\s*{_DASH}\s*"
                   r"(?P<singers>.+?)(?:\s*[\u2013\u2014]\s*|\s+-\s+)(?P<rest>.+)")
"""Singers end at an en or em dash (spaced or not) or a spaced hyphen: names may hold one."""
_TIME = re.compile(rf"\s*(?:-{{2,}}|{_DASH})?\s*\d{{1,2}}:\d{{2}}\s*$")
_COMPOSER = re.compile(r"\s*[\u2013\u2014-]\s*(?P<md>[^\u2013\u2014()-]+?)\s*"
                       r"(?:\((?P<lyricist>[^()]*)\))?\s*$")
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
_FILLER = re.compile(r"^\W*instrument", re.I)
"""An instrumental filler names the song it plays the tune of, but is not a play of it."""
_HEAD_TAIL = re.compile(r"^\s*[-\u2013\u2014:]?\s*(?:\[[^\]]*\])?")
"""After the heading: an optional dash and the heading again in Devanagari, in brackets."""
_DATE_IN_ID = re.compile(r"(\d{2})-(\d{2})-(\d{4})")


def _with_retries(get: Get, url: str, sleep: Callable[[float], None]) -> bytes:
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return get(url)
        except CollectError:
            if attempt == ATTEMPTS:
                raise
            sleep(PAUSE_SECONDS * 5 * attempt)
    raise AssertionError("unreachable")


def fetch_pfks(get: Get = fetch, sleep: Callable[[float], None] = time.sleep,
               progress: Callable[[str], None] | None = None) -> Fetched:
    """Every archive.org upload that names the programme, then each upload's metadata,
    one at a time with a pause (decision of 2026-12-22: every broadcast found)."""
    query = urllib.parse.urlencode({"q": PFKS_QUERY, "fl[]": "identifier", "rows": 20000,
                                    "sort[]": "identifier asc", "output": "json"})
    url = f"{ARCHIVE_SEARCH}?{query}"
    search = _with_retries(get, url, sleep)
    out = Fetched([RawPage(url, "search.json", search, now())])
    ids = sorted({d["identifier"] for d in json.loads(search)["response"]["docs"]})
    for i, ident in enumerate(ids, start=1):
        item_url = ARCHIVE_METADATA.format(id=urllib.parse.quote(ident))
        sleep(PAUSE_SECONDS)
        try:
            body = _with_retries(get, item_url, sleep)
        except CollectError as e:
            out.not_fetched.append({"url": item_url, "error": str(e)})
            continue
        out.pages.append(RawPage(item_url, f"items/{ident}.json", body, now()))
        if progress and i % 100 == 0:
            progress(f"{i} of {len(ids)} uploads read")
    return out


def description_text(description: str | list[str]) -> str:
    """An archive.org description (HTML) as plain text on one line."""
    d = " ".join(description) if isinstance(description, list) else description
    d = re.sub(r"<br\s*/?>|</p>|</div>|</li>", "\n", d, flags=re.I)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", d))).strip()


def pfks_segment(text: str) -> str | None:
    """The programme's part of a day's track log: from its heading to the next part."""
    head = _PFKS_HEAD.search(text)
    if not head:
        return None
    rest = text[head.end():]
    nxt = _PART.search(rest)
    return _HEAD_TAIL.sub("", rest[:nxt.start()] if nxt else rest).strip()


def pfks_entry(text: str) -> tuple[dict[str, str] | None, str]:
    """One numbered track: `Film (Year) – Singers – title – Composer (Lyricist) <Devanagari
    title> – time`. Returns the fields, or None and the reason it cannot be read."""
    if _FILLER.match(text):
        return None, "instrumental filler"
    head = _HEAD.match(text)
    if not head:
        return None, "not like 'Film (Year) – Singers – title – Composer'"
    rest = _TIME.sub("", head["rest"])
    deva = _DEVANAGARI.search(rest)
    roman = (rest[:deva.start()] if deva else rest).rstrip(" -\u2013\u2014")
    composer = _COMPOSER.search(roman)
    if not composer or not composer["md"].strip():
        return None, "no composer after the title"
    title = roman[:composer.start()].strip(" ,;")
    if not title:
        return None, "no title"
    return {"film": head["film"].strip(), "year": head["year"],
            "singers": names(head["singers"], r",|&|\band\b"),
            "music_director": names(composer["md"], r",|&|\band\b"), "title": title}, ""


def _episode_date(ident: str, metadata: dict[str, Any]) -> str:
    m = _DATE_IN_ID.search(ident)
    if m:
        try:
            return dt.date(int(m[3]), int(m[2]), int(m[1])).isoformat()
        except ValueError:
            pass
    value = str(metadata.get("date") or "")[:10]
    try:
        date = dt.date.fromisoformat(value)
    except ValueError:
        return ""
    return date.isoformat() if date.year >= 1990 else ""


def parse_pfks(pages: list[RawPage], not_fetched: list[dict[str, str]] | None = None
               ) -> Collection:
    """Every track played in the captured episodes, one row per play; a song played in ten
    episodes counts once per list downstream (d1 proposal §5)."""
    out = Collection(PFKS_LIST, PFKS_COLLECTOR)
    episodes: list[tuple[str, str, str]] = []
    no_segment: list[str] = []
    for page in pages:
        if not page.file.startswith("items/"):
            continue
        meta = json.loads(page.body).get("result") or {}
        ident = page.file.removeprefix("items/").removesuffix(".json")
        segment = pfks_segment(description_text(meta.get("description") or ""))
        if not segment:
            no_segment.append(ident)
            continue
        episodes.append((_episode_date(ident, meta), ident, segment))
    per_year: Counter[str] = Counter()
    decades: Counter[str] = Counter()
    gaps = 0
    for date, ident, segment in sorted(episodes):
        parts = _ITEM_NO.split(" " + segment)
        numbers = [int(n) for n in parts[1::2]]
        gaps += sum(1 for a, b in zip(numbers, numbers[1:], strict=False) if b != a + 1)
        per_year[date[:4] or "no date"] += 1
        for no, text in zip(numbers, parts[2::2], strict=True):
            fields, reason = pfks_entry(text.strip())
            if not fields:
                out.skipped.append({"episode": ident, "track": no, "text": text.strip()[:300],
                                    "reason": reason})
                continue
            decades[fields["year"][:3] + "0s"] += 1
            out.entries.append({
                "list": PFKS_LIST, "entry_no": len(out.entries) + 1, **fields, "rank": "",
                "episode_date": date, "source_url": ARCHIVE_DETAILS.format(id=ident)})
    out.report = {
        "entries": len(out.entries), "skipped": len(out.skipped),
        "uploads_read": sum(1 for p in pages if p.file.startswith("items/")),
        "uploads_not_fetched": len(not_fetched or []),
        "episodes": len(episodes), "episodes_without_the_programme": len(no_segment),
        "episodes_by_year": dict(sorted(per_year.items())),
        "numbering_gaps": gaps,
        "with_film": sum(1 for e in out.entries if e["film"]),
        "with_year": sum(1 for e in out.entries if e["year"]),
        "distinct_title_film": len({(e["title"].lower(), e["film"].lower())
                                    for e in out.entries}),
        "plays_by_film_decade": dict(sorted(decades.items())),
        "meets_20_episode_rule": len(episodes) >= MIN_EPISODES,
        "without_the_programme": no_segment,
    }
    return out


def _parse_pfks_pages(pages: list[RawPage], not_fetched: list[dict[str, str]] | None = None
                      ) -> Collection:
    return parse_pfks(pages, not_fetched)


@dataclass(frozen=True)
class Collector:
    fetch: Callable[..., Fetched]
    parse: Callable[..., Collection]


COLLECTORS = {
    "binaca": Collector(fetch_binaca, lambda pages, _nf=None: _parse_binaca_pages(pages)),
    "pfks": Collector(fetch_pfks, _parse_pfks_pages),
}


# --- Output and rebuild -------------------------------------------------------------------

def to_csv(entries: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for e in entries:
        writer.writerow({c: e.get(c, "") for c in COLUMNS})
    return buf.getvalue()


def write_collection(folder: Path, fetched: Fetched, coll: Collection) -> dict[str, Any]:
    """Write the raw pages, list.csv and manifest.json into a new folder. Refuses an
    existing folder, so a collection is never changed after it is written."""
    if folder.exists():
        raise CollectError(f"{folder} already exists; a collection is never overwritten.")
    raw = folder / "raw"
    for page in fetched.pages:
        path = (raw / page.file).resolve()
        if raw.resolve() not in path.parents:
            raise CollectError(f"Raw file {page.file!r} lies outside the collection.")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(page.body)
    csv_text = to_csv(coll.entries)
    (folder / "list.csv").write_text(csv_text, encoding="utf-8")
    manifest = {
        "list": coll.list_name, "collector": coll.collector,
        "pages": [{"url": p.url, "file": f"raw/{p.file}",
                   "fetched_at": p.fetched_at.isoformat(timespec="seconds"),
                   "sha256": hashlib.sha256(p.body).hexdigest(), "bytes": len(p.body)}
                  for p in fetched.pages],
        "not_fetched": fetched.not_fetched,
        "list_csv_sha256": hashlib.sha256(csv_text.encode("utf-8")).hexdigest(),
        "report": coll.report, "skipped": coll.skipped,
    }
    (folder / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    return manifest


def read_collection(folder: Path) -> Fetched:
    """The raw pages of an earlier collection, checked against its manifest, for a rebuild
    without the network."""
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    pages = []
    for p in manifest["pages"]:
        body = (folder / p["file"]).read_bytes()
        if hashlib.sha256(body).hexdigest() != p["sha256"]:
            raise CollectError(f"{p['file']} does not match its SHA-256 in the manifest.")
        pages.append(RawPage(p["url"], p["file"].removeprefix("raw/"), body,
                             dt.datetime.fromisoformat(p["fetched_at"])))
    return Fetched(pages, manifest.get("not_fetched", []))


def collect(name: str, out: Path, rebuild_from: Path | None = None, get: Get = fetch,
            sleep: Callable[[float], None] = time.sleep) -> tuple[Path, Collection, Fetched]:
    if name not in COLLECTORS:
        raise CollectError(f"Unknown list {name!r}; known: {', '.join(COLLECTORS)}.")
    collector = COLLECTORS[name]
    started = now()
    if rebuild_from:
        fetched = read_collection(rebuild_from)
    else:
        fetched = collector.fetch(get=get, sleep=sleep,
                                  progress=lambda m: print(m, file=sys.stderr, flush=True))
    coll = collector.parse(fetched.pages, fetched.not_fetched)
    folder = out / name / started.strftime("%Y%m%dT%H%M%SZ")
    write_collection(folder, fetched, coll)
    return folder, coll, fetched
