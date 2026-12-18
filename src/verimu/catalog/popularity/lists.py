"""Curated lists: matching entries to songs, list scores and segments (design §14.1 steps 3-5).

The matching and segment rules are pure functions of plain records, so they are tested
without a database; the queries at the end read what they need from the catalog.

Popularity only (CLAUDE.md rule 7): nothing here proposes or changes a field value.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from rapidfuzz import fuzz
from sqlalchemy import Connection, select

from verimu.catalog.adapters.popularity_lists import POPULARITY_ONLY, SOURCE_PREFIX
from verimu.catalog.history.snapshots import SnapshotSummary, latest_closed
from verimu.catalog.model.tables import popularity_match, source, source_record
from verimu.catalog.normalize.keys import comparison_key as key_of
from verimu.catalog.popularity import songs as S

CANDIDATE = 90
"""Token-set similarity (0-100) of title keys, and of film keys, at or above which a
recording is a candidate for a list entry (design §14.1 step 3)."""
MATCHER_VERSION = "list-matcher-1"


@dataclass(frozen=True)
class Entry:
    record_id: int
    """The entry's source_record id."""
    list: str
    """Registry name of its list."""
    key: str
    title: str
    film: str
    year: int | None
    problems: tuple[str, ...] = ()


@dataclass
class Outcome:
    entry: Entry
    status: str
    """matched, ambiguous (strong candidates in several songs), weak (candidates, none
    strong enough), unmatched (no candidate) or bad (the row has problems)."""
    recording: int | None = None
    score: float | None = None
    candidates: list[tuple[int, float]] = field(default_factory=list)
    """(recording, score), best first."""


@dataclass
class Catalog:
    """What matching needs to know about the recordings."""
    recs: dict[int, S.Rec]
    album_names: dict[int, str]
    song_of: dict[int, int]
    originals: dict[int, int]
    """Song -> its original recording."""

    def __post_init__(self) -> None:
        self.album_key = {a: key_of(n) for a, n in self.album_names.items()}
        self.recs_of_album: dict[int, list[int]] = defaultdict(list)
        for r in sorted(self.recs.values(), key=lambda r: r.id):
            if r.album_id in self.album_key and r.title_key:
                self.recs_of_album[r.album_id].append(r.id)
        self._postings: dict[str, set[int]] = defaultdict(set)
        for a, k in self.album_key.items():
            for w in set(k.split()):
                if len(w) >= 3:
                    self._postings[w].add(a)

    def albums_like(self, film_key: str) -> list[tuple[int, float]]:
        """Albums whose name key scores at least CANDIDATE against `film_key`. Only albums
        sharing one of the film's two rarest words are compared, plus equal keys."""
        words = [w for w in set(film_key.split()) if len(w) >= 3]
        rare = sorted(words, key=lambda w: (len(self._postings.get(w, ())), w))[:2]
        pool = {a for w in rare for a in self._postings.get(w, ())}
        pool |= {a for a, k in self.album_key.items() if k == film_key} if not rare else set()
        out = []
        for a in sorted(pool):
            score = fuzz.token_set_ratio(film_key, self.album_key[a])
            if score >= CANDIDATE:
                out.append((a, score))
        return out


def match_entry(entry: Entry, cat: Catalog, threshold: float) -> Outcome:
    """Simple matcher (G-4): title key plus film key, year as the tie-breaker. An entry is
    matched only if every strong candidate (score >= threshold) is in one song, or the year
    picks out one song. Score = the lower of the title and film similarities, 0 to 1."""
    if entry.problems:
        return Outcome(entry, "bad")
    title_key, film_key = key_of(entry.title), key_of(entry.film)
    candidates: list[tuple[int, float]] = []
    for album, film_score in cat.albums_like(film_key):
        for rid in cat.recs_of_album[album]:
            title_score = fuzz.token_set_ratio(title_key, cat.recs[rid].title_key)
            if title_score >= CANDIDATE:
                candidates.append((rid, round(min(title_score, film_score) / 100, 4)))
    if not candidates:
        return Outcome(entry, "unmatched")
    candidates.sort(key=lambda c: (-c[1], c[0]))
    strong = [c for c in candidates if c[1] >= threshold]
    songs = {cat.song_of[r] for r, _ in strong}
    if len(songs) > 1 and entry.year is not None:
        by_year = {cat.song_of[r] for r, _ in strong if cat.recs[r].year == entry.year}
        if len(by_year) == 1:
            songs = by_year
            strong = [c for c in strong if cat.song_of[c[0]] in by_year]
    if not strong:
        return Outcome(entry, "weak", candidates=candidates[:20])
    if len(songs) > 1:
        return Outcome(entry, "ambiguous", candidates=candidates[:20])

    def best(c: tuple[int, float]) -> tuple:
        r = cat.recs[c[0]]
        return (-c[1], r.year != entry.year, cat.originals[cat.song_of[r.id]] != r.id, r.id)

    rid, score = min(strong, key=best)
    return Outcome(entry, "matched", rid, score, candidates[:20])


def match_all(entries: list[Entry], cat: Catalog, threshold: float) -> list[Outcome]:
    return [match_entry(e, cat, threshold) for e in sorted(entries, key=lambda e: e.record_id)]


# --- Segments ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Rule:
    """P-08 as signed off (product owner, 2026-12-14 and 2026-12-17)."""
    views: int
    lists: int

    @classmethod
    def from_parameters(cls, set_id: int, values: dict[str, Any]) -> "Rule":
        p = values.get("P-08") or {}
        if not isinstance(p.get("views"), int) or not isinstance(p.get("lists"), int):
            raise ValueError(f"Parameter set {set_id} has no signed-off P-08 (views and lists).")
        return cls(p["views"], p["lists"])


@dataclass(frozen=True)
class SongSegment:
    song: int
    views: int | None
    lists: tuple[str, ...]
    by_views: bool
    by_lists: bool

    @property
    def list_score(self) -> int:
        return len(self.lists)

    @property
    def segment(self) -> str:
        return "popular" if self.by_views or self.by_lists else "long_tail"


def song_lists(song_of: dict[int, int], matched: dict[int, set[str]]) -> dict[int, set[str]]:
    """Song -> the distinct lists any of its recordings is matched on (an original and its
    remix on one list count once)."""
    out: dict[int, set[str]] = defaultdict(set)
    for rid, names in matched.items():
        if rid in song_of:
            out[song_of[rid]] |= names
    return out


def segments(songs: list[int], views: dict[int, int], lists_of: dict[int, set[str]],
             rule: Rule) -> dict[int, SongSegment]:
    """Design §14.1 step 5: popular by views or by lists; a missing signal never counts
    against a song."""
    out = {}
    for song in sorted(songs):
        v = views.get(song)
        names = tuple(sorted(lists_of.get(song, ())))
        out[song] = SongSegment(song, v, names, v is not None and v >= rule.views,
                                len(names) >= rule.lists)
    return out


def rank_key(s: SongSegment) -> tuple:
    """Ranking within the popular segment (FR-05, §14.1 step 5): popular by both signals
    first, then by list score, then by views."""
    return (-(s.by_views and s.by_lists), -s.list_score, -(s.views or 0), s.song)


# --- Catalog queries --------------------------------------------------------------------


def list_sources(conn: Connection) -> list[str]:
    """Registered popularity lists: `list_` sources whose usage notes say popularity only."""
    rows = conn.execute(select(source.c.name, source.c.usage_notes)
                        .where(source.c.name.startswith(SOURCE_PREFIX)).order_by(source.c.name))
    return [n for n, notes in rows if (notes or "").startswith(POPULARITY_ONLY)]


def latest_list_snapshots(conn: Connection) -> list[SnapshotSummary]:
    return [s for s in (latest_closed(conn, n) for n in list_sources(conn)) if s is not None]


def entries(conn: Connection, snapshots: list[SnapshotSummary]) -> list[Entry]:
    return entries_and_payloads(conn, snapshots)[0]


def entries_and_payloads(conn: Connection, snapshots: list[SnapshotSummary]
                         ) -> tuple[list[Entry], dict[int, dict[str, Any]]]:
    names = {s.id: s.source for s in snapshots}
    rows = conn.execute(
        select(source_record.c.id, source_record.c.snapshot_id,
               source_record.c.source_record_key, source_record.c.payload)
        .where(source_record.c.snapshot_id.in_(list(names)))
        .order_by(source_record.c.id))
    rows = rows.all()
    return ([Entry(rid, names[snap], key, p.get("title") or "", p.get("film") or "",
                   p.get("year"), tuple(p.get("problems") or ()))
             for rid, snap, key, p in rows],
            {rid: p for rid, _, _, p in rows})


def stored_matches(conn: Connection, snapshots: list[SnapshotSummary]
                   ) -> tuple[dict[int, set[str]], int]:
    """Recording -> lists it is matched on, from `popularity_match` rows for entries in the
    given snapshots; and the newest match id (an input fingerprint)."""
    names = {s.id: s.source for s in snapshots}
    out: dict[int, set[str]] = defaultdict(set)
    newest = 0
    rows = conn.execute(
        select(popularity_match.c.id, popularity_match.c.recording_id,
               source_record.c.snapshot_id)
        .join(source_record, source_record.c.id == popularity_match.c.list_entry_record_id)
        .where(source_record.c.snapshot_id.in_(list(names))))
    for mid, rid, snap in rows:
        out[rid].add(names[snap])
        newest = max(newest, mid)
    return out, newest


def matched_entry_ids(conn: Connection, record_ids: list[int]) -> set[int]:
    have: set[int] = set()
    for i in range(0, len(record_ids), 5000):
        have |= set(conn.execute(
            select(popularity_match.c.list_entry_record_id)
            .where(popularity_match.c.list_entry_record_id.in_(record_ids[i:i + 5000])))
            .scalars())
    return have


def outcome_counts(outcomes: list[Outcome]) -> dict[str, dict[str, int]]:
    """Per list: entries and how many of each outcome."""
    per: dict[str, Counter] = defaultdict(Counter)
    for o in outcomes:
        per[o.entry.list]["entries"] += 1
        per[o.entry.list][o.status] += 1
    return {name: {k: c[k] for k in ("entries", "matched", "ambiguous", "weak", "unmatched",
                                      "bad")}
            for name, c in sorted(per.items())}
