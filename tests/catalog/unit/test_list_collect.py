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


def test_collection_csv_passes_the_list_ingest(tmp_path: Path):
    """The output is read by the `popularity_lists` adapter with no refusal and no bad row."""
    coll = C.parse_binaca(SAMPLE)
    when = dt.datetime(2026, 12, 22, 15, 0, tzinfo=dt.UTC)
    folder = tmp_path / "binaca" / "x"
    manifest = C.write_collection(folder, SAMPLE, "page.html", coll, when)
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
    when = dt.datetime(2026, 12, 22, tzinfo=dt.UTC)
    C.write_collection(tmp_path / "c", SAMPLE, "page.html", coll, when)
    with pytest.raises(C.CollectError, match="never overwritten"):
        C.write_collection(tmp_path / "c", SAMPLE, "page.html", coll, when)


def test_same_page_gives_the_same_csv(tmp_path: Path):
    """Rule 10: rebuilding from the saved page gives the same list."""
    coll = C.parse_binaca(SAMPLE)
    when = dt.datetime(2026, 12, 22, tzinfo=dt.UTC)
    a = C.write_collection(tmp_path / "a", SAMPLE, "page.html", coll, when)
    b = C.write_collection(tmp_path / "b", SAMPLE, "page.html", C.parse_binaca(SAMPLE), when)
    assert a["list_csv_sha256"] == b["list_csv_sha256"]


def test_cli_collects_from_a_saved_page_without_the_network(tmp_path: Path):
    saved = tmp_path / "saved.html"
    saved.write_bytes(SAMPLE)
    result = CliRunner().invoke(app, ["catalog", "lists", "collect", "binaca",
                                      "--out", str(tmp_path / "out"),
                                      "--from-html", str(saved)])
    assert result.exit_code == 0, result.output
    assert "Binaca Geetmala: 5 entries, 2 rows left out" in result.output
    [csv_file] = (tmp_path / "out" / "binaca").glob("*/list.csv")
    assert P.read_file(csv_file).refusals == []


def test_cli_refuses_an_unknown_list(tmp_path: Path):
    result = CliRunner().invoke(app, ["catalog", "lists", "collect", "jaimala",
                                      "--out", str(tmp_path)])
    assert result.exit_code == 1
