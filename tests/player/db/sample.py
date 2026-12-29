"""The small published catalog the player's tests run on (music player plan §6.2, §7.3):
Lag Ja Gale in both scripts with lyrics and a curator correction, Naina Barse with lyrics
found wrong, two Roman-only titles (one with Roman-only lyrics), and a summary row."""

import json

from sqlalchemy import text

from verimu.catalog.normalize import comparison_key as key

LAG = "Lag Ja Gale"


def _keys(*names: str | None) -> str:
    return " | ".join(dict.fromkeys(key(n) for n in names if n))


def load(conn) -> dict[str, int]:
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
    aap = song("aap", "Aap Ki Nazron Ne Samjha", None, ids["anpadh"], 1962, ids["lata"], 800,
               "aap ki nazron ne samjha pyar ke qabil mujhe")
    conn.execute(text("INSERT INTO published.song_lyrics VALUES (:s, 'roman', :t, "
                      "'not_reviewed', NULL)"),
                 dict(s=aap, t="aap ki nazron ne samjha\npyar ke qabil mujhe"))
    song("yeh", "Yeh Duniya Yeh Mehfil", None, None, 1970, ids["rafi"], None)
    conn.execute(text("INSERT INTO published.summary VALUES (1, 69940, 7000, 62940, 4, 2, 2, "
                      ":r, now())"), {"r": run})
    return ids
