"""Curated lists: matching entries to songs, list scores and segments (design §14.1 steps 3-5).

The matching and segment rules are pure functions of plain records, so they are tested
without a database; the queries at the end read what they need from the catalog.

Popularity only (CLAUDE.md rule 7): nothing here proposes or changes a field value.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from rapidfuzz import fuzz, process
from sqlalchemy import Connection, select

from verimu.catalog.adapters.popularity_lists import POPULARITY_ONLY, SOURCE_PREFIX
from verimu.catalog.history.snapshots import SnapshotSummary, latest_closed
from verimu.catalog.model.tables import popularity_match, source, source_record
from verimu.catalog.normalize.keys import comparison_key as key_of
from verimu.catalog.popularity import songs as S
from verimu.catalog.popularity import trial as T

CANDIDATE = 90
"""Token-set similarity (0-100) of title keys, and of film keys, at or above which a
recording is a candidate for a list entry (design §14.1 step 3)."""
MATCHER_VERSION = "list-matcher-3"
LIST_THRESHOLD = "P-15"
"""The list-match threshold (product owner, 2026-12-24): the list rules (slice 8b) match at
or above it. The exact rule keeps P-05, so no match it makes changes."""
SPACED_FILM = 92
"""Similarity (0-100) of film and album keys with the spaces removed ("Chit Chor" =
"Chitchor"), for the list rules."""
OLD_STYLE_LISTS = frozenset({"list_purani_filmon_ka_sangeet"})
"""Lists written in the old ITRANS-like style ("mai.n", "meray")."""
ANNOTATIONS = frozenset({
    "femal", "mal", "f", "m", "solo", "duet", "sad", "hapy", "remiks", "version", "part",
    "revival", "reprise", "revisit", "unpluged", "bonus", "slo", "fast", "trak", "dialog",
    "instrumental", "titl", "i", "ii", "1", "2", "3"})
"""Trailing words that mark a version, not the song (folded: female -> femal)."""
_BRACKETS = re.compile(r"\([^)]*\)|\[[^\]]*\]")
WEAK_CANDIDATE = 75
"""Similarity (0-100) at or above which the spelling rule (slice 11a) shows a song on the
entry's film as a candidate. Under P-15 it is never matched automatically: the entry stays
weak, for the curator."""
LEADING_CALLS = frozenset({"o", "a", "e", "ai", "re", "ha", "la", "ho", "oh", "are", "aji"})
"""Calls a list may write before the opening words ("o jane wale", "aa ha ha"), folded;
the spelling rule also tries the title without them."""
_ALT_FILM = re.compile(r"\s+aka\s+|/", re.IGNORECASE)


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
    credits: tuple[str, ...] = ()
    """The entry's singers and music directors, as written; a tie-breaker only."""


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
    rule: str = ""
    """For a match: exact (title and film keys at P-05), list (the list rules at P-15),
    credits (the list rules, with singers or music directors picking the song) or family
    (versions of one song on one film, counted for each)."""
    recordings: tuple[int, ...] = ()
    """Every recording the entry counts for: one, or one per song of a version family."""


@dataclass
class Catalog:
    """What matching needs to know about the recordings."""
    recs: dict[int, S.Rec]
    album_names: dict[int, str]
    song_of: dict[int, int]
    originals: dict[int, int]
    """Song -> its original recording."""
    credit_keys: dict[int, tuple[str, ...]] = field(default_factory=dict)
    """Recording -> comparison keys of its singers' and music directors' names."""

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
        self._spaced_ids = sorted(self.album_key)
        self._spaced = ["".join(self.album_key[a].split()) for a in self._spaced_ids]
        self._folded = [spelling_fold(self.album_key[a], film=True) for a in self._spaced_ids]

    def albums_spaced(self, film_key: str) -> list[tuple[int, float]]:
        """Albums whose key, with spaces removed, scores at least SPACED_FILM against the
        film's key with spaces removed."""
        squashed = "".join(film_key.split())
        if len(squashed) < 4:
            return []
        hits = process.extract(squashed, self._spaced, scorer=fuzz.ratio,
                               score_cutoff=SPACED_FILM, limit=20)
        return sorted((self._spaced_ids[i], score) for _, score, i in hits)

    def albums_folded(self, film_key: str) -> list[tuple[int, float]]:
        """Albums whose spelling-folded key scores at least SPACED_FILM against the film's
        (slice 11a). A folded name under four letters ("CID" = "C. I. D.") must be equal."""
        folded = spelling_fold(film_key, film=True)
        if not folded:
            return []
        if len(folded) < 4:
            return [(a, 100.0) for a, f in zip(self._spaced_ids, self._folded, strict=True)
                    if f == folded]
        hits = process.extract(folded, self._folded, scorer=fuzz.ratio,
                               score_cutoff=SPACED_FILM, limit=20)
        return sorted((self._spaced_ids[i], score) for _, score, i in hits)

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


def match_entry(entry: Entry, cat: Catalog, threshold: float,
                list_threshold: float | None = None) -> Outcome:
    """The exact rule first, unchanged; the list rules (slice 8b) only for an entry it does
    not match; the spelling rule (slice 11a) only for an entry they leave weak or unmatched.
    So no earlier match is lost or moved, and an entry found in two songs stays ambiguous,
    for the curator. Without `list_threshold` only the exact rule runs."""
    out = match_exact(entry, cat, threshold)
    if out.status in ("matched", "bad") or list_threshold is None:
        return out
    # None matched: keep the more telling outcome (ambiguous, then weak, then unmatched);
    # on a tie, the earlier rule's.
    rank = {"unmatched": 0, "weak": 1, "ambiguous": 2}
    for rule in (match_by_list_rules, match_by_spelling):
        if rule is match_by_spelling and out.status == "ambiguous":
            break
        later = rule(entry, cat, list_threshold)
        if later.status == "matched":
            return later
        if rank[later.status] > rank[out.status]:
            out = later
    return out


def match_exact(entry: Entry, cat: Catalog, threshold: float) -> Outcome:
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
    return Outcome(entry, "matched", rid, score, candidates[:20], "exact", (rid,))


# --- List rules (slice 8b; product owner, 2026-12-24) ------------------------------------


def strip_annotations(key: str) -> str:
    """Drop trailing version words (female, part 2, remix, ...); one word always stays."""
    words = key.split()
    while len(words) > 1 and words[-1] in ANNOTATIONS:
        words.pop()
    return " ".join(words)


def list_title_key(title: str, list_name: str) -> str:
    """An entry title's key for the list rules: bracketed notes ("(F)", "(2)", "[sad
    version]") and ellipses dropped; for old-style lists, "mai.n" -> "main" and a final
    "-ay" -> "-e" ("meray" -> "mere"); then the usual key, without version words."""
    t = _BRACKETS.sub(" ", title).replace("\u2026", " ").replace("...", " ")
    if list_name in OLD_STYLE_LISTS:
        t = re.sub(r"\.n", "n", t)
        t = re.sub(r"(?<=[a-zA-Z]{2})ay\b", "e", t)
    return strip_annotations(key_of(t))


def opening_similarity(a: str, b: str) -> float:
    """Similarity (0-100) of the shorter key with as many opening words of the longer one
    ("dil dundt hai fir vahi" against "dil dundt hai fir vahi fursat ke rat din"). Needs at
    least two words."""
    wa, wb = a.split(), b.split()
    n = min(len(wa), len(wb))
    if n < 2:
        return 0.0
    return fuzz.ratio(" ".join(wa[:n]), " ".join(wb[:n]))


def list_title_score(entry_key: str, rec: S.Rec) -> float:
    """The list rules' title similarity (0-100): the whole title, its opening words, or the
    opening words of the lyrics. Not token-set, so a short catalog title inside a long entry
    title is not a match by itself."""
    title = strip_annotations(rec.title_key or "")
    score = max(fuzz.ratio(entry_key, title), opening_similarity(entry_key, title))
    n = len(entry_key.split())
    if n >= 3:
        for lyrics in (rec.lyrics_roman, rec.lyrics_devanagari):
            if lyrics:
                score = max(score, fuzz.ratio(entry_key, " ".join(lyrics.split()[:n])))
    return score


def _credited(entry: Entry, rid: int, cat: Catalog) -> bool:
    names = [k for k in (key_of(n) for n in entry.credits) if k]
    return any(fuzz.token_set_ratio(a, b) >= CANDIDATE
               for a in names for b in cat.credit_keys.get(rid, ()))


def _family(strong: list[tuple[int, float]], cat: Catalog) -> bool:
    """Versions of one song: all on one film, every title the other's opening or inside it
    (male and female, part 1 and 2, solo and duet)."""
    if len({cat.recs[r].album_id for r, _ in strong}) != 1:
        return False
    keys = [strip_annotations(cat.recs[r].title_key or "") for r, _ in strong]
    return all(a in b or b in a or opening_similarity(a, b) >= CANDIDATE
               for i, a in enumerate(keys) for b in keys[i + 1:])


def match_by_list_rules(entry: Entry, cat: Catalog, list_threshold: float) -> Outcome:
    """Slice 8b (design §14.1 step 3): cleaned titles, opening words and lyrics, films with
    other spacing, the P-15 threshold; then year, credits and version families decide."""
    entry_key, film_key = list_title_key(entry.title, entry.list), key_of(entry.film)
    albums: dict[int, float] = {}
    for a, score in [*cat.albums_like(film_key), *cat.albums_spaced(film_key)]:
        albums[a] = max(score, albums.get(a, 0))
    candidates = []
    for album, film_score in sorted(albums.items()):
        for rid in cat.recs_of_album[album]:
            title_score = list_title_score(entry_key, cat.recs[rid])
            if title_score >= CANDIDATE:
                candidates.append((rid, round(min(title_score, film_score) / 100, 4)))
    return _decide(entry, cat, candidates, list_threshold, "list")


def _decide(entry: Entry, cat: Catalog, candidates: list[tuple[int, float]],
            list_threshold: float, rule: str) -> Outcome:
    """The list rules' decision (slice 8b): strong candidates at P-15 in one song match;
    year, then credits, then a version family decide between songs; else ambiguous."""
    if not candidates:
        return Outcome(entry, "unmatched")
    candidates.sort(key=lambda c: (-c[1], c[0]))
    strong = [c for c in candidates if c[1] >= list_threshold]
    if not strong:
        return Outcome(entry, "weak", candidates=candidates[:20])

    def songs(cs: list[tuple[int, float]]) -> set[int]:
        return {cat.song_of[r] for r, _ in cs}

    if len(songs(strong)) > 1 and entry.year is not None:
        strong = [c for c in strong if cat.recs[c[0]].year == entry.year] or strong
    if len(songs(strong)) > 1:
        by_credits = [c for c in strong if _credited(entry, c[0], cat)]
        if by_credits and len(songs(by_credits)) < len(songs(strong)):
            strong, rule = by_credits, _sub_rule(rule, "credits")

    def best(c: tuple[int, float]) -> tuple:
        r = cat.recs[c[0]]
        return (-c[1], r.year != entry.year, cat.originals[cat.song_of[r.id]] != r.id, r.id)

    if len(songs(strong)) == 1:
        rid, score = min(strong, key=best)
        return Outcome(entry, "matched", rid, score, candidates[:20], rule, (rid,))
    if _family(strong, cat):
        per_song = {}
        for c in sorted(strong, key=best):
            per_song.setdefault(cat.song_of[c[0]], c)
        picked = sorted(per_song.values(), key=best)
        return Outcome(entry, "matched", picked[0][0], picked[0][1], candidates[:20],
                       _sub_rule(rule, "family"), tuple(sorted(r for r, _ in picked)))
    return Outcome(entry, "ambiguous", candidates=candidates[:20])


def _sub_rule(rule: str, how: str) -> str:
    """The list rules' names stay as in slice 8b (credits, family); the spelling rule's
    are spelling_credits and spelling_family."""
    return how if rule == "list" else f"{rule}_{how}"


# --- Spelling rule (slice 11a; product owner, 2027-01-01) --------------------------------


def _fold_word(word: str) -> str:
    word = word.replace("d", "r")                              # ड़ is written d or r
    word = re.sub("(?<=[aeiou])y(?=[aeiou])|(?<=[aeiou])y$", "", word)   # huyi = hui
    word = re.sub("[aeiou]+", "a", word)                       # one vowel: mun = man
    if len(word) > 2:
        word = re.sub("(?<=a)n$", "", word)                    # final nasal: men = me
    return re.sub("m(?=[^aeiou])", "n", word)


def spelling_fold(key: str, film: bool = False) -> str:
    """A lossy fold of a comparison key for list entries only (slice 11a): every vowel is
    one letter, d and r are one, a glide y and a final nasal n are dropped, and the spaces
    go ("pehla pehla pyaar" = "pahla pahla pyar", "tuj ko" = "tujko"). For a film, "and"
    is dropped too ("Romeo & Juliet" = "Romeo and Juliet"). Used only to compare; it is
    never stored or shown."""
    words = key.split()
    if film:
        words = [w for w in words if w != "and"] or words
    return "".join(_fold_word(w) for w in words)


def _folded_opening(a: str, b: str) -> float:
    """Similarity (0-100) of the shorter folded key with as many opening letters of the
    longer one. Needs at least ten letters."""
    n = min(len(a), len(b))
    return fuzz.ratio(a[:n], b[:n]) if n >= 10 else 0.0


def _title_variants(entry_key: str) -> list[tuple[str, int]]:
    """(folded key, word count) of the entry's title, and of it without leading calls."""
    words = entry_key.split()
    out = [(spelling_fold(entry_key), len(words))]
    while len(words) > 2 and words[0] in LEADING_CALLS:
        words = words[1:]
        out.append((spelling_fold(" ".join(words)), len(words)))
    return out


def spelling_title_score(variants: list[tuple[str, int]], rec: S.Rec) -> float:
    """The spelling rule's title similarity (0-100): the folded title, its opening letters,
    or the opening words of the lyrics, folded. The opening needs two words in the
    catalog title, so a one-word title is not a match for a longer entry."""
    title = strip_annotations(rec.title_key or "")
    folded, opening_ok = spelling_fold(title), len(title.split()) >= 2
    score = 0.0
    for v, n in variants:
        score = max(score, fuzz.ratio(v, folded),
                    _folded_opening(v, folded) if opening_ok and n >= 2 else 0.0)
        if n >= 3:
            for lyrics in (rec.lyrics_roman, rec.lyrics_devanagari):
                if lyrics:
                    score = max(score, fuzz.ratio(v, spelling_fold(" ".join(lyrics.split()[:n]))))
    return score


def film_names(film: str) -> list[str]:
    """The keys of the film names an entry gives: "Rang Raliyan aka Pathan" and
    "Gaaon Ki Gori/Village Girl" name two."""
    names = [key_of(n) for n in [film, *_ALT_FILM.split(film)]]
    return list(dict.fromkeys(n for n in names if n))


def match_by_spelling(entry: Entry, cat: Catalog, list_threshold: float) -> Outcome:
    """Slice 11a: for an entry the earlier rules do not match. Films by any name the entry
    gives, with the spelling fold; titles with the fold and without leading calls. Songs at
    P-15 match as in the list rules; songs from WEAK_CANDIDATE to P-15 are candidates only."""
    variants = _title_variants(list_title_key(entry.title, entry.list))
    albums: dict[int, float] = {}
    for name in film_names(entry.film):
        for a, score in [*cat.albums_like(name), *cat.albums_spaced(name),
                         *cat.albums_folded(name)]:
            albums[a] = max(score, albums.get(a, 0))
    candidates = []
    for album, film_score in sorted(albums.items()):
        for rid in cat.recs_of_album[album]:
            title_score = spelling_title_score(variants, cat.recs[rid])
            if title_score >= WEAK_CANDIDATE:
                candidates.append((rid, round(min(title_score, film_score) / 100, 4)))
    return _decide(entry, cat, candidates, list_threshold, "spelling")


def match_all(entries: list[Entry], cat: Catalog, threshold: float,
              list_threshold: float | None = None) -> list[Outcome]:
    return [match_entry(e, cat, threshold, list_threshold)
            for e in sorted(entries, key=lambda e: e.record_id)]


def recording_credit_keys(conn: Connection, ids: list[int]) -> dict[int, tuple[str, ...]]:
    """Recording -> comparison keys of its current singers and music directors."""
    people: dict[int, set[int]] = defaultdict(set)
    for fld in ("singers", "music_director"):
        for r in T._current(conn, fld, ids):
            people[r.entity_id] |= T._persons(r.value)
    names = T._names(conn, "person", {p for ps in people.values() for p in ps})
    return {rid: tuple(sorted({key_of(names[p]) for p in ps if isinstance(names.get(p), str)}))
            for rid, ps in sorted(people.items())}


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
                   p.get("year"), tuple(p.get("problems") or ()),
                   tuple(n for col in ("singers", "music_director")
                         for n in (p.get(col) or []) if isinstance(n, str)))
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
        if o.status == "matched":
            per[o.entry.list][f"matched_{o.rule}"] += 1
    keys = ("entries", "matched", "matched_exact", "matched_list", "matched_credits",
            "matched_family", "matched_spelling", "matched_spelling_credits",
            "matched_spelling_family", "ambiguous", "weak", "unmatched", "bad")
    return {name: {k: c[k] for k in keys} for name, c in sorted(per.items())}
