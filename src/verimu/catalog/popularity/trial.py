"""The popularity trial cut, part 1: views (D-1 proposal §6, design §14.1).

Reads the seeded catalog, the frozen source snapshot (for the linked videos) and the latest
`youtube_views` snapshot. Writes nothing to the catalog except its pipeline run; the
figures go to the run report and to CSV files for the product owner to check.
"""

import csv
import random
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, select

from verimu.catalog.adapters import pg_source, youtube_views
from verimu.catalog.history.snapshots import frozen_snapshots, latest_closed
from verimu.catalog.model.tables import (
    comparison_key,
    entity_origin,
    field_value,
    source,
    source_record,
    source_snapshot,
)
from verimu.catalog.normalize.keys import KEY_VERSION
from verimu.catalog.normalize.keys import comparison_key as key_of
from verimu.catalog.popularity import songs as S

VIEWS_POPULAR = 1_000_000
"""Views at or above which a song is popular by views (product manager, 2026-12-14)."""
PRE_1990 = ("1930s", "1940s", "1950s", "1960s", "1970s", "1980s")
CHECK_DECADES = ("1950s", "1960s", "1970s", "1980s")
# The larger search sample (D-1 §6a add-on, product owner 2026-12-20).
EXTEND_DECADES = ("1950s", "1960s", "1970s", "1980s", "1990s", "2000s", "2010s")
EXTEND_PER_DECADE = 300
"""Decades whose upload counts curators check (product owner, 2026-12-15)."""
VIEW_BANDS = ((VIEWS_POPULAR, "1M or more"), (100_000, "100k to 1M"), (0, "under 100k"))


class TrialError(RuntimeError):
    """The trial cannot run yet."""


def _current(conn: Connection, fld: str, ids: list[int] | None = None) -> Iterator[Any]:
    newer = field_value.alias("newer")
    q = select(field_value.c.id, field_value.c.entity_id, field_value.c.value).where(
        field_value.c.entity_type == "recording", field_value.c.field == fld,
        ~select(newer.c.id).where(newer.c.supersedes_id == field_value.c.id).exists())
    if ids is None:
        yield from conn.execute(q)
        return
    for i in range(0, len(ids), 5000):
        yield from conn.execute(q.where(field_value.c.entity_id.in_(ids[i:i + 5000])))


def _persons(value: Any) -> frozenset[int]:
    if isinstance(value, dict):
        return frozenset(p for p in value.get("persons") or [] if isinstance(p, int))
    return frozenset()


@dataclass
class Loaded:
    recs: list[S.Rec]
    titles: dict[int, str]
    album_names: dict[int, str]
    links: S.LinkCheck
    views_snapshot: int | None
    videos: dict[str, dict]
    unparsed_links: int
    searched: dict[int, dict] = field(default_factory=dict)
    """Recording id -> its upload search."""
    lyrics_of: dict[int, str] = field(default_factory=dict)
    album_key_of: dict[int, str] = field(default_factory=dict)
    person_keys: dict[int, tuple[str, ...]] = field(default_factory=dict)


def video_links(conn: Connection, column: str) -> tuple[dict[int, str], int]:
    """Recording id -> linked video id, from the frozen source snapshot; and the number of
    non-empty links that are not recognisable YouTube links."""
    frozen = {s.source: s for s in frozen_snapshots(conn)}
    if pg_source.SOURCE_NAME not in frozen:
        raise TrialError("No frozen source snapshot: ingest, freeze and seed first.")
    rows = conn.execute(
        select(entity_origin.c.entity_id, source_record.c.payload[column].astext)
        .join(entity_origin, (entity_origin.c.natural_key == source_record.c.source_record_key)
              & (entity_origin.c.entity_type == "recording"))
        .where(source_record.c.snapshot_id == frozen[pg_source.SOURCE_NAME].id))
    links, unparsed = {}, 0
    for rec_id, url in rows:
        vid = youtube_views.video_id(url)
        if vid:
            links[rec_id] = vid
        elif url and url.strip():
            unparsed += 1
    return links, unparsed


def _names(conn: Connection, entity_type: str, ids: Iterable[int]) -> dict[int, Any]:
    newer = field_value.alias("newer")
    ids = sorted(set(ids))
    out: dict[int, Any] = {}
    for i in range(0, len(ids), 5000):
        out.update(dict(conn.execute(
            select(field_value.c.entity_id, field_value.c.value).where(
                field_value.c.entity_type == entity_type, field_value.c.field == "name",
                field_value.c.entity_id.in_(ids[i:i + 5000]),
                ~select(newer.c.id).where(newer.c.supersedes_id == field_value.c.id)
                .exists())).all()))
    return out


def remix_by_category(conn: Connection) -> set[int]:
    """Recordings the source tags with a remix category (design §14.2 step 1)."""
    return {r.entity_id for r in _current(conn, "categories")
            if isinstance(r.value, list) and any("remix" in str(t).lower() for t in r.value)}


def remix_recordings(conn: Connection) -> set[int]:
    """Remix recordings: a remix category, or "remix" in the title key (as in `load`)."""
    newer = field_value.alias("newer")
    titled = conn.execute(
        select(field_value.c.entity_id)
        .join(comparison_key, (comparison_key.c.field_value_id == field_value.c.id)
              & (comparison_key.c.key_version == KEY_VERSION))
        .where(field_value.c.entity_type == "recording", field_value.c.field == "title_roman",
               comparison_key.c.key.contains("remix"),
               ~select(newer.c.id).where(newer.c.supersedes_id == field_value.c.id).exists())
    ).scalars()
    return remix_by_category(conn) | set(titled)


def searches(conn: Connection) -> dict[int, dict]:
    """Recording id -> its latest upload search (payload with query and results)."""
    out: dict[int, dict] = {}
    rows = conn.execute(
        select(source_record.c.source_record_key, source_record.c.payload)
        .join(source_snapshot, source_snapshot.c.id == source_record.c.snapshot_id)
        .join(source, source.c.id == source_snapshot.c.source_id)
        .where(source.c.name == youtube_views.SEARCH_SOURCE,
               source_snapshot.c.closed_at.is_not(None))
        .order_by(source_record.c.id))
    for key, payload in rows:
        out[int(key.removeprefix("recording:"))] = payload
    return out


def load(conn: Connection, video_column: str = "video_url", require_views: bool = True
         ) -> Loaded:
    """Recordings, songs and view data from the catalog. Without `require_views`, a catalog
    with no view-count snapshot loads with no videos (list matching needs no views)."""
    snap = latest_closed(conn, youtube_views.SOURCE_NAME)
    if snap is None and require_views:
        raise TrialError("No view-count snapshot yet: run `verimu catalog ingest views` first.")
    links, unparsed = video_links(conn, video_column)

    newer = field_value.alias("newer")
    titles, title_keys = {}, {}
    rows = conn.execute(
        select(field_value.c.entity_id, field_value.c.value, comparison_key.c.key)
        .join(comparison_key, (comparison_key.c.field_value_id == field_value.c.id)
              & (comparison_key.c.key_version == KEY_VERSION))
        .where(field_value.c.entity_type == "recording", field_value.c.field == "title_roman",
               ~select(newer.c.id).where(newer.c.supersedes_id == field_value.c.id).exists()))
    for rec_id, value, key in rows:
        titles[rec_id] = value
        title_keys[rec_id] = key
    years = {r.entity_id: r.value for r in _current(conn, "release_year")
             if isinstance(r.value, int)}
    albums = {r.entity_id: r.value.get("album_id") for r in _current(conn, "album")
              if isinstance(r.value, dict)}
    composers = {r.entity_id: _persons(r.value) for r in _current(conn, "music_director")}
    remix = remix_by_category(conn)
    rec_ids = set(conn.execute(select(entity_origin.c.entity_id)
                               .where(entity_origin.c.entity_type == "recording")).scalars())

    counts = Counter(k for k in title_keys.values() if k not in S.JUNK_TITLE_KEYS)
    shared = sorted(r for r, k in title_keys.items() if counts.get(k, 0) > 1)
    lyrics: dict[str, dict[int, str]] = {"lyrics_roman": {}, "lyrics_devanagari": {}}
    for fld, out in lyrics.items():
        for r in _current(conn, fld, shared):
            if isinstance(r.value, str) and r.value.strip():
                out[r.entity_id] = key_of(r.value)

    recs = [S.Rec(id=i, title_key=title_keys.get(i), year=years.get(i), album_id=albums.get(i),
                  composers=composers.get(i, frozenset()),
                  remix=i in remix or "remix" in (title_keys.get(i) or ""),
                  lyrics_roman=lyrics["lyrics_roman"].get(i),
                  lyrics_devanagari=lyrics["lyrics_devanagari"].get(i), video=links.get(i))
            for i in sorted(rec_ids)]
    videos = {r.source_record_key: r.payload for r in conn.execute(
        select(source_record.c.source_record_key, source_record.c.payload)
        .where(source_record.c.snapshot_id == snap.id))} if snap else {}
    album_names = {k: v for k, v in _names(conn, "album", albums.values()).items()
                   if isinstance(v, str)}

    # Links whose video title does not match the song title, and searched songs: these need
    # the lyrics (of every song, not only shared titles) and, for searches, the people.
    searched = searches(conn)
    to_check = S.needs_lyrics_check(recs, videos, key_of)
    need_text = sorted(set(to_check) | set(searched))
    lyrics_of: dict[int, str] = {}
    for fld in ("lyrics_roman", "lyrics_devanagari"):
        for r in _current(conn, fld, need_text):
            if isinstance(r.value, str) and r.value.strip():
                lyrics_of[r.entity_id] = (lyrics_of.get(r.entity_id, "") + " "
                                          + key_of(r.value)).strip()
    album_key_of = {i: key_of(album_names[albums[i]]) for i in need_text
                    if albums.get(i) in album_names}
    links_check = S.check_links([r for r in recs if r.id in set(to_check)], videos, lyrics_of,
                                album_key_of, key_of)
    people: dict[int, set[int]] = defaultdict(set)
    for fld in ("singers", "music_director"):
        for r in _current(conn, fld, sorted(searched)):
            people[r.entity_id] |= _persons(r.value)
    person_names = _names(conn, "person", {p for ps in people.values() for p in ps})
    person_keys = {rid: tuple(sorted({key_of(person_names[p]) for p in ps
                                      if isinstance(person_names.get(p), str)}))
                   for rid, ps in people.items()}
    return Loaded(recs, titles, album_names, links_check, snap.id if snap else None, videos,
                  unparsed,
                  searched, lyrics_of, album_key_of, person_keys)


def decade_of(year: int | None) -> str:
    return f"{year // 10 * 10}s" if year is not None else "unknown"


def band_of(views: int) -> str:
    return next(label for floor, label in VIEW_BANDS if views >= floor)


@dataclass
class Computed:
    recs: dict[int, S.Rec]
    grouping: S.Grouping
    members: dict[int, list[int]]
    originals: dict[int, int]
    use: S.VideoUse
    linked_views: dict[int, int]
    """Song id -> views of its credited linked videos."""
    found: dict[int, list[tuple[dict, bool, str]]]
    """Song id -> uploads found by search: (video, counted, reason)."""
    views: dict[int, int]
    """Song id -> the views that decide the segment: linked uploads only (D-1 §6a, option 1,
    product owner 2026-12-20). Searched uploads count for no song."""
    searched_views: dict[int, int]
    """Song id -> linked and found uploads, each video counted once: what the search sample
    measures and the curator upload checks show, never a segment."""


def compute(data: Loaded) -> Computed:
    recs = {r.id: r for r in data.recs}
    grouping = S.group_songs(data.recs)
    members = grouping.members()
    originals = S.originals(data.recs, grouping, S.compilation_albums(data.recs))
    use = S.credit_videos(data.recs, grouping.song_of, data.videos, data.links.wrong)
    linked_views = S.song_views(use, data.videos)
    songs_with_title: dict[str, set[int]] = defaultdict(set)
    for r in data.recs:
        if r.title_key:
            songs_with_title[r.title_key].add(grouping.song_of[r.id])
    found: dict[int, list[tuple[dict, bool, str]]] = defaultdict(list)
    counted: dict[int, dict[str, int]] = defaultdict(dict)
    for song, vs in use.credited.items():
        for v in vs:
            counted[song][v] = data.videos[v]["views"]
    for rid, search in data.searched.items():
        if rid not in recs:
            continue
        r, song = recs[rid], grouping.song_of[rid]
        facts = S.SongFacts(
            title_key=r.title_key,
            text=f"{r.title_key or ''} {data.lyrics_of.get(rid, '')}".strip(),
            album_key=data.album_key_of.get(rid), person_keys=data.person_keys.get(rid, ()),
            unique_title=len(songs_with_title.get(r.title_key or "", ())) <= 1)
        for video in search.get("results", []):
            ok, why = S.match_upload(video, facts, key_of)
            found[song].append((video, ok, why))
            if ok:
                counted[song][video["video_id"]] = video["views"]
    searched_views = {song: sum(vs.values()) for song, vs in counted.items() if vs}
    return Computed(recs, grouping, members, originals, use, linked_views, found,
                    linked_views, searched_views)


def uploads_of(c: Computed, data: Loaded, song: int) -> list[dict[str, Any]]:
    """The uploads counted for a song, most viewed first: what a curator checks."""
    out: dict[str, dict[str, Any]] = {}
    for v in c.use.credited.get(song, ()):
        p = data.videos[v]
        out[v] = {"video": v, "views": p["views"], "title": p.get("title"),
                  "channel": p.get("channel"), "how": "linked in the source"}
    for p, ok, why in c.found.get(song, ()):
        if ok and p["video_id"] not in out:
            out[p["video_id"]] = {"video": p["video_id"], "views": p["views"],
                                  "title": p.get("title"), "channel": p.get("channel"),
                                  "how": f"found by search: {why}"}
    return sorted(out.values(), key=lambda u: -u["views"])


def song_decade(c: Computed, song: int) -> str:
    return decade_of(c.recs[c.originals[song]].year)


def draw_sample(c: Computed, size: int, seed: int,
                decades: tuple[str, ...] = PRE_1990) -> list[dict[str, Any]]:
    """A seeded sample of songs from `decades` that the linked videos do not make popular,
    spread over the decades in proportion to their number of such songs."""
    by_decade: dict[str, list[int]] = defaultdict(list)
    for song in sorted(c.members):
        d = song_decade(c, song)
        if d in decades and c.views.get(song, 0) < VIEWS_POPULAR:
            by_decade[d].append(song)
    total = sum(len(v) for v in by_decade.values())
    if not total:
        return []
    shares = {d: size * len(v) / total for d, v in by_decade.items()}
    quota = {d: int(x) for d, x in shares.items()}
    for d in sorted(shares, key=lambda d: -(shares[d] - quota[d]))[:size - sum(quota.values())]:
        quota[d] += 1
    rng = random.Random(seed)
    sample = []
    for d in sorted(by_decade):
        for song in sorted(rng.sample(by_decade[d], min(quota[d], len(by_decade[d])))):
            sample.append({"song": song, "recording": c.originals[song], "decade": d})
    return sample


def extend_sample(c: Computed, existing: list[dict[str, Any]], per_decade: int, seed: int,
                  decades: tuple[str, ...] = EXTEND_DECADES) -> list[dict[str, Any]]:
    """Songs added to the search sample so each of `decades` holds `per_decade` (D-1 §6a
    add-on). Drawn with `seed` from the decade's songs that the linked videos do not make
    popular and that are not sampled yet; the existing sample is kept as it is."""
    have = Counter(e["decade"] for e in existing)
    taken = {c.grouping.song_of[e["recording"]] for e in existing
             if e["recording"] in c.grouping.song_of}
    by_decade: dict[str, list[int]] = defaultdict(list)
    for song in sorted(c.members):
        d = song_decade(c, song)
        if d in decades and song not in taken and c.views.get(song, 0) < VIEWS_POPULAR:
            by_decade[d].append(song)
    rng = random.Random(seed)
    added = []
    for d in sorted(decades):
        need = max(0, per_decade - have[d])
        for song in sorted(rng.sample(by_decade[d], min(need, len(by_decade[d])))):
            added.append({"song": song, "recording": c.originals[song], "decade": d})
    return added


def run_trial(data: Loaded, out_dir: Path, sample: list[dict] | None = None) -> dict[str, Any]:
    c = compute(data)
    recs, members, originals, use, views = c.recs, c.members, c.originals, c.use, c.views
    grouping = c.grouping

    per_decade: dict[str, Counter] = defaultdict(Counter)
    popular_rows = []
    for song, ms in members.items():
        orig = recs[originals[song]]
        d = per_decade[decade_of(orig.year)]
        d["songs"] += 1
        d["recordings"] += len(ms)
        if song in views:
            d["with view signal"] += 1
            d[band_of(views[song])] += 1
            if views[song] >= VIEWS_POPULAR:
                popular_rows.append((views[song], song, orig, len(ms)))
        else:
            d["no view signal"] += 1
    decades = sorted(per_decade, key=lambda k: (k == "unknown", k))
    columns = ["songs", "recordings", "with view signal", "1M or more", "100k to 1M",
               "under 100k", "no view signal"]
    table = []
    for k in decades + ["total"]:
        n = per_decade[k] if k != "total" else sum(per_decade.values(), Counter())
        row = {"decade": k, **{col: n[col] for col in columns}}
        share = 100 * n["1M or more"] / n["songs"] if n["songs"] else 0
        row["popular by views %"] = round(share, 1)
        table.append(row)

    # Links not credited because the video names a different song.
    mismatches = [(recs[i], recs[i].video, data.videos[recs[i].video].get("title") or "")
                  for i in sorted(data.links.wrong)]

    out_dir.mkdir(parents=True, exist_ok=True)
    _write_outputs(out_dir, data, grouping, use, popular_rows, mismatches, table, columns)
    sample_report = _sample_report(c, data, sample or [], out_dir)
    multi = sum(1 for ms in members.values() if len(ms) > 1)
    return {
        "views_snapshot": data.views_snapshot,
        "parameters": {"views_popular": VIEWS_POPULAR, "lyrics_same": S.LYRICS_SAME,
                       "lyrics_borderline": S.LYRICS_BORDERLINE,
                       "title_same": S.TITLE_SAME,
                       "title_word_match": S.TITLE_WORD_MATCH},
        "recordings": len(data.recs), "songs": len(members),
        "songs_with_several_recordings": multi,
        "recordings_in_those_songs": sum(len(ms) for ms in members.values() if len(ms) > 1),
        "grouping": {"shared_title_recordings": grouping.shared_title_recordings,
                     "shared_title_without_lyrics": grouping.shared_title_without_lyrics,
                     "junk_title_recordings": grouping.junk_title_recordings,
                     "pairs_compared": grouping.pairs_compared,
                     "borderline_pairs": len(grouping.borderline),
                     "near_title_pairs": grouping.near_title_pairs,
                     "joined_by_near_title": grouping.joined_by_near_title},
        "videos": {"linked_recordings": sum(1 for r in data.recs if r.video),
                   "unparsed_links": data.unparsed_links,
                   "distinct_linked": len({r.video for r in data.recs if r.video}),
                   "credited": sum(len(v) for v in use.credited.values()),
                   "medley": len(use.medley), "unavailable": len(use.unavailable),
                   "shared_between_songs": len(use.shared_between_songs),
                   "count_hidden": len(use.no_count),
                   "links_to_a_different_song": len(data.links.wrong),
                   "accepted_by_lyrics": len(data.links.by_lyrics),
                   "only_linked_as_different_song": len(use.wrong_song)},
        "popular_by_views": len(popular_rows),
        "search_sample": sample_report,
        "per_decade": table,
    }


def _write_outputs(out_dir: Path, data: Loaded, grouping: S.Grouping, use: S.VideoUse,
                   popular_rows, mismatches, table, columns) -> None:
    recs = {r.id: r for r in data.recs}

    def album(rec: S.Rec) -> str:
        return data.album_names.get(rec.album_id, "") if rec.album_id else ""

    def write(name: str, header: list[str], rows) -> None:
        with (out_dir / name).open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)

    write("per_decade.csv", ["decade", *columns, "popular by views %"],
          ([r["decade"], *(r[c] for c in columns), r["popular by views %"]] for r in table))
    write("borderline_lyrics_pairs.csv",
          ["score", "title", "recording a", "film or album a", "year a",
           "recording b", "film or album b", "year b"],
          ([round(p.score, 1), data.titles.get(p.a, ""), p.a, album(recs[p.a]), recs[p.a].year,
            p.b, album(recs[p.b]), recs[p.b].year]
           for p in sorted(grouping.borderline, key=lambda p: -p.score)))
    write("popular_by_views.csv",
          ["views", "song", "original recording", "title", "film or album", "year",
           "recordings in song"],
          ([v, s, o.id, data.titles.get(o.id, ""), album(o), o.year, n]
           for v, s, o, n in sorted(popular_rows, key=lambda t: -t[0])))
    write("medley_videos.csv", ["video", "views", "video title", "channel"],
          ([v, data.videos[v].get("views"), data.videos[v].get("title"),
            data.videos[v].get("channel")]
           for v in sorted(use.medley, key=lambda v: -(data.videos[v].get("views") or 0))))
    write("links_to_a_different_song.csv",
          ["recording", "song title", "film or album", "video", "views", "video title"],
          ([r.id, data.titles.get(r.id, ""), album(r), v, data.videos[v].get("views"), t]
           for r, v, t in sorted(mismatches, key=lambda m: -(data.videos[m[1]].get("views") or 0))))


def _sample_report(c: Computed, data: Loaded, sample: list[dict], out_dir: Path
                   ) -> dict[str, Any]:
    """How much searching for other uploads changes the sampled songs (D-1 §6)."""
    per: dict[str, Counter] = defaultdict(Counter)
    rows = []
    for entry in sample:
        # The song is looked up from the recording: song ids change when songs group
        # differently, for example on another catalog (slice 7 import).
        rid = entry["recording"]
        if rid not in c.recs:
            continue
        song = c.grouping.song_of[rid]
        d = per[entry["decade"]]
        d["sampled"] += 1
        if rid not in data.searched:
            continue
        d["searched"] += 1
        before, after = c.linked_views.get(song, 0), c.searched_views.get(song, 0)
        found = [f for f in c.found.get(song, ()) if f[1]]
        d["with uploads found"] += bool(found)
        d["now popular"] += after >= VIEWS_POPULAR
        rows.append([entry["decade"], song, rid, data.titles.get(rid, ""),
                     data.album_names.get(c.recs[rid].album_id, ""), before, len(found), after,
                     after >= VIEWS_POPULAR, data.searched[rid].get("query", "")])
    table = []
    for k in sorted(per) + ["total"]:
        x = per[k] if k != "total" else sum(per.values(), Counter())
        share = 100 * x["now popular"] / x["searched"] if x["searched"] else 0
        table.append({"decade": k, "sampled": x["sampled"], "searched": x["searched"],
                      "with uploads found": x["with uploads found"],
                      "now popular": x["now popular"], "now popular %": round(share, 1)})
    with (out_dir / "search_sample.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["decade", "song", "recording", "title", "film or album", "linked views",
                    "uploads found", "total views", "now popular", "query"])
        w.writerows(sorted(rows, key=lambda r: -r[7]))
    with (out_dir / "found_uploads.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["song", "title", "video", "views", "counted", "reason", "video title",
                    "channel"])
        for entry in sample:
            song = c.grouping.song_of.get(entry["recording"])
            for p, ok, why in c.found.get(song, ()):
                w.writerow([song, data.titles.get(entry["recording"], ""),
                            p["video_id"], p.get("views"), ok, why, p.get("title"),
                            p.get("channel")])
    return {"per_decade": table}
