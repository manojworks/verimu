"""List collectors (design §14.1 step 2; d1-popularity-proposal §5, decisions of 2026-12-17 and
2026-12-22). The page here is synthetic: real list data is kept out of the repository."""

import datetime as dt
import hashlib
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from verimu.catalog.adapters import popularity_lists as P
from verimu.catalog.popularity import collect as C
from verimu.cli import app

HEADER = ("Rank", "Movie", "Year", "Song", "GEM!", "Singer(s)", "Music Director(s)", "Lyrics",
          "Audio link", "More info")


def row(*cells: str) -> str:
    return "<tr>" + "".join(f"<td style=''>{c}</td>" for c in cells) + "</tr>"


def page(*rows: str, header: tuple[str, ...] = HEADER) -> bytes:
    head = "".join(f"<th class='wdtheader'>\n  {h}</th>" for h in header)
    foot = "".join(f"<th>{h}</th>" for h in header)
    return (f"<html><body><table id='other'><tr><td>menu</td></tr></table>"
            f"<table id='table_1'><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}"
            f"</tbody><tfoot><tr>{foot}</tr></tfoot></table></body></html>").encode()


SAMPLE = page(
    row("B1954.01", "Film One", "1954", "Pehla gaana", "", "Singer A", "Composer X",
        "Lyricist L", "<a href='https://example.org'><button>LISTEN</button></a>", ""),
    row("B1954.02", "Film &amp; Two", "1953", "Doosra gaana", "", "Singer A, Singer B",
        "Composer X, Composer Y", "Lyricist L", "", ""),
    row("B1967.17 (T)", "Film Three", "1967", "Teesra gaana (Duet)", "", "Singer B",
        "Composer Z", "", "", ""),
    row("B1967.17 (T)", "Film Four", "1967", "Chautha gaana", "", "Singer C", "Composer Z",
        "", "", ""),
    row("Notes", "", "", "", "", "", "", "", "", ""),
    "<tr><td>B1968.01</td><td>short row</td></tr>",
    row("B1955.03", "Film One", "1954", "Pehla gaana", "", "Singer A", "Composer X", "", "",
        ""),
)


def test_binaca_rows_map_by_header_name():
    coll = C.parse_binaca(SAMPLE)
    first, second = coll.entries[:2]
    assert first == {
        "list": "Binaca Geetmala", "entry_no": 1, "title": "Pehla gaana", "film": "Film One",
        "year": "1954", "singers": "Singer A", "music_director": "Composer X", "rank": "1",
        "episode_date": "", "source_url": C.BINACA_URL}
    assert second["film"] == "Film & Two"
    assert second["year"] == "1953", "the film's year, not the chart year"
    assert second["singers"] == "Singer A;Singer B"
    assert second["music_director"] == "Composer X;Composer Y"


def test_binaca_ties_are_kept_and_counted():
    coll = C.parse_binaca(SAMPLE)
    tied = [e for e in coll.entries if e["rank"] == "17"]
    assert [e["film"] for e in tied] == ["Film Three", "Film Four"]
    assert coll.report["tied_ranks"] == 2


def test_binaca_unreadable_rows_are_reported_not_guessed():
    """CLAUDE.md rule 4: a row that cannot be read is left out and reported. The footer,
    which repeats the header, is not a row."""
    coll = C.parse_binaca(SAMPLE)
    assert [s["reason"] for s in coll.skipped] == ["rank is not like B1954.01",
                                                   "2 cells, expected 10"]
    assert coll.report["entries"] == 5 and coll.report["skipped"] == 2


def test_binaca_repeat_chart_entries_are_kept():
    """A song that charted in two years stays twice; it counts once per list downstream."""
    coll = C.parse_binaca(SAMPLE)
    assert [e["entry_no"] for e in coll.entries] == [1, 2, 3, 4, 5]
    assert coll.report["distinct_title_film"] == 4
    assert coll.report["chart_years"] == {"1954": 2, "1955": 1, "1967": 2}


def test_binaca_refuses_a_changed_layout():
    with pytest.raises(C.CollectError, match="layout has changed"):
        C.parse_binaca(page(header=("Rank", "Film", "Year")))


WHEN = dt.datetime(2026, 12, 22, 15, 0, tzinfo=dt.UTC)


def binaca_fetched(body: bytes = SAMPLE) -> C.Fetched:
    return C.Fetched([C.RawPage(C.BINACA_URL, "page.html", body, WHEN)])


def test_collection_csv_passes_the_list_ingest(tmp_path: Path):
    """The output is read by the `popularity_lists` adapter with no refusal and no bad row."""
    coll = C.parse_binaca(SAMPLE)
    folder = tmp_path / "binaca" / "x"
    manifest = C.write_collection(folder, binaca_fetched(), coll)
    read = P.read_file(folder / "list.csv")
    assert read.refusals == [] and read.bad_rows == []
    records = read.lists["list_binaca_geetmala"]
    assert len(records) == 5
    assert records[1][1]["singers"] == ["Singer A", "Singer B"]
    assert (folder / "raw" / "page.html").read_bytes() == SAMPLE
    assert manifest["pages"][0]["sha256"] == hashlib.sha256(SAMPLE).hexdigest()
    assert json.loads((folder / "manifest.json").read_text())["report"]["entries"] == 5


def test_collection_is_never_overwritten(tmp_path: Path):
    coll = C.parse_binaca(SAMPLE)
    C.write_collection(tmp_path / "c", binaca_fetched(), coll)
    with pytest.raises(C.CollectError, match="never overwritten"):
        C.write_collection(tmp_path / "c", binaca_fetched(), coll)


def test_rebuild_from_a_collection_gives_the_same_csv(tmp_path: Path):
    """Rule 10: rebuilding from the saved raw pages gives the same list, with no network."""
    first = tmp_path / "first"
    a = C.write_collection(first, binaca_fetched(), C.parse_binaca(SAMPLE))

    def no_network(url: str) -> bytes:
        raise AssertionError("a rebuild must not fetch")

    folder, coll, _ = C.collect("binaca", tmp_path / "out", rebuild_from=first, get=no_network)
    b = json.loads((folder / "manifest.json").read_text())
    assert a["list_csv_sha256"] == b["list_csv_sha256"]
    assert b["pages"][0]["fetched_at"] == "2026-12-22T15:00:00+00:00", "the original time"


def test_rebuild_refuses_a_changed_raw_page(tmp_path: Path):
    first = tmp_path / "first"
    C.write_collection(first, binaca_fetched(), C.parse_binaca(SAMPLE))
    (first / "raw" / "page.html").write_bytes(SAMPLE + b" ")
    with pytest.raises(C.CollectError, match="SHA-256"):
        C.collect("binaca", tmp_path / "out", rebuild_from=first)


def test_raw_files_stay_inside_the_collection(tmp_path: Path):
    bad = C.Fetched([C.RawPage("u", "../escape.html", b"x", WHEN)])
    with pytest.raises(C.CollectError, match="outside"):
        C.write_collection(tmp_path / "c", bad, C.parse_binaca(SAMPLE))


def test_cli_rebuilds_without_the_network(tmp_path: Path):
    first = tmp_path / "first"
    C.write_collection(first, binaca_fetched(), C.parse_binaca(SAMPLE))
    result = CliRunner().invoke(app, ["catalog", "lists", "collect", "binaca",
                                      "--out", str(tmp_path / "out"),
                                      "--rebuild-from", str(first)])
    assert result.exit_code == 0, result.output
    assert "Binaca Geetmala: 5 entries, 2 left out" in result.output
    [csv_file] = (tmp_path / "out" / "binaca").glob("*/list.csv")
    assert P.read_file(csv_file).refusals == []


def test_cli_refuses_an_unknown_list(tmp_path: Path):
    result = CliRunner().invoke(app, ["catalog", "lists", "collect", "jaimala",
                                      "--out", str(tmp_path)])
    assert result.exit_code == 1


# --- Purani Filmon Ka Sangeet -------------------------------------------------------------

def episode(ident: str, *tracks: str, heading: str = "Part 4. Purani<br>Filmon Ka Sangeet "
            "[\u092a\u0941\u0930\u093e\u0928\u0940]", date: str = "2024-01-01") -> dict:
    body = "".join(f"<p>{i}. <br>{t}</p>" for i, t in enumerate(tracks, start=1))
    return {"result": {"identifier": ident, "date": date, "description":
                       "<div>Part 1. Devotional<br>1. Some bhajan \u2013 1:00</div>"
                       f"<div>{heading}</div>{body}<div>Part 5. Film Sangeet<br>1. "
                       "Other (1990) \u2013 X \u2013 not this \u2013 Y (Z)</div>"}}


TRACK = ("Patita (1953) \u2013 Talat \u2013 tujhay apnay paas bulaati hai \u2013 Shankar "
         "Jaikishan (Shailendar) \u0924\u0941\u091d\u0947 \u0905\u092a\u0928\u0947---4:49")
TRACK_HYPHEN = ("Anjna (1948) \u2013 Geeta Dutt \u2013 dil ke geet gaaye.nge - DC Dutt "
                "(Vishwamitar Adil) - \u0926\u093f\u0932 - 20:20")
TRACK_TIGHT = ("Andaaz (1949) \u2013 Lata & Rafi \u2013yoo.n to aapas me.n \u2013 Naushad "
               "(Majrooh Sultanpuri) \u092f\u0942\u0901 \u2013 3:29")
FILLER = "Instrumental Filler - Tune on Mandolin for the song from Aurat (1953)"
FILLER_NAMED = ("Instrumentalm Filler - Noorie (1979) \u2013 Lata & Nitin Mukesh \u2013 aa jaa re "
                "\u2013 Khayyam (Jan Nisar Akhtar) \u0906 \u091c\u093e \u2013 28:34")


def pfks_pages(*episodes: dict) -> list:
    return [C.RawPage("u", f"items/{e['result']['identifier']}.json", json.dumps(e).encode(),
                      WHEN) for e in episodes]


def test_pfks_tracks_are_read_from_the_programme_part_only():
    coll = C.parse_pfks(pfks_pages(episode("radio-ceylon-18-12-2020-friday-", TRACK)))
    assert [e["film"] for e in coll.entries] == ["Patita"], "not the other parts' songs"
    assert coll.entries[0] == {
        "list": "Purani Filmon Ka Sangeet", "entry_no": 1, "film": "Patita", "year": "1953",
        "singers": "Talat", "music_director": "Shankar Jaikishan",
        "title": "tujhay apnay paas bulaati hai", "rank": "",
        "episode_date": "2020-12-18",
        "source_url": "https://archive.org/details/radio-ceylon-18-12-2020-friday-"}


def test_pfks_layout_variants_are_read():
    coll = C.parse_pfks(pfks_pages(episode("radio-ceylon-01-02-2023-x", TRACK_HYPHEN,
                                           TRACK_TIGHT)))
    assert [(e["title"], e["singers"], e["music_director"]) for e in coll.entries] == [
        ("dil ke geet gaaye.nge", "Geeta Dutt", "DC Dutt"),
        ("yoo.n to aapas me.n", "Lata;Rafi", "Naushad")]


def test_pfks_unreadable_tracks_are_reported_not_guessed():
    """CLAUDE.md rule 4: an instrumental filler, or any track not in the usual form, is left
    out with its reason."""
    coll = C.parse_pfks(pfks_pages(episode("radio-ceylon-01-02-2023-x", TRACK, FILLER)))
    assert len(coll.entries) == 1
    assert coll.skipped == [{"episode": "radio-ceylon-01-02-2023-x", "track": 2,
                             "text": FILLER, "reason": "instrumental filler"}]


def test_pfks_a_filler_that_names_its_film_is_not_a_play_of_the_song():
    """Found on the real collection (2026-12-23): 9 fillers had been read as songs."""
    coll = C.parse_pfks(pfks_pages(episode("radio-ceylon-01-02-2023-x", FILLER_NAMED, TRACK)))
    assert [e["film"] for e in coll.entries] == ["Patita"]
    assert [s["reason"] for s in coll.skipped] == ["instrumental filler"]


def test_pfks_episodes_without_the_programme_are_counted():
    other = {"result": {"identifier": "radio-ceylon-02-02-2023-x", "description": "Part 1."}}
    coll = C.parse_pfks(pfks_pages(episode("radio-ceylon-01-02-2023-x", TRACK), other))
    assert coll.report["episodes"] == 1
    assert coll.report["without_the_programme"] == ["radio-ceylon-02-02-2023-x"]


def test_pfks_rows_are_in_date_order_and_repeats_are_kept():
    """Rule 10: sorted iteration. A song played in two episodes is two rows; it counts once
    per list downstream."""
    coll = C.parse_pfks(pfks_pages(episode("radio-ceylon-05-03-2024-x", TRACK),
                                   episode("radio-ceylon-04-03-2024-x", TRACK, TRACK_TIGHT)))
    assert [(e["entry_no"], e["episode_date"]) for e in coll.entries] == [
        (1, "2024-03-04"), (2, "2024-03-04"), (3, "2024-03-05")]
    assert coll.report["distinct_title_film"] == 2
    assert coll.report["meets_20_episode_rule"] is False


def test_pfks_date_comes_from_the_identifier_then_the_metadata():
    """Some uploads carry a wrong year in their metadata (0026 for 2026)."""
    a = episode("radio-ceylon-19-12-2026-saturday-", TRACK, date="0026-12-19")
    b = episode("slbc-asia-special", TRACK, date="2021-05-06")
    c = episode("slbc-asia-other", TRACK, date="0021-05-06")
    coll = C.parse_pfks(pfks_pages(a, b, c))
    assert sorted(e["episode_date"] for e in coll.entries) == ["", "2021-05-06", "2026-12-19"]


def test_pfks_fetch_reads_each_upload_once_in_order_and_reports_failures():
    search = json.dumps({"response": {"docs": [{"identifier": "b"}, {"identifier": "a"},
                                               {"identifier": "a"}]}}).encode()
    asked: list[str] = []

    def get(url: str) -> bytes:
        asked.append(url)
        if "advancedsearch" in url:
            return search
        if url.endswith("/b/metadata"):
            raise C.CollectError("timed out")
        return json.dumps(episode("a", TRACK)).encode()

    pauses: list[float] = []
    fetched = C.fetch_pfks(get=get, sleep=pauses.append)
    assert [p.file for p in fetched.pages] == ["search.json", "items/a.json"]
    assert asked[1:] == ["https://archive.org/metadata/a/metadata"] + [
        "https://archive.org/metadata/b/metadata"] * C.ATTEMPTS
    assert fetched.not_fetched == [{"url": "https://archive.org/metadata/b/metadata",
                                    "error": "timed out"}]
    assert pauses.count(C.PAUSE_SECONDS) == 2, "a pause before each upload"


def test_pfks_collection_passes_the_list_ingest(tmp_path: Path):
    pages = pfks_pages(episode("radio-ceylon-01-02-2023-x", TRACK, TRACK_TIGHT))
    fetched = C.Fetched([C.RawPage("s", "search.json", b"{}", WHEN), *pages])
    C.write_collection(tmp_path / "c", fetched, C.parse_pfks(pages))
    read = P.read_file(tmp_path / "c" / "list.csv")
    assert read.refusals == [] and read.bad_rows == []
    assert list(read.lists) == ["list_purani_filmon_ka_sangeet"], "the registered source"
    assert (tmp_path / "c" / "raw" / "items" / "radio-ceylon-01-02-2023-x.json").exists()
