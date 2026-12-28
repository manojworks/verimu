"""The player's read API (music player plan §6, §7.1, §7.2; slice P2). Against a real
PostgreSQL, through the `verimu_reader` role, on a small published catalog."""

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, exc, text

from tests.catalog.db.conftest import create_catalog_db
from verimu.catalog import db
from verimu.catalog.normalize import comparison_key as key
from verimu.player.app import create_app, make_engine

LAG = "Lag Ja Gale"


def _keys(*names: str | None) -> str:
    return " | ".join(dict.fromkeys(key(n) for n in names if n))


def _load(conn) -> dict[str, int]:
    one = lambda s, **p: conn.execute(text(s), p).scalar_one()  # noqa: E731
    run = one("INSERT INTO catalog.pipeline_run (stage, code_sha, parameter_set_id) "
              "VALUES ('publish', 'abc', 1) RETURNING id")
    cat_person = one("INSERT INTO catalog.person (run_id) VALUES (:r) RETURNING id", r=run)
    ids: dict[str, int] = {"run": run}

    def person(name: str, linked: bool = False) -> int:
        return one("INSERT INTO published.person (catalog_person_id, name_key, name_en, linked) "
                   "VALUES (:c, :k, :n, :l) RETURNING id", c=cat_person if linked else None,
                   k=key(name), n=name, l=linked)

    def film(name: str) -> int:
        return one("INSERT INTO published.film (name_key, name_en, album_type, linked) "
                   "VALUES (:k, :n, 'film', false) RETURNING id", k=key(name), n=name)

    ids |= {"lata": person("Lata Mangeshkar", linked=True), "madan": person("Madan Mohan"),
            "raja": person("Raja Mehdi Ali Khan"), "rafi": person("Mohammed Rafi"),
            "wkt": film("Woh Kaun Thi"), "anpadh": film("Anpadh")}
    ids["love"] = one("INSERT INTO published.category (name, kind, position) "
                      "VALUES ('Love Songs', 'category', 1) RETURNING id")
    ids["sad"] = one("INSERT INTO published.category (name, kind, position) "
                     "VALUES ('Sad Songs', 'category', 2) RETURNING id")

    def song(label: str, en: str, dn: str | None, film_id: int | None, year: int,
             singer: int, views: int | None, lyrics: str | None = None,
             others: tuple[tuple[str, int], ...] = ()) -> int:
        sid = one("INSERT INTO catalog.recording (run_id) VALUES (:r) RETURNING id", r=run)
        conn.execute(text(
            "INSERT INTO published.song (id, title_en, title_dn, film_id, release_year, "
            "status, reviewed_at, publish_run) VALUES (:s, :en, :dn, :f, :y, 'reviewed', "
            "now(), :r)"), dict(s=sid, en=en, dn=dn, f=film_id, y=year, r=run))
        credits = [("singer", 1, singer)] + [(role, 1, p) for role, p in others]
        for role, pos, p in credits:
            conn.execute(text("INSERT INTO published.song_credit VALUES (:s, :role, :pos, :p)"),
                         dict(s=sid, role=role, pos=pos, p=p))
        names = conn.execute(text("SELECT name_en FROM published.person WHERE id = ANY(:ids)"),
                             {"ids": [p for _, _, p in credits]}).scalars().all()
        film_name = conn.execute(text("SELECT name_en FROM published.film WHERE id = :f"),
                                 {"f": film_id}).scalar() if film_id else None
        conn.execute(text(
            "INSERT INTO published.song_search (song_id, keys, title_keys, lyrics, views) "
            "VALUES (:s, :k, :t, to_tsvector('simple', :l), :v)"),
            dict(s=sid, k=_keys(en, dn, film_name, *names), t=_keys(en, dn), l=lyrics or "",
                 v=views))
        conn.execute(text("INSERT INTO published.song_attribute (song_id, attribute, origin, "
                          "answer, value) VALUES (:s, 'title', 'label', 'confirm', :v)"),
                     dict(s=sid, v=json.dumps({"en": en, "dn": dn})))
        ids[label] = sid
        return sid

    lag = song("lag", LAG, "लग जा गले", ids["wkt"], 1964, ids["lata"], 1000,
               "lag ja gale ke phir ye haseen raat ho na ho",
               (("music_director", ids["madan"]), ("lyricist", ids["raja"])))
    for script, words in (("roman", "lag ja gale ke phir ye haseen raat ho na ho"),
                          ("devanagari", "लग जा गले कि फिर ये हसीं रात हो न हो")):
        conn.execute(text("INSERT INTO published.song_lyrics VALUES (:s, :sc, :t, 'right', "
                          "NULL)"), dict(s=lag, sc=script, t=words))
    conn.execute(text("INSERT INTO published.song_attribute (song_id, attribute, origin, "
                      "answer, evidence_kind, value, source_value) VALUES (:s, 'release_year', "
                      "'label', 'correct', 'citation', '1964', '1963')"), {"s": lag})
    for c in ("love", "sad"):
        conn.execute(text("INSERT INTO published.song_category VALUES (:s, :c)"),
                     dict(s=lag, c=ids[c]))
    naina = song("naina", "Naina Barse Rimjhim", "नैना बरसे", ids["wkt"], 1964, ids["lata"],
                 500, "wrong words")
    conn.execute(text("INSERT INTO published.song_lyrics VALUES (:s, 'roman', 'wrong words', "
                      "'wrong', 'another song')"), {"s": naina})
    song("aap", "Aap Ki Nazron Ne Samjha", None, ids["anpadh"], 1962, ids["lata"], 800)
    song("yeh", "Yeh Duniya Yeh Mehfil", None, None, 1970, ids["rafi"], None)
    conn.execute(text("INSERT INTO published.summary VALUES (1, 69940, 7000, 62940, 4, 2, 2, "
                      ":r, now())"), {"r": run})
    return ids


@pytest.fixture(scope="module")
def player_db(admin_url):  # noqa: F811
    urls = create_catalog_db(admin_url, "verimu_player_api")
    owner = db.make_engine(urls["owner"])
    with owner.begin() as conn:
        ids = _load(conn)
    owner.dispose()
    engine = make_engine(urls["reader"])
    yield engine, ids, urls
    engine.dispose()


@pytest.fixture(scope="module")
def api(player_db):
    engine, ids, _ = player_db
    return TestClient(create_app(engine, internal_allowed=True)), ids


@pytest.fixture(scope="module")
def public(player_db):
    engine, ids, _ = player_db
    return TestClient(create_app(engine, internal_allowed=False)), ids


def get(client, path: str, **params) -> Any:
    r = client.get(path, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def has_key(value: Any, name: str) -> bool:
    if isinstance(value, dict):
        return name in value or any(has_key(v, name) for v in value.values())
    if isinstance(value, list):
        return any(has_key(v, name) for v in value)
    return False


# The role (plan §3) -------------------------------------------------------------------

@pytest.mark.parametrize("statement", [
    "INSERT INTO published.category (name, kind, position) VALUES ('x', 'typed', 1)",
    "UPDATE published.song SET title_en = 'x'",
    "DELETE FROM published.song_credit",
    "SELECT count(*) FROM catalog.recording",
    "SELECT count(*) FROM catalog.field_value",
])
def test_the_reader_role_can_only_read_the_published_schema(player_db, statement):
    _, _, urls = player_db
    engine = create_engine(urls["reader"])  # no read-only option: the grants alone must hold
    with engine.connect() as conn, pytest.raises(exc.ProgrammingError, match="permission"):
        conn.execute(text(statement))
    engine.dispose()


# Search (plan §6.1) -----------------------------------------------------------------

@pytest.mark.parametrize("q", ["Lag Ja Gale", "लग जा गले", "lag jaa gale", "LAG JA GALE"])
def test_a_title_is_found_in_either_script_and_spelling(api, q):
    client, ids = api
    r = get(client, "/api/search", q=q)
    assert r["top"]["kind"] == "song" and r["top"]["item"]["id"] == ids["lag"]
    assert r["songs"][0]["id"] == ids["lag"] and r["songs"][0]["match"] == "title"
    assert r["songs"][0]["title"] == {"en": LAG, "dn": "लग जा गले"}


def test_an_artist_is_the_top_result_and_their_songs_follow_by_popularity(api):
    client, ids = api
    r = get(client, "/api/search", q="lata")
    assert r["top"] == {"kind": "artist", "item": r["artists"][0]}
    assert r["artists"][0]["id"] == ids["lata"] and r["artists"][0]["songs"] == 3
    assert [s["id"] for s in r["songs"]] == [ids["lag"], ids["aap"], ids["naina"]]
    assert {s["match"] for s in r["songs"]} == {"credits"}


def test_a_film_search_finds_the_film_and_its_songs(api):
    client, ids = api
    r = get(client, "/api/search", q="Woh Kaun Thi")
    assert r["top"]["kind"] == "film" and r["films"][0]["id"] == ids["wkt"]
    assert r["films"][0]["songs"] == 2 and r["films"][0]["year"] == 1964
    assert [s["id"] for s in r["songs"]] == [ids["lag"], ids["naina"]]


def test_lyrics_are_searched_with_a_snippet_but_wrong_lyrics_give_none(api):
    client, ids = api
    r = get(client, "/api/search", q="haseen raat", type="lyrics")
    assert [s["id"] for s in r["lyrics"]] == [ids["lag"]]
    assert "haseen raat" in r["lyrics"][0]["snippet"]
    assert r["songs"] == [] and r["artists"] == []
    r = get(client, "/api/search", q="wrong words", type="lyrics")
    assert r["lyrics"][0]["snippet"] is None


def test_an_empty_query_gives_no_results_not_an_error(api):
    client, _ = api
    r = get(client, "/api/search", q="  ")
    assert (r["top"], r["songs"], r["suggestions"]) == (None, [], [])


def test_no_match_gives_suggestions(api):
    client, ids = api
    r = get(client, "/api/search", q="Lag Gale Raat Dil")
    assert r["songs"] == [] and r["top"] is None
    assert r["suggestions"] and r["suggestions"][0] == {
        "kind": "song", "id": ids["lag"], "name": {"en": LAG, "dn": "लग जा गले"}}


# Pages ------------------------------------------------------------------------------

def test_the_song_page_has_credits_categories_lyrics_and_more_from_the_film(api):
    client, ids = api
    r = get(client, f"/api/songs/{ids['lag']}")
    assert r["year"] == 1964 and r["film"]["name"] == {"en": "Woh Kaun Thi", "dn": None}
    assert [p["id"] for p in r["credits"]["music_director"]] == [ids["madan"]]
    assert r["credits"]["actor"] == []
    assert [c["name"] for c in r["categories"]] == ["Love Songs", "Sad Songs"]
    assert r["lyrics"]["devanagari"].startswith("लग जा गले")
    assert [s["id"] for s in r["more_from_film"]] == [ids["naina"]]


def test_lyrics_the_curator_found_wrong_are_not_shown(api):
    client, ids = api
    assert get(client, f"/api/songs/{ids['naina']}")["lyrics"] == {
        "roman": None, "devanagari": None}


def test_the_artist_page_lists_songs_films_roles_and_years(api):
    client, ids = api
    r = get(client, f"/api/people/{ids['lata']}")
    assert r["roles"] == ["singer"] and r["years"] == {"from": 1962, "to": 1964}
    assert [s["id"] for s in r["songs"]] == [ids["lag"], ids["aap"], ids["naina"]]
    assert [(f["id"], f["songs"]) for f in r["films"]] == [(ids["wkt"], 2), (ids["anpadh"], 1)]


def test_the_film_page_lists_its_songs(api):
    client, ids = api
    r = get(client, f"/api/films/{ids['wkt']}")
    assert (r["year"], r["album_type"]) == (1964, "film") and len(r["songs"]) == 2


def test_home_has_popular_songs_categories_decades_and_artists(api):
    client, ids = api
    r = get(client, "/api/home")
    assert [s["id"] for s in r["popular"]] == [ids["lag"], ids["aap"], ids["naina"], ids["yeh"]]
    assert [(c["name"], c["songs"]) for c in r["categories"]] == [
        ("Love Songs", 1), ("Sad Songs", 1)]
    assert [(d["decade"], d["songs"]) for d in r["decades"]] == [(1960, 3), (1970, 1)]
    assert r["artists"][0]["id"] == ids["lata"]


def test_browse_by_category_and_decade(api):
    client, ids = api
    r = get(client, f"/api/categories/{ids['love']}")
    assert (r["name"], r["total"], r["songs"][0]["id"]) == ("Love Songs", 1, ids["lag"])
    r = get(client, "/api/decades/1960", limit=2)
    assert r["total"] == 3 and [s["id"] for s in r["songs"]] == [ids["lag"], ids["aap"]]
    assert client.get("/api/decades/1965").status_code == 422


@pytest.mark.parametrize("path", ["/api/songs/999999", "/api/people/999999",
                                  "/api/films/999999", "/api/categories/999999"])
def test_an_unknown_id_is_404(api, path):
    client, _ = api
    assert client.get(path).status_code == 404


# The two modes (plan §7.1) ----------------------------------------------------------

def test_without_the_server_setting_no_internal_field_is_ever_returned(public):
    client, ids = public
    assert get(client, "/api/config") == {"internal_available": False}
    for path in ("/api/home", f"/api/songs/{ids['lag']}", f"/api/people/{ids['lata']}",
                 f"/api/films/{ids['wkt']}", f"/api/categories/{ids['love']}",
                 "/api/decades/1960"):
        assert not has_key(get(client, path, internal="true"), "internal"), path
    assert not has_key(get(client, "/api/search", q="lata", internal="true"), "internal")


def test_the_internal_view_is_only_given_when_asked(api):
    client, ids = api
    assert get(client, "/api/config") == {"internal_available": True}
    assert not has_key(get(client, f"/api/songs/{ids['lag']}"), "internal")
    r = get(client, f"/api/songs/{ids['lag']}", internal="true")["internal"]
    assert r["status"] == "reviewed" and r["views"] == 1000
    assert r["curator_changes"] == [{"attribute": "release_year", "before": 1963,
                                     "after": 1964}]
    assert r["attributes"]["title"]["answer"] == "confirm"
    assert r["lyrics"]["roman"] == {"verdict": "right", "problem": None}
    home = get(client, "/api/home", internal="true")["internal"]["summary"]
    assert (home["catalog_songs"], home["reviewed_popular"], home["reviewed_long_tail"]) == (
        69940, 2, 2)
    person = get(client, f"/api/people/{ids['lata']}", internal="true")["internal"]
    assert person["linked"] is True
