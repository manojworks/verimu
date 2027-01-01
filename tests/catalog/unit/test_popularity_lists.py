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


# --- List rules (slice 8b; product owner, 2026-12-24; design §14.1 step 3) ---------------

PFKS = "list_purani_filmon_ka_sangeet"


def _list_rule_catalog():
    """Real cases from the Binaca and Purani Filmon Ka Sangeet trial (2026-12-24)."""
    recs = [
        S.Rec(1, key_of("Dil Dhundta Hai Phir Vahi Fursat Ke Raat Din"), 1975, album_id=1),
        S.Rec(2, key_of("Bure Bhi Hum Bhale Bhi Hum"), 1973, album_id=2),
        S.Rec(3, key_of("Mere Dil Mein Laakh Hain Baaten"), 1952, album_id=3),
        S.Rec(4, key_of("Gori Tera Gaon Bada Pyara"), 1976, album_id=4),
        S.Rec(5, key_of("Na Yeh Chaand Hoga Na Taare Rahenge by Geeta Dutt"), 1954,
              album_id=5),
        S.Rec(6, key_of("Na Yeh Chaand Hoga Na Taare Rahenge by Hemant Kumar"), 1954,
              album_id=5),
        S.Rec(7, key_of("Mera Joota Hai Japani Yeh Patloon Englistani Duet"), 1955, album_id=6),
        S.Rec(8, key_of("Mera Joota Hai Japani Yeh Patloon Englistani"), 1955, album_id=6),
        S.Rec(9, key_of("Raahi Matwale Tu Chal Tu Saath"), 1954, album_id=7),
        S.Rec(10, key_of("Raahi Matwale Tu Chhed Ek Baar"), 1954, album_id=7),
        S.Rec(11, key_of("Ya Kya Hai Zindagi"), 1954, album_id=8),
        S.Rec(12, key_of("Jeevan Ke Safar Mein Rahi"), 1955, album_id=9),
        S.Rec(13, key_of("Jeevan Ke Safar Me Rahi Milte Hain Bichhad Jaane Ko"), 1955,
              album_id=9),
        S.Rec(14, key_of("Ae Dil Mujhe Bata De"), 1956, album_id=10,
              lyrics_roman=key_of("aa ha ai dil mujhe bata de tu kis pe aa gaya hai")),
    ]
    albums = {1: "Mausam", 2: "Banarsi Babu", 3: "Tarang", 4: "Chitchor", 5: "Shart",
              6: "Shree 420", 7: "Waris", 8: "Parichay", 9: "Munimji", 10: "Bhai Bhai"}
    song_of = {r.id: r.id for r in recs}
    credits = {5: (key_of("Geeta Dutt"),), 6: (key_of("Hemant Kumar"),)}
    return L.Catalog({r.id: r for r in recs}, albums, song_of, dict(song_of), credits)


def lentry(i, title, film, year=None, lst="list_binaca_geetmala", credits=()):
    return L.Entry(i, lst, f"entry:{i}", title, film, year, (), credits)


def outcomes(entries):
    return {o.entry.record_id: o for o in L.match_all(entries, _list_rule_catalog(), 0.97,
                                                      0.90)}


def test_list_title_keys_drop_notes_and_read_the_old_style():
    assert L.list_title_key("Zindagi ittefaaq hai (solo)", "list_x") == key_of("zindagi itefak hai")
    assert L.list_title_key("Jyot se jyot jagaate chalo (F)", "list_x") == \
        key_of("Jyot se jyot jagaate chalo")
    assert L.list_title_key("sub kuchh luTaaya hum ne (2), aa kar", "list_x") == \
        key_of("sub kuchh luTaaya hum ne aa kar")
    assert L.list_title_key("meray dil me.n laakh hai.n baate.n", PFKS) == \
        key_of("mere dil men laakh hain baaten")
    # Only the old-style list is read that way.
    assert L.list_title_key("meray", "list_binaca_geetmala") == key_of("meray")
    assert L.strip_annotations(key_of("dil dil se mila kar dekho male version")) == \
        key_of("dil dil se mila kar dekho")
    assert L.strip_annotations("part") == "part"          # one word always stays


def test_the_exact_rule_runs_first_and_alone_without_p15():
    """No match the exact rule makes is lost or moved: entry 1 matches recording 12 exactly
    even though the list rules would also find 13."""
    out = outcomes([lentry(1, "Jeevan ke safar mein rahi", "Munimji", 1955)])
    assert (out[1].status, out[1].rule, out[1].recordings) == ("matched", "exact", (12,))
    alone = L.match_all([lentry(2, "Bure bhi hum bhale bhi hum", "Banarasi Babu", 1973)],
                        _list_rule_catalog(), 0.97)
    assert alone[0].status == "weak"                      # no P-15: the exact rule only


def test_list_rules_match_the_real_cases():
    out = outcomes([
        lentry(1, "Dil dhhoondta hai phir wohi", "Mausam", 1975),             # opening words
        lentry(2, "Bure bhi hum bhale bhi hum", "Banarasi Babu", 1973),       # 0.90-0.97
        lentry(3, "meray dil me.n laakh hai.n baate.n, lub pe ek na aaye", "Tarang", 1952,
               lst=PFKS),                                                      # old style
        lentry(4, "Gori tera gaaon bada pyaara", "Chit Chor", 1976),          # film spacing
        lentry(5, "aa … ha … ai dil mujhay bataa de, tu kiss pe aa gaya hai", "Bhaai Bhaai",
               1956, lst=PFKS),                                                # lyrics
    ])
    assert {i: (o.status, o.rule, o.recording) for i, o in out.items()} == {
        1: ("matched", "list", 1), 2: ("matched", "list", 2), 3: ("matched", "list", 3),
        4: ("matched", "list", 4), 5: ("matched", "list", 14)}


def test_a_short_catalog_title_inside_a_long_entry_is_not_a_match():
    """The doubtful case from the trial (catalog spelling "Ya Kya Hai Zindagi"): token-set
    similarity would make it a match for a longer, different opening line."""
    out = outcomes([lentry(1, "qismat ka likha na talay, na koyi bus chalay, ye kya hai "
                              "zindagi", "Parichay", 1954, lst=PFKS)])
    assert out[1].status != "matched"


def test_credits_then_version_families_decide():
    """Two recordings of one title on one film: the entry's singer picks one (credits);
    with no credit, versions of one song count for each (product owner, 2026-12-24); two
    different songs that share an opening stay ambiguous."""
    out = outcomes([
        lentry(1, "Na yeh chaand hoga (M)", "Shart", 1954, credits=("Hemant Kumar",)),
        lentry(2, "Mera joota hai jaapaani", "Shree 420", 1955),
        lentry(3, "Raahi matwaale", "Waris", 1954),
    ])
    assert (out[1].status, out[1].rule, out[1].recordings) == ("matched", "credits", (6,))
    assert (out[2].status, out[2].rule, out[2].recordings) == ("matched", "family", (7, 8))
    assert out[3].status == "ambiguous"


def test_outcome_counts_split_matches_by_rule():
    out = list(outcomes([lentry(1, "Jeevan ke safar mein rahi", "Munimji", 1955),
                         lentry(2, "Mera joota hai jaapaani", "Shree 420", 1955)]).values())
    counts = L.outcome_counts(out)["list_binaca_geetmala"]
    assert (counts["matched"], counts["matched_exact"], counts["matched_family"]) == (2, 1, 1)


# --- Spelling rule (slice 11a; product owner, 2027-01-01) --------------------------------


def _spelling_catalog():
    """Real cases from the open list entries on the server (2027-01-01)."""
    recs = [
        S.Rec(1, key_of("Leke Pahla Pahla Pyar Part 1"), 1956, album_id=1),
        S.Rec(2, key_of("Jab Dil Hi Tut Gaya"), 1946, album_id=2),
        S.Rec(3, key_of("Raat Rangili Chamke Tare"), 1955, album_id=3),
        S.Rec(4, key_of("Tere Bina Soona Soona Man Ka Mera Angna"), 1948, album_id=4),
        S.Rec(5, key_of("Gaaon Ki Gori Aayi"), 1945, album_id=5),
        S.Rec(6, key_of("Jhoom Jhoom Ke Gaayo"), 1950, album_id=6),
        S.Rec(7, key_of("Ye Kaisi Dil Lagi"), 1949, album_id=7),
        S.Rec(8, key_of("Badtamiz"), 1966, album_id=8),
        S.Rec(9, key_of("Tum Bin Jaoon Kahan"), 1950, album_id=9),
        S.Rec(10, key_of("Tum Bin Jaun Kahan"), 1970, album_id=10),
    ]
    albums = {1: "C. I. D.", 2: "Shahjehan", 3: "Baap Re Baap", 4: "Khidki", 5: "Village Girl",
              6: "Guru Dakshina", 7: "Amar Kahani", 8: "Badtameez", 9: "Pyar Ka Mausam",
              10: "Pyaar Ka Mausam"}
    song_of = {r.id: r.id for r in recs}
    return L.Catalog({r.id: r for r in recs}, albums, song_of, dict(song_of))


def spelled(entries):
    return {o.entry.record_id: o for o in L.match_all(entries, _spelling_catalog(), 0.97,
                                                      0.90)}


def test_spelling_fold_merges_romanizations_and_spacing():
    f = L.spelling_fold
    assert f(key_of("pehla pehla pyaar")) == f(key_of("pahla pahla pyar"))
    assert f(key_of("tujh ko")) == f(key_of("tujhko"))
    assert f(key_of("nahin")) == f(key_of("nahi"))                    # final nasal
    assert f(key_of("huyi")) == f(key_of("hui"))                      # glide y
    assert f(key_of("paR gaye")) == f(key_of("pad gaye"))             # ड़ as r or d
    assert f(key_of("Romeo & Juliet"), film=True) == f(key_of("Romeo and Juliet"), film=True)
    assert f(key_of("kal")) != f(key_of("dil"))


def test_film_names_split_on_aka_and_slash():
    assert L.film_names("Rang Raliyan aka Pathan") == [
        key_of("Rang Raliyan aka Pathan"), key_of("Rang Raliyan"), key_of("Pathan")]
    assert L.film_names("Gaaon Ki Gori/Village Girl")[1:] == [key_of("Gaaon Ki Gori"),
                                                             key_of("Village Girl")]


def test_spelling_rule_matches_the_real_cases():
    """Spelling variants ("pehla" = "pahla"), a short film name ("CID" = "C. I. D."), a
    folded film ("Shaahjahaan" = "Shahjehan", "Khirki" = "Khidki"), a leading call ("o raat
    rangili"), an alternative film name, and old-style spelling with the fold."""
    out = spelled([
        lentry(1, "Leke pehla pehla pyaar", "CID", 1956),
        lentry(2, "jub dil hi TooT gaya (2), hum ji ke kya kare.n ge", "Shaahjahaan", 1946,
               lst=PFKS),
        lentry(3, "o raat rangili chamkay taray aaja sajanwa", "Baap Re Baap", 1955, lst=PFKS),
        lentry(4, "teray bina soona soona mun ka mera aangna", "Khirki", 1948, lst=PFKS),
        lentry(5, "gaaon ki gori aayi", "Gaaon Ki Gori/Village Girl", 1945),
        lentry(6, "Yeh kaisi dillagi hai", "Amar Kahaani", 1949),
    ])
    assert {i: (o.status, o.rule, o.recording) for i, o in out.items()} == {
        1: ("matched", "spelling", 1), 2: ("matched", "spelling", 2),
        3: ("matched", "spelling", 3), 4: ("matched", "spelling", 4),
        5: ("matched", "spelling", 5), 6: ("matched", "spelling", 7)}


def test_a_close_title_is_a_candidate_never_a_match():
    """A title 75-90 similar after the fold is shown to the curator (weak), never matched."""
    out = spelled([lentry(1, "mun jhoom jhoom ke gaayi jiya lehraye", "Guru Dakshina", 1950)])
    assert out[1].status == "weak" and [r for r, _ in out[1].candidates] == [6]
    assert all(0.75 <= s < 0.90 for _, s in out[1].candidates)


def test_spelling_rule_keeps_the_safeguards():
    """A one-word catalog title is not a match for a longer entry by its opening; two songs
    close to the entry, on films of the same folded name, stay ambiguous; an entry the
    earlier rules find in two songs is not decided by the spelling rule."""
    out = spelled([
        lentry(1, "budtameez kaho ya kaho jaanwar", "Badtameez", 1966, lst=PFKS),
        lentry(2, "tum bin jaaoo.n kahaa.n", "Pyar ka mausam"),
    ])
    assert out[1].status != "matched"
    assert out[2].status == "ambiguous"
    before = outcomes([lentry(3, "Raahi matwaale", "Waris", 1954)])
    assert before[3].status == "ambiguous" and before[3].rule == ""


def test_earlier_rules_are_unchanged_by_the_spelling_rule():
    """Every case of slice 8b still matches by its own rule: no match is lost or moved."""
    out = outcomes([
        lentry(1, "Dil dhhoondta hai phir wohi", "Mausam", 1975),
        lentry(2, "Jeevan ke safar mein rahi", "Munimji", 1955),
        lentry(3, "Mera joota hai jaapaani", "Shree 420", 1955),
    ])
    assert [(o.rule, o.recordings) for o in out.values()] == [
        ("list", (1,)), ("exact", (12,)), ("family", (7, 8))]
