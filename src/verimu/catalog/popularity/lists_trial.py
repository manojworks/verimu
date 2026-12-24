"""Segment figures and the list trial cut (design §14.1 steps 5-6, D-1 proposal §6).

`segment_summary` is the report of a segment run and the totals the product owner reviews.
`run_lists_trial` writes the list part of `segment --trial` to CSV files; it changes
nothing in the catalog. Whole-catalog figures always carry the popular and long-tail split
(CLAUDE.md rule 9).
"""

import csv
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from verimu.catalog.popularity import lists as L
from verimu.catalog.popularity import trial

MAX_LISTS_COLUMN = 4
"""Songs on this many lists or more share the last column."""


def _list_bucket(n: int) -> str:
    return f"on {n} lists" if n < MAX_LISTS_COLUMN else f"on {MAX_LISTS_COLUMN}+ lists"


LIST_BUCKETS = [_list_bucket(n) for n in range(MAX_LISTS_COLUMN + 1)]
DECADE_COLUMNS = ["songs", *LIST_BUCKETS, "popular by views", "popular by lists",
                  "popular by both", "popular", "long-tail", "popular %", "watch list"]


def _decade_order(keys) -> list[str]:
    return sorted(keys, key=lambda k: (k == "unknown", k))


def segment_summary(c: trial.Computed, segs: dict[int, L.SongSegment], p11: int | None
                    ) -> dict[str, Any]:
    """Per decade and per list totals of a segment run, and the P-11 check (FR-05)."""
    per: dict[str, Counter] = defaultdict(Counter)
    per_list: dict[str, Counter] = defaultdict(Counter)
    for song, s in segs.items():
        d = per[trial.song_decade(c, song)]
        d["songs"] += 1
        d[_list_bucket(s.list_score)] += 1
        d["popular by views"] += s.by_views
        d["popular by lists"] += s.by_lists
        d["popular by both"] += s.by_views and s.by_lists
        d["popular"] += s.segment == "popular"
        d["long-tail"] += s.segment == "long_tail"
        d["watch list"] += s.list_score == 1
        for name in s.lists:
            p = per_list[name]
            p["songs"] += 1
            p["popular by lists"] += s.by_lists
            p["watch list"] += s.list_score == 1
    table = []
    for k in _decade_order(per) + ["total"]:
        n = per[k] if k != "total" else sum(per.values(), Counter())
        row = {"decade": k, **{col: n[col] for col in DECADE_COLUMNS if col != "popular %"}}
        row["popular %"] = round(100 * n["popular"] / n["songs"], 1) if n["songs"] else 0
        table.append(row)
    popular_originals = sum(1 for s in segs.values() if s.segment == "popular")
    return {
        "per_decade": table,
        "per_list": {name: dict(x) for name, x in sorted(per_list.items())},
        "songs": len(segs), "popular_originals": popular_originals,
        "long_tail_originals": len(segs) - popular_originals,
        "P-11": p11, "popular_exceeds_P11": p11 is not None and popular_originals > p11,
    }


def _write(path: Path, header: list[str], rows) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def run_lists_trial(data: trial.Loaded, c: trial.Computed, entries: list[L.Entry],
                    payloads: dict[int, dict[str, Any]], outcomes: list[L.Outcome],
                    rule: L.Rule, p11: int | None, out_dir: Path) -> dict[str, Any]:
    """The list trial cut. Matching is done in memory with the same rules as
    `lists match`, so the trial can run before anything is stored."""
    matched: dict[int, set[str]] = defaultdict(set)
    for o in outcomes:
        if o.status == "matched":
            for rid in o.recordings:
                matched[rid].add(o.entry.list)
    segs = L.segments(list(c.members), c.views, L.song_lists(c.grouping.song_of, matched), rule)
    summary = segment_summary(c, segs, p11)

    by_list_decade: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for o in outcomes:
        x = by_list_decade[o.entry.list, trial.decade_of(o.entry.year)]
        x["entries"] += 1
        x[o.status] += 1
    statuses = ["entries", "matched", "ambiguous", "weak", "unmatched", "bad"]
    list_rows = [[name, d, *(x[s] for s in statuses)]
                 for (name, d), x in sorted(by_list_decade.items(),
                                            key=lambda t: (t[0][0], t[0][1] == "unknown",
                                                           t[0][1]))]

    out_dir.mkdir(parents=True, exist_ok=True)
    _write(out_dir / "lists_per_decade.csv", ["decade", *DECADE_COLUMNS],
           ([r["decade"], *(r[col] for col in DECADE_COLUMNS)] for r in summary["per_decade"]))
    _write(out_dir / "list_entries.csv", ["list", "entry decade", *statuses], list_rows)

    def rec_cols(rid: int) -> list[Any]:
        r = c.recs[rid]
        return [rid, data.titles.get(rid, ""), data.album_names.get(r.album_id, ""), r.year]

    def entry_cols(o: L.Outcome) -> list[Any]:
        p = payloads[o.entry.record_id]
        return [o.entry.list, p.get("entry_no"), p.get("title"), p.get("film"),
                p.get("year_as_given"), "; ".join(p.get("singers") or []), p.get("rank")]

    entry_header = ["list", "entry no", "entry title", "entry film", "entry year",
                    "entry singers", "rank"]
    _write(out_dir / "ambiguous_entries.csv",
           [*entry_header, "outcome", "candidate", "title", "film or album", "year", "score"],
           ([*entry_cols(o), o.status, *rec_cols(rid), score]
            for o in outcomes if o.status in ("ambiguous", "weak")
            for rid, score in o.candidates))
    _write(out_dir / "unmatched_entries.csv", [*entry_header, "outcome", "problems"],
           ([*entry_cols(o), o.status, "; ".join(o.entry.problems)]
            for o in outcomes if o.status in ("unmatched", "bad")))
    _write(out_dir / "watch_list.csv",
           ["song", "decade", "views", *entry_header, "recording", "title", "film or album",
            "year"],
           ([c.grouping.song_of[rid], trial.song_decade(c, c.grouping.song_of[rid]),
             segs[c.grouping.song_of[rid]].views, *entry_cols(o), *rec_cols(rid)]
            for o in outcomes if o.status == "matched" for rid in o.recordings
            if segs[c.grouping.song_of[rid]].list_score == 1))
    popular = sorted((s for s in segs.values() if s.segment == "popular"), key=L.rank_key)
    _write(out_dir / "popular_ranked.csv",
           ["rank", "song", "original", "title", "film or album", "year", "views",
            "list score", "lists", "by views", "by lists"],
           ([i, s.song, *rec_cols(c.originals[s.song]), s.views, s.list_score,
             "; ".join(s.lists), s.by_views, s.by_lists]
            for i, s in enumerate(popular, start=1)))
    return {**summary, "rule": {"views": rule.views, "lists": rule.lists},
            "entries": L.outcome_counts(outcomes), "output": str(out_dir)}
