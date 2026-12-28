"""What the player reads (music player plan §6, §7.1). Published schema only.

Every name and title is returned in both scripts, `{"en": ..., "dn": ...}`, either of which
may be null; the front-end shows the preferred script and falls back to the other (plan §7.2).
Fields for the internal view are added only when `internal` is true; the caller decides that
from the server setting, so they never reach a customer (plan §7.1).
"""

from typing import Any

from sqlalchemy import Connection, and_, case, desc, distinct, func, literal, or_, select

from verimu.catalog.model import published as P
from verimu.catalog.normalize import comparison_key

MATCH = 0.6
"""Least trigram word similarity for a search match (plan §6.1): PostgreSQL's default
`pg_trgm.word_similarity_threshold`. At 0.5, "lata" half-matched the title "lag ja gale"."""
SUGGEST = 0.3
"""Least similarity for a *did you mean* suggestion."""
ROLES = ("singer", "music_director", "lyricist", "actor")
POPULAR = 10
ARTISTS = 12
GROUP = 5
"""Artists, films and lyrics shown with *all* results."""


def name(en: str | None, dn: str | None) -> dict[str, str | None]:
    return {"en": en, "dn": dn}


def _views_order():
    return (P.song_search.c.views.desc().nulls_last(), P.song.c.title_en, P.song.c.id)


# Songs --------------------------------------------------------------------------------

def song_summaries(conn: Connection, ids: list[int], internal: bool) -> list[dict[str, Any]]:
    """Song cards in the order of `ids`: title, year, film and singers."""
    if not ids:
        return []
    s, f, ss = P.song, P.film, P.song_search
    rows = {r.id: r for r in conn.execute(
        select(s.c.id, s.c.title_en, s.c.title_dn, s.c.release_year, s.c.status,
               f.c.id.label("film_id"), f.c.name_en.label("film_en"),
               f.c.name_dn.label("film_dn"), ss.c.views)
        .select_from(s.outerjoin(f, f.c.id == s.c.film_id)
                     .outerjoin(ss, ss.c.song_id == s.c.id))
        .where(s.c.id.in_(ids)))}
    singers: dict[int, list[dict[str, Any]]] = {}
    for r in conn.execute(
            select(P.song_credit.c.song_id, P.person.c.id, P.person.c.name_en,
                   P.person.c.name_dn)
            .join(P.person, P.person.c.id == P.song_credit.c.person_id)
            .where(P.song_credit.c.song_id.in_(ids), P.song_credit.c.role == "singer")
            .order_by(P.song_credit.c.song_id, P.song_credit.c.position)):
        singers.setdefault(r.song_id, []).append(
            {"id": r.id, "name": name(r.name_en, r.name_dn)})
    out = []
    for i in ids:
        r = rows.get(i)
        if r is None:
            continue
        card: dict[str, Any] = {
            "id": r.id, "title": name(r.title_en, r.title_dn), "year": r.release_year,
            "film": ({"id": r.film_id, "name": name(r.film_en, r.film_dn)}
                     if r.film_id else None),
            "singers": singers.get(r.id, [])}
        if internal:
            card["internal"] = {"status": r.status, "views": r.views}
        out.append(card)
    return out


def _credits(conn: Connection, song_id: int) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {r: [] for r in ROLES}
    for r in conn.execute(
            select(P.song_credit.c.role, P.person.c.id, P.person.c.name_en, P.person.c.name_dn)
            .join(P.person, P.person.c.id == P.song_credit.c.person_id)
            .where(P.song_credit.c.song_id == song_id)
            .order_by(P.song_credit.c.role, P.song_credit.c.position)):
        out[r.role].append({"id": r.id, "name": name(r.name_en, r.name_dn)})
    return out


def _categories(conn: Connection, song_id: int) -> list[dict[str, Any]]:
    c = P.category
    return [{"id": r.id, "name": r.name, "kind": r.kind} for r in conn.execute(
        select(c.c.id, c.c.name, c.c.kind)
        .join(P.song_category, P.song_category.c.category_id == c.c.id)
        .where(P.song_category.c.song_id == song_id).order_by(c.c.position, c.c.name))]


def song(conn: Connection, song_id: int, internal: bool) -> dict[str, Any] | None:
    """The song page: credits, categories, lyrics (unless the curator found them wrong) and
    more songs from the same film."""
    cards = song_summaries(conn, [song_id], internal)
    if not cards:
        return None
    out = cards[0]
    row = conn.execute(select(P.song).where(P.song.c.id == song_id)).one()
    out["credits"] = _credits(conn, song_id)
    out["categories"] = _categories(conn, song_id)
    lyrics_rows = list(conn.execute(select(P.song_lyrics)
                                    .where(P.song_lyrics.c.song_id == song_id)))
    out["lyrics"] = {script: next((r.text for r in lyrics_rows if r.script == script
                                   and r.verdict != "wrong" and r.text), None)
                     for script in ("roman", "devanagari")}
    more: list[int] = []
    if row.film_id is not None:
        more = list(conn.execute(
            select(P.song.c.id).outerjoin(P.song_search, P.song_search.c.song_id == P.song.c.id)
            .where(P.song.c.film_id == row.film_id, P.song.c.id != song_id)
            .order_by(*_views_order()).limit(POPULAR)).scalars())
    out["more_from_film"] = song_summaries(conn, more, False)
    if internal:
        out["internal"] |= _song_internal(conn, row, lyrics_rows)
    return out


def _song_internal(conn: Connection, row, lyrics_rows) -> dict[str, Any]:
    attrs = {r.attribute: r for r in conn.execute(
        select(P.song_attribute).where(P.song_attribute.c.song_id == row.id))}
    search = conn.execute(select(P.song_search).where(P.song_search.c.song_id == row.id)
                          ).first()
    history = conn.execute(
        select(P.song_change).where(P.song_change.c.song_id == row.id)
        .order_by(P.song_change.c.id.desc()).limit(50))
    return {
        "reviewed_at": row.reviewed_at, "published_at": row.published_at,
        "publish_run": row.publish_run,
        "list_score": search.list_score if search else None,
        "attributes": {a: {"origin": r.origin, "answer": r.answer,
                           "evidence_kind": r.evidence_kind, "decided_at": r.decided_at,
                           "value": r.value, "matches": r.matches}
                       for a, r in sorted(attrs.items())},
        "curator_changes": [{"attribute": a, "before": r.source_value, "after": r.value}
                            for a, r in sorted(attrs.items())
                            if r.answer == "correct" and r.source_value is not None],
        "lyrics": {r.script: {"verdict": r.verdict, "problem": r.problem}
                   for r in lyrics_rows},
        "history": [{"attribute": h.attribute, "reason": h.reason, "old": h.old_value,
                     "new": h.new_value, "run_id": h.run_id, "at": h.created_at}
                    for h in history],
    }


# People, films, categories, decades -------------------------------------------------

def person(conn: Connection, person_id: int, internal: bool) -> dict[str, Any] | None:
    p = conn.execute(select(P.person).where(P.person.c.id == person_id)).first()
    if p is None:
        return None
    sc = P.song_credit
    roles: dict[int, list[str]] = {}
    for r in conn.execute(select(sc.c.song_id, sc.c.role).where(sc.c.person_id == person_id)
                          .order_by(sc.c.role)):
        roles.setdefault(r.song_id, []).append(r.role)
    ids = list(conn.execute(
        select(P.song.c.id).outerjoin(P.song_search, P.song_search.c.song_id == P.song.c.id)
        .where(P.song.c.id.in_(list(roles))).order_by(*_views_order())).scalars())
    songs = song_summaries(conn, ids, internal)
    for card in songs:
        card["roles"] = sorted(set(roles[card["id"]]), key=ROLES.index)
    years = [c["year"] for c in songs if c["year"]]
    out: dict[str, Any] = {
        "id": p.id, "name": name(p.name_en, p.name_dn),
        "roles": sorted({r for rs in roles.values() for r in rs}, key=ROLES.index),
        "years": {"from": min(years), "to": max(years)} if years else None,
        "songs": songs, "films": _films_of(conn, ids)}
    if internal:
        out["internal"] = {"linked": p.linked, "catalog_person_id": p.catalog_person_id}
    return out


def _films_of(conn: Connection, song_ids: list[int]) -> list[dict[str, Any]]:
    if not song_ids:
        return []
    f, s = P.film, P.song
    return [{"id": r.id, "name": name(r.name_en, r.name_dn), "year": r.year, "songs": r.n}
            for r in conn.execute(
                select(f.c.id, f.c.name_en, f.c.name_dn, func.min(s.c.release_year)
                       .label("year"), func.count().label("n"))
                .join(s, s.c.film_id == f.c.id).where(s.c.id.in_(song_ids))
                .group_by(f.c.id).order_by(desc("n"), "year", f.c.name_en))]


def film(conn: Connection, film_id: int, internal: bool) -> dict[str, Any] | None:
    f = conn.execute(select(P.film).where(P.film.c.id == film_id)).first()
    if f is None:
        return None
    ids = list(conn.execute(
        select(P.song.c.id).outerjoin(P.song_search, P.song_search.c.song_id == P.song.c.id)
        .where(P.song.c.film_id == film_id).order_by(*_views_order())).scalars())
    songs = song_summaries(conn, ids, internal)
    years = [c["year"] for c in songs if c["year"]]
    out: dict[str, Any] = {"id": f.id, "name": name(f.name_en, f.name_dn),
                           "album_type": f.album_type, "year": min(years) if years else None,
                           "songs": songs}
    if internal:
        out["internal"] = {"linked": f.linked, "catalog_album_id": f.catalog_album_id}
    return out


def categories(conn: Connection) -> list[dict[str, Any]]:
    """Categories that hold at least one published song, in list order (FR-25)."""
    c = P.category
    return [{"id": r.id, "name": r.name, "kind": r.kind, "songs": r.n} for r in conn.execute(
        select(c.c.id, c.c.name, c.c.kind, func.count().label("n"))
        .join(P.song_category, P.song_category.c.category_id == c.c.id)
        .group_by(c.c.id).order_by(c.c.position, c.c.name))]


def _page(conn: Connection, where, limit: int, offset: int, internal: bool,
          join=None) -> dict[str, Any]:
    base = P.song.outerjoin(P.song_search, P.song_search.c.song_id == P.song.c.id)
    if join is not None:
        base = base.join(*join)
    total = conn.execute(select(func.count()).select_from(base).where(where)).scalar_one()
    ids = list(conn.execute(select(P.song.c.id).select_from(base).where(where)
                            .order_by(*_views_order()).limit(limit).offset(offset)).scalars())
    return {"total": total, "songs": song_summaries(conn, ids, internal)}


def category(conn: Connection, category_id: int, limit: int, offset: int,
             internal: bool) -> dict[str, Any] | None:
    c = conn.execute(select(P.category).where(P.category.c.id == category_id)).first()
    if c is None:
        return None
    page = _page(conn, P.song_category.c.category_id == category_id, limit, offset, internal,
                 (P.song_category, P.song_category.c.song_id == P.song.c.id))
    return {"id": c.id, "name": c.name, "kind": c.kind, **page}


def decades(conn: Connection) -> list[dict[str, Any]]:
    d = (P.song.c.release_year // 10 * 10).label("decade")
    return [{"decade": r.decade, "songs": r.n} for r in conn.execute(
        select(d, func.count().label("n")).where(P.song.c.release_year.is_not(None))
        .group_by(d).order_by(d))]


def decade(conn: Connection, start: int, limit: int, offset: int,
           internal: bool) -> dict[str, Any]:
    where = and_(P.song.c.release_year >= start, P.song.c.release_year < start + 10)
    return {"decade": start, **_page(conn, where, limit, offset, internal)}


def _artists(conn: Connection, where, order, limit: int) -> list[dict[str, Any]]:
    p, sc = P.person, P.song_credit
    rows = list(conn.execute(
        select(p.c.id, p.c.name_en, p.c.name_dn,
               func.count(distinct(sc.c.song_id)).label("n"),
               func.array_agg(distinct(sc.c.role)).label("roles"))
        .join(sc, sc.c.person_id == p.c.id).where(where).group_by(p.c.id)
        .order_by(*order(func.count(distinct(sc.c.song_id))), p.c.name_en).limit(limit)))
    return [{"id": r.id, "name": name(r.name_en, r.name_dn), "songs": r.n,
             "roles": sorted(r.roles, key=ROLES.index)} for r in rows]


def home(conn: Connection, internal: bool) -> dict[str, Any]:
    popular = list(conn.execute(
        select(P.song.c.id).outerjoin(P.song_search, P.song_search.c.song_id == P.song.c.id)
        .order_by(*_views_order()).limit(POPULAR)).scalars())
    out: dict[str, Any] = {
        "popular": song_summaries(conn, popular, internal),
        "categories": categories(conn),
        "decades": decades(conn),
        "artists": _artists(conn, literal(True), lambda n: (n.desc(),), ARTISTS)}
    if internal:
        out["internal"] = {"summary": summary(conn)}
    return out


def summary(conn: Connection) -> dict[str, Any] | None:
    row = conn.execute(select(P.summary)).first()
    return None if row is None else {k: getattr(row, k) for k in row._fields if k != "id"}


# Search -----------------------------------------------------------------------------

def search(conn: Connection, q: str, kind: str, limit: int, internal: bool) -> dict[str, Any]:
    """Songs, artists, films and lyrics matching free text, in either script (plan §6.1).

    The query is folded to a comparison key, so spelling and script do not matter. Title
    matches rank first, then film, people and categories; ties by similarity, then by
    popularity (§8, 4). With no match at all, *did you mean* suggestions are returned."""
    out: dict[str, Any] = {"query": q, "top": None, "songs": [], "artists": [], "films": [],
                           "lyrics": [], "suggestions": []}
    key = comparison_key(q)
    if not key:
        return out
    groups = ("songs", "artists", "films", "lyrics")
    if kind == "all":
        n = {"songs": limit, "artists": GROUP, "films": GROUP, "lyrics": GROUP}
    else:
        n = {k: limit if k == kind else 0 for k in groups}
    if n["songs"]:
        out["songs"] = _search_songs(conn, key, n["songs"], internal)
    if n["artists"]:
        out["artists"] = _artists(
            conn, func.word_similarity(key, P.person.c.name_key) >= MATCH,
            lambda c: (func.word_similarity(key, P.person.c.name_key).desc(), c.desc()),
            n["artists"])
    if n["films"]:
        out["films"] = _search_films(conn, key, n["films"])
    if n["lyrics"]:
        out["lyrics"] = _search_lyrics(conn, q, n["lyrics"], internal)
    out["top"] = _top(conn, key, out)
    if not any(out[k] for k in groups):
        out["suggestions"] = _suggestions(conn, key)
    return out


def _search_songs(conn: Connection, key: str, limit: int, internal: bool) -> list[dict]:
    ss = P.song_search
    title = func.word_similarity(key, ss.c.title_keys)
    anywhere = func.word_similarity(key, ss.c["keys"])
    rows = list(conn.execute(
        select(ss.c.song_id, title.label("title_sim"), anywhere.label("any_sim"))
        .join(P.song, P.song.c.id == ss.c.song_id)
        .where(or_(title >= MATCH, anywhere >= MATCH))
        .order_by(case((title >= MATCH, 0), else_=1), func.greatest(title, anywhere).desc(),
                  *_views_order()).limit(limit)))
    cards = song_summaries(conn, [r.song_id for r in rows], internal)
    by = {r.song_id: r for r in rows}
    for c in cards:
        r = by[c["id"]]
        c["match"] = "title" if r.title_sim >= MATCH else "credits"
        c["score"] = round(float(r.title_sim if r.title_sim >= MATCH else r.any_sim), 3)
    return cards


def _search_films(conn: Connection, key: str, limit: int) -> list[dict[str, Any]]:
    f, s = P.film, P.song
    sim = func.word_similarity(key, f.c.name_key)
    return [{"id": r.id, "name": name(r.name_en, r.name_dn), "year": r.year, "songs": r.n,
             "score": round(float(r.sim), 3)}
            for r in conn.execute(
                select(f.c.id, f.c.name_en, f.c.name_dn, sim.label("sim"),
                       func.min(s.c.release_year).label("year"), func.count().label("n"))
                .join(s, s.c.film_id == f.c.id).where(sim >= MATCH).group_by(f.c.id)
                .order_by(desc("sim"), desc("n"), f.c.name_en).limit(limit))]


def _search_lyrics(conn: Connection, q: str, limit: int, internal: bool) -> list[dict]:
    ss, sl = P.song_search, P.song_lyrics
    query = func.plainto_tsquery("simple", q)
    rows = list(conn.execute(
        select(ss.c.song_id).join(P.song, P.song.c.id == ss.c.song_id)
        .where(ss.c.lyrics.op("@@")(query))
        .order_by(func.ts_rank(ss.c.lyrics, query).desc(), *_views_order()).limit(limit)))
    ids = [r.song_id for r in rows]
    snippets: dict[int, str] = {}
    for r in conn.execute(
            select(sl.c.song_id, func.ts_headline(
                "simple", sl.c.text, query,
                "StartSel=\"\", StopSel=\"\", MaxWords=14, MinWords=6").label("h"))
            .where(sl.c.song_id.in_(ids), sl.c.verdict != "wrong", sl.c.text.is_not(None),
                   func.to_tsvector("simple", sl.c.text).op("@@")(query))
            .order_by(sl.c.song_id, sl.c.script.desc())):
        snippets.setdefault(r.song_id, r.h)
    cards = song_summaries(conn, ids, internal)
    for c in cards:
        c["snippet"] = snippets.get(c["id"])
    return cards


def _top(conn: Connection, key: str, out: dict[str, Any]) -> dict[str, Any] | None:
    """The best single match: a song by title, an artist or a film. Ties go to the song."""
    found = []
    songs = [c for c in out["songs"] if c["match"] == "title"]
    if songs:
        found.append((songs[0]["score"], 0, {"kind": "song", "item": songs[0]}))
    if out["artists"]:
        a = out["artists"][0]
        sim = conn.execute(select(func.word_similarity(key, P.person.c.name_key))
                           .where(P.person.c.id == a["id"])).scalar_one()
        found.append((round(float(sim), 3), 1, {"kind": "artist", "item": a}))
    if out["films"]:
        found.append((out["films"][0]["score"], 2, {"kind": "film", "item": out["films"][0]}))
    if not found:
        return None
    return sorted(found, key=lambda x: (-x[0], x[1]))[0][2]


def _suggestions(conn: Connection, key: str) -> list[dict[str, Any]]:
    """Up to three near names (*did you mean*), from titles, people and films."""
    ss, p, f = P.song_search, P.person, P.film
    t = func.word_similarity(key, ss.c.title_keys)
    rows = list(conn.execute(
        select(literal("song").label("kind"), P.song.c.id, P.song.c.title_en.label("en"),
               P.song.c.title_dn.label("dn"), t.label("sim"))
        .join(P.song, P.song.c.id == ss.c.song_id).where(t >= SUGGEST)
        .union_all(
            select(literal("artist"), p.c.id, p.c.name_en, p.c.name_dn,
                   func.similarity(key, p.c.name_key))
            .where(func.similarity(key, p.c.name_key) >= SUGGEST,
                   p.c.id.in_(select(P.song_credit.c.person_id))),
            select(literal("film"), f.c.id, f.c.name_en, f.c.name_dn,
                   func.similarity(key, f.c.name_key))
            .where(func.similarity(key, f.c.name_key) >= SUGGEST,
                   f.c.id.in_(select(P.song.c.film_id))))
        .order_by(desc("sim")).limit(3)))
    return [{"kind": r.kind, "id": r.id, "name": name(r.en, r.dn)} for r in rows]
