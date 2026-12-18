"""List files, matching and segment rules without a database (design §14.1 steps 2-5)."""

from pathlib import Path

from verimu.catalog.adapters import popularity_lists as P
from verimu.catalog.normalize.keys import comparison_key as key_of
from verimu.catalog.popularity import lists as L
from verimu.catalog.popularity import songs as S

HEADER = "list,entry_no,title,film,year,singers,music_director,rank,episode_date,source_url\n"


def write(tmp_path: Path, body: str, header: str = HEADER) -> Path:
    path = tmp_path / "lists.csv"
    path.write_text(header + body, encoding="utf-8")
    return path


def test_list_names_become_registry_names():
    assert P.source_name("Bhoole Bisre Geet") == "list_bhoole_bisre_geet"
    assert P.source_name("  Binaca  Geetmala ") == "list_binaca_geetmala"
    assert P.source_name("list_chhaya_geet") == "list_chhaya_geet"


def test_template_has_the_documented_columns():
    """Slice 6 review (product owner, 2026-12-17): the template is a UTF-8 CSV."""
    root = Path(__file__).resolve().parents[3]
    header = (root / "config" / "popularity_list_template.csv").read_text().strip()
    assert header.split(",") == [*P.REQUIRED, *P.OPTIONAL]


def test_bad_rows_are_kept_with_their_problems(tmp_path):
    f = P.read_file(write(tmp_path,
        "Chhaya Geet,2,Lag Ja Gale,Woh Kaun Thi,1964,Lata Mangeshkar; ,Madan Mohan,,,\n"
        "Chhaya Geet,1,,Woh Kaun Thi,19x4,,,x,1975-13-01,\n"))
    assert not f.refusals
    (k1, bad), (k2, good) = f.lists["list_chhaya_geet"]
    assert (k1, k2) == ("entry:000001", "entry:000002")        # sorted by entry number
    assert bad["problems"] == ["no title", "year '19x4' is not a year",
                               "rank 'x' is not a whole number",
                               "episode_date '1975-13-01' is not a date (YYYY-MM-DD)"]
    assert good["problems"] == [] and good["singers"] == ["Lata Mangeshkar"]
    assert good["music_director"] == ["Madan Mohan"] and good["year"] == 1964
    assert f.bad_rows == [{"line": 3, "list": "Chhaya Geet", "entry_no": 1,
                           "problems": bad["problems"]}]


def test_file_faults_refuse_the_file(tmp_path):
    """list + entry_no identify an entry; a repeat refuses the file (slice 6 review)."""
    f = P.read_file(write(tmp_path, "Chhaya Geet,1,A,B,1960,,,,,\n"
                                    "chhaya geet,1,C,D,1961,,,,,\n"
                                    "Chhaya Geet,x,E,F,1962,,,,,\n"
                                    ",3,G,H,1963,,,,,\n"))
    assert [r.split(":")[0] for r in f.refusals] == ["Line 3", "Line 4", "Line 5"]
    assert "repeats line 2" in f.refusals[0]
    f = P.read_file(write(tmp_path, "", header="list,entry_no,title,year,lable\n"))
    assert f.refusals == ["Missing columns: film.",
                          "Unknown columns: lable (allowed: " + ", ".join(
                              P.REQUIRED + P.OPTIONAL) + ")."]


def test_excel_byte_order_mark_is_accepted(tmp_path):
    path = tmp_path / "bom.csv"
    path.write_bytes(("﻿" + HEADER + "Chhaya Geet,1,दिल की राह,Kismat,1960,,,,,\n")
                     .encode("utf-8"))
    f = P.read_file(path)
    assert not f.refusals and f.lists["list_chhaya_geet"][0][1]["title"] == "दिल की राह"


def _catalog():
    recs = [S.Rec(1, key_of("Pyar Hua"), 1955, album_id=10),
            S.Rec(2, key_of("Pyar Hua"), 2005, album_id=11),          # remix of 1
            S.Rec(3, key_of("Yeh Hasin Raat"), 1960, album_id=12),
            S.Rec(4, key_of("Yeh Hasi Raat"), 1960, album_id=12),
            S.Rec(5, key_of("Mera Naam"), 1960, album_id=13),
            S.Rec(6, key_of("Mera Naam"), 1962, album_id=13)]          # same title, other song
    return L.Catalog({r.id: r for r in recs},
                     {10: "Shri 420", 11: "Remix Hits", 12: "Raat Ki Baat", 13: "Joker"},
                     {1: 1, 2: 1, 3: 3, 4: 4, 5: 5, 6: 6}, {1: 1, 3: 3, 4: 4, 5: 5, 6: 6})


def entry(i, title, film, year=None, problems=()):
    return L.Entry(i, "list_x", f"entry:{i}", title, film, year, problems)


def test_matching_outcomes():
    """Design §14.1 step 3 and the slice 6 tests: a clear match is kept; ambiguous and
    below-P-05 entries count for nothing; the year breaks ties."""
    cat = _catalog()
    out = {o.entry.record_id: o for o in L.match_all([
        entry(1, "Pyar Hua", "Shri 420", 1955),
        entry(2, "Pyar Hua", "Remix Hits"),
        entry(3, "Yeh Raat", "Raat Ki Baat", 1960),
        entry(4, "Yeh Hasin Raat", "Raat Ki Baat", 1960),
        entry(5, "Mera Naam", "Joker", 1962),
        entry(6, "Mera Naam", "Joker", 1970),
        entry(7, "Pyar Hua", "Shri 4200"),
        entry(8, "Koi Aur", "Anjaan"),
        entry(9, "", "Joker", None, ("no title",)),
    ], cat, 0.97)}
    assert (out[1].status, out[1].recording, out[1].score) == ("matched", 1, 1.0)
    assert (out[2].status, out[2].recording) == ("matched", 2)
    assert out[3].status == "ambiguous"                       # both titles contain it
    assert (out[4].status, out[4].recording) == ("matched", 3)   # 4 is only a weak candidate
    assert (out[5].status, out[5].recording) == ("matched", 6)   # the year picks the song
    assert out[6].status == "ambiguous"
    assert out[7].status == "weak" and out[7].candidates[0][1] < 0.97
    assert out[8].status == "unmatched" and out[9].status == "bad"


def test_original_and_remix_on_one_list_count_once():
    lists_of = L.song_lists({1: 1, 2: 1, 3: 3}, {1: {"list_a"}, 2: {"list_a", "list_b"}})
    assert lists_of == {1: {"list_a", "list_b"}}


def test_segment_rule_and_ranking():
    """P-08 (product owner, 2026-12-17): popular at 1,000,000 views or two or more lists; a
    missing signal never counts against a song."""
    rule = L.Rule.from_parameters(2, {"P-08": {"views": 1_000_000, "lists": 2}})
    segs = L.segments([1, 2, 3, 4, 5], {1: 1_000_000, 2: 999_999, 4: 5_000_000},
                      {2: {"a", "b"}, 3: {"a"}, 4: {"a", "b", "c"}}, rule)
    assert {s: x.segment for s, x in segs.items()} == {
        1: "popular", 2: "popular", 3: "long_tail", 4: "popular", 5: "long_tail"}
    assert segs[5].views is None and segs[3].list_score == 1
    ranked = sorted((x for x in segs.values() if x.segment == "popular"), key=L.rank_key)
    assert [x.song for x in ranked] == [4, 2, 1]


def test_parameter_set_without_signed_off_p08_is_refused():
    import pytest

    with pytest.raises(ValueError, match="Parameter set 1 has no signed-off P-08"):
        L.Rule.from_parameters(1, {"P-08": {"share": 0.10, "per": "decade"}})
