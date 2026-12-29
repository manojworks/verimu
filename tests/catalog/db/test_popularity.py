"""View ingest and the popularity trial, part 1 (design §14.1, D-1 §6)."""

import csv

import pytest
from sqlalchemy import func, select

from verimu.catalog import stages
from verimu.catalog.adapters import pg_source, youtube_views
from verimu.catalog.history.snapshots import latest_closed
from verimu.catalog.model.tables import pipeline_run, popularity, review_item, source
from verimu.catalog.seed.mapping import load_mapping

from .conftest import create_source_db
from .seed_data import MAPPING_PATH, SOURCE_SQL, lyrics_folders

SONG = "pyar hua iqrar hua hai pyar se phir kyun darta hai dil kehta hai dil rasta mushkil"
OTHER = "kuch aur hi baat hai yeh dil ki raat chandni raat mein"
EK = "ek do teen char paanch chhe saat aath nau das gyarah barah"

EXTRA_SQL = """
INSERT INTO public.songs (song_id, song_title_en, singers, music_directors, album, release_year,
                          categories, video_url) VALUES
 ('p1', 'Pyar Hua', '{Lata}', '{Shankar}', 'Film A', 1955, NULL,
  'https://www.youtube.com/embed/AAAAAAAAAA1'),
 ('p2', 'Pyar Hua', '{DJ}', '{DJ Mix}', 'Remix Hits', 2005, '{Remix Songs}',
  'https://www.youtube.com/embed/AAAAAAAAAA2'),
 ('p3', 'Pyar Hua', '{Kumar}', '{Nadeem}', 'Film C', 1990, NULL,
  'https://www.youtube.com/embed/AAAAAAAAAA3'),
 ('p4', 'Pyar Hua', '{Kumar}', '{Nadeem}', 'Film D', 1960, NULL,
  'https://www.youtube.com/watch?v=AAAAAAAAAA4'),
 ('p5', 'Ek Do Teen', '{Alka}', '{Laxmikant}', 'Film E', 1988, NULL,
  'https://www.youtube.com/embed/AAAAAAAAAA5'),
 ('p6', 'Ek Do Teen', '{Alka}', '{Laxmikant}', 'Film E', 1988, '{Sad Songs}',
  'https://youtu.be/AAAAAAAAAA5'),
 ('p7', 'Old Hits', '{Many}', NULL, 'Hits', 1999, NULL,
  'https://www.youtube.com/embed/AAAAAAAAAA7'),
 ('p8', 'Kho Gaya', '{Many}', NULL, 'Film H', 1975, NULL,
  'https://www.youtube.com/embed/AAAAAAAAAA8'),
 ('p9', 'Bad Link', '{Many}', NULL, 'Film I', 1975, NULL, 'https://example.com/x');
UPDATE public.songs SET video_url = 'https://www.youtube.com/embed/AAAAAAAAAA4'
 WHERE song_id = 'p3';
"""
# p3 now shares video 4 with p4 (different songs); its own video 3 is unused.

VIDEOS = {"AAAAAAAAAA1": (2_000_000, "Pyar Hua - Film A"),
          "AAAAAAAAAA2": (500_000, "Pyar Hua remix"),
          "AAAAAAAAAA4": (3_000_000, "Pyar Hua full album"),
          "AAAAAAAAAA5": (900_000, "Ek Do Teen"),
          "AAAAAAAAAA7": (9_000_000, "Old Hits Medley")}


def fake_fetch(ids):
    return [{"id": i, "snippet": {"title": VIDEOS[i][1], "channelTitle": "c"},
             "statistics": {"viewCount": str(VIDEOS[i][0])}} for i in ids if i in VIDEOS]


@pytest.fixture
def seeded(admin_url, fresh_catalog, tmp_path):
    url = create_source_db(admin_url, f"verimu_source_pop_{tmp_path.name[-12:].lower()}"
                           .replace("-", "_"), SOURCE_SQL + EXTRA_SQL)
    mapping = load_mapping(MAPPING_PATH)
    src = pg_source.make_source_engine(url)
    stages.ingest_pg(fresh_catalog, src, mapping.raw)
    src.dispose()
    roman, deva = lyrics_folders(tmp_path)
    for key, text in {"p1": SONG, "p2": "pyar hua iqrar hua hai pyar se", "p3": OTHER,
                      "p5": EK, "p6": EK + " sad"}.items():
        (roman / f"{key}.txt").write_text(text)
    stages.ingest_lyrics(fresh_catalog, "roman", roman, None)
    stages.ingest_lyrics(fresh_catalog, "devanagari", deva, None)
    stages.freeze(fresh_catalog)
    stages.seed(fresh_catalog, mapping)
    return fresh_catalog


def test_views_source_is_registered_as_popularity_only(app_conn):
    row = app_conn.execute(select(source).where(source.c.name == "youtube_views")).one()
    assert row.tier is None and "Popularity only" in row.usage_notes


def test_views_need_a_frozen_snapshot(fresh_catalog):
    with pytest.raises(stages.StageError, match="frozen"):
        stages.ingest_views(fresh_catalog, fake_fetch)


def test_ingest_views_and_trial(seeded, tmp_path):
    summary, report = stages.ingest_views(seeded, fake_fetch)
    assert report["videos"] == 6 and report["available"] == 5 and report["unavailable"] == 1
    assert report["unparsed_links"] == 1 and report["api_requests"] == 1
    with seeded.connect() as conn:
        assert latest_closed(conn, "youtube_views").id == summary.id

    out = tmp_path / "trial"
    r = stages.segment_trial(seeded, out)
    assert r["songs_with_several_recordings"] == 2          # p1+p2 and p5+p6
    assert r["videos"] == {**r["videos"], "credited": 3, "medley": 1, "unavailable": 1,
                           "shared_between_songs": 1}
    assert r["popular_by_views"] == 1                       # Pyar Hua: 2.5M; Ek Do Teen once
    with (out / "popular_by_views.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert [(x["views"], x["title"], x["film or album"], x["year"]) for x in rows] == [
        ("2500000", "Pyar Hua", "Film A", "1955")]
    assert (out / "medley_videos.csv").read_text().count("Old Hits Medley") == 1
    total = r["per_decade"][-1]
    assert total["decade"] == "total" and total["songs"] == r["songs"]
    fifties = next(d for d in r["per_decade"] if d["decade"] == "1950s")
    assert fifties["1M or more"] == 1


SEARCH_RESULTS = {
    "AAAAAAAAAB1": (4_000_000, "Ek Do Teen - Film E | fan upload", ""),
    "AAAAAAAAAB2": (300_000, "Ek Do Teen cover", "Music by Laxmikant"),
    "AAAAAAAAAB3": (9_000_000, "Another song entirely - Film E", ""),
}


def fake_search(query):
    return list(SEARCH_RESULTS) if "Ek Do Teen" in query else []


def fake_fetch_all(ids):
    found = [{"id": i, "snippet": {"title": SEARCH_RESULTS[i][1],
                                   "description": SEARCH_RESULTS[i][2]},
              "statistics": {"viewCount": str(SEARCH_RESULTS[i][0])}}
             for i in ids if i in SEARCH_RESULTS]
    return found + fake_fetch([i for i in ids if i not in SEARCH_RESULTS])


def test_sample_search_and_checks(seeded, tmp_path):
    stages.ingest_views(seeded, fake_fetch)
    sample = stages.views_sample(seeded, 100, 7)
    assert sample and all(e["decade"] < "1990s" for e in sample)
    with pytest.raises(stages.StageError, match="already exists"):
        stages.views_sample(seeded, 100, 7)

    first = stages.views_search(seeded, fake_search, fake_fetch_all, limit=2)
    assert first["searched"] == 2 and not first["stopped_by_quota"]

    calls = []

    def quota_after_one(query):
        calls.append(query)
        if len(calls) > 1:
            raise youtube_views.QuotaExceeded("used up")
        return fake_search(query)

    second = stages.views_search(seeded, quota_after_one, fake_fetch_all, limit=100)
    assert second["searched"] == 1 and second["stopped_by_quota"]
    rest = stages.views_search(seeded, fake_search, fake_fetch_all, limit=100)
    assert rest["remaining"] == 0

    # The daily timer keeps running once the sample is done: it records nothing (rule 10).
    def no_search(query):
        raise AssertionError("searched again")

    with seeded.connect() as conn:
        runs = conn.execute(select(func.count()).select_from(pipeline_run)).scalar_one()
    again = stages.views_search(seeded, no_search, fake_fetch_all, limit=100)
    assert (again["searched"], again["remaining"]) == (0, 0)
    with seeded.connect() as conn:
        assert conn.execute(select(func.count()).select_from(pipeline_run)).scalar_one() == runs
    assert first["searched"] + second["searched"] + rest["searched"] == len(sample)

    r = stages.segment_trial(seeded, tmp_path / "t")
    ek = next(e for e in sample if e["decade"] == "1980s")
    rows = list(csv.DictReader((tmp_path / "t" / "search_sample.csv").open()))
    row = next(x for x in rows if x["recording"] == str(ek["recording"]))
    # linked 900k, plus the fan upload naming the film and the cover naming the composer
    assert (row["linked views"], row["uploads found"], row["total views"],
            row["now popular"]) == ("900000", "2", "5200000", "True")
    assert r["search_sample"]["per_decade"][-1]["now popular"] >= 1

    # D-1 §6a, option 1 (2026-12-20): searched uploads count for no song's segment.
    stages.segment(seeded)
    with seeded.connect() as conn:
        views, seg = conn.execute(select(popularity.c.views, popularity.c.segment).where(
            popularity.c.recording_id == ek["recording"])).one()
    assert (views, seg) == (900_000, "long_tail")

    eligible = [e for e in sample if e["decade"] in ("1950s", "1960s", "1970s", "1980s")]
    assert stages.views_checks(seeded, 3) == 3
    with seeded.connect() as conn:
        first_three = conn.execute(select(review_item.c.target)
                                   .where(review_item.c.kind == "view_check")).scalars().all()
    assert len({t["decade"] for t in first_three}) == 3   # spread over the decades
    assert stages.views_checks(seeded, 100) == len(eligible) - 3
    assert stages.views_checks(seeded, 100) == 0          # never created twice
    with seeded.connect() as conn:
        item = conn.execute(select(review_item).where(
            review_item.c.kind == "view_check",
            review_item.c.target["entity_id"].astext == str(ek["recording"]))).one()
    assert item.band == 5 and item.target["automated"]["views"] == 5_200_000
    assert [u["video"] for u in item.target["automated"]["uploads"]] == [
        "AAAAAAAAAB1", "AAAAAAAAAA5", "AAAAAAAAAB2"]
