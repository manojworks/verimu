"""The curator app (design §11): login, queue, item screen, search, song page, history.

Server-rendered pages with a little JavaScript for the time-logging heartbeat and keyboard
shortcuts. The simple LAN login of design §11.4: a signed session cookie, SameSite=Lax, and an
Origin check on every form post.
"""

import json
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import Connection, Engine, select
from starlette.middleware.sessions import SessionMiddleware

from verimu.catalog.grade import stage as grade_stage
from verimu.catalog.model.tables import source_record
from verimu.catalog.normalize import categories as category_list
from verimu.catalog.normalize import comparison_key as make_key
from verimu.catalog.review import (
    auth,
    baseline,
    namelink,
    people,
    queue,
    songs,
    timelog,
    view,
    viewcheck,
)
from verimu.catalog.review.decisions import (
    ABSENT_FIELDS,
    ACTIONS,
    Credits,
    DecisionError,
    Evidence,
    NewAlbum,
    NewPerson,
    decide,
)
from verimu.catalog.review.fields import (
    ALBUM_TYPES,
    PERSON_KINDS,
    RECORD_KINDS,
    RECORDING_FIELDS,
    Kind,
    absent_text,
)

HERE = Path(__file__).parent
ATTRIBUTE_LABELS = {"title": "Title", "release_year": "Release year", "album": "Film / album",
                    "singers": "Singers", "music_director": "Music director",
                    "lyricist": "Lyricist", "actors": "On-screen performers",
                    "categories": "Categories", "lyrics": "Lyrics"}
CAUSE_LABELS = {"unchecked": "not checked yet", "missing": "missing", "unknown": "unknown",
                "disputed": "disputed", "not_audited": "not audited yet",
                "failed_check": "failed a check"}
ROLE_LABELS = {"singer": "singer", "music_director": "music director", "lyricist": "lyricist",
               "actor": "on screen"}
SESSION_HOURS = 12
BLIND_KINDS = ("audit",)
"""Kinds that hide the pipeline's value (FR-44). Baseline items show the source values
(product owner, 2026-12-17) and have their own screen."""


class NeedsChoice(Exception):
    """An entered name matches no single person or album: the curator must choose."""

    def __init__(self, choices: dict[str, Any]):
        self.choices = choices


def create_app(engine: Engine, session_secret: str,
               raw_columns: dict[str, str] | None = None) -> FastAPI:
    """The curator app. `raw_columns` maps a catalog field to the source column it was seeded
    from, so the item screen can show the raw source value."""
    if not session_secret or len(session_secret) < 16:
        raise ValueError("The session secret must be at least 16 characters.")
    app = FastAPI(title="Verimu curator", docs_url=None, redoc_url=None, openapi_url=None)
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.globals.update(fields=RECORDING_FIELDS, Kind=Kind, actions=ACTIONS,
                                 absent_text=absent_text,
                                 album_types=ALBUM_TYPES, person_kinds=PERSON_KINDS,
                                 kind_labels=queue.KIND_LABELS, lane_nouns=queue.LANE_NOUNS,
                                 record_kinds=RECORD_KINDS,
                                 category_list=category_list.load())
    raw_columns = raw_columns or {}

    @app.middleware("http")
    async def same_origin_posts(request: Request, call_next):
        """Refuse form posts from other sites (the forgery guard of design §11.4)."""
        if request.method == "POST":
            origin = request.headers.get("origin")
            if origin and urlparse(origin).netloc != request.headers.get("host", ""):
                return Response("Cross-site request refused.", status_code=403)
        return await call_next(request)

    app.add_middleware(SessionMiddleware, secret_key=session_secret,
                       session_cookie="verimu_session", max_age=SESSION_HOURS * 3600,
                       same_site="lax", https_only=False)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    # -- helpers -----------------------------------------------------------------------------

    def who(request: Request, conn: Connection) -> auth.Curator | None:
        cid = request.session.get("cid")
        if cid is None:
            return None
        cur = auth.curator_by_id(conn, cid)
        if cur is None or not cur.active:
            request.session.clear()
            return None
        return cur

    def to_login(request: Request) -> RedirectResponse:
        return RedirectResponse("/login?" + urlencode({"next": str(request.url.path)}), 303)

    def page(request: Request, conn: Connection, name: str, cur: auth.Curator,
             status_code: int = 200, **ctx: Any) -> HTMLResponse:
        hours, budget = timelog.week_hours(conn, cur.id)
        return templates.TemplateResponse(request, name, {
            "me": cur, "hours": hours, "budget": budget, **ctx}, status_code=status_code)

    def song_line(conn: Connection, rid: int) -> view.SongLine:
        return view.song_lines(conn, [rid])[0]

    # -- login -------------------------------------------------------------------------------

    @app.get("/login", response_class=HTMLResponse)
    def login_form(request: Request, next: str = "/"):
        return templates.TemplateResponse(request, "login.html", {"next": next, "error": None})

    @app.post("/login")
    async def login(request: Request):
        form = await request.form()
        target = str(form.get("next") or "/")
        if not target.startswith("/") or target.startswith("//"):
            target = "/"
        with engine.connect() as conn:
            cur = auth.authenticate(conn, str(form.get("name", "")),
                                    str(form.get("password", "")))
        if cur is None:
            return templates.TemplateResponse(
                request, "login.html", {"next": target, "error": "Name or password is wrong."},
                status_code=401)
        request.session.clear()
        request.session["cid"] = cur.id
        return RedirectResponse(target, 303)

    @app.post("/logout")
    def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/login", 303)

    # -- home and queue ----------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        with engine.connect() as conn:
            cur = who(request, conn)
            if cur is None:
                return to_login(request)
            f = queue.Filters.from_query(dict(request.query_params))
            items = queue.open_items(conn, f)
            rows = []
            person_ids = [int(it.target["entity_id"]) for it in items
                          if (it.target or {}).get("entity_type") == "person"]
            person_names = view.names(conn, "person", person_ids)
            for it in items:
                t = it.target or {}
                rid = t.get("entity_id")
                if t.get("entity_type") == "person":
                    rows.append((it, None, person_names.get(int(rid), "")))
                else:
                    rows.append((it, song_line(conn, int(rid)) if rid else None, None))
            checks = viewcheck.metrics(conn)
            done, total = baseline.progress(conn)
            return page(request, conn, "home.html", cur, counts=queue.open_counts(conn),
                        baseline_done=done, baseline_total=total,
                        kinds=queue.open_kind_counts(conn),
                        view_checks=checks if checks.checked or checks.open else None,
                        rows=rows, filters=f, query=urlencode(f.as_query()),
                        pick=queue.pick_summary(conn),
                        grades=grade_stage.summary(conn),
                        songs_left_out=songs.left_out_count(conn),
                        frozen=view.frozen_exists(conn),
                        recordings=view.count_recordings(conn))

    @app.get("/next")
    def next_item(request: Request):
        with engine.connect() as conn:
            if who(request, conn) is None:
                return to_login(request)
            f = queue.Filters.from_query(dict(request.query_params))
            skipped = request.session.get("skipped", [])
            skip = request.query_params.get("skip")
            if skip and skip.isdigit():
                skipped = [*skipped, int(skip)][-200:]
                request.session["skipped"] = skipped
            item = queue.next_item(conn, f, skipped)
            if item is None and skipped:
                request.session["skipped"] = []
                item = queue.next_item(conn, f)
        query = urlencode(f.as_query())
        if item is None:
            return RedirectResponse("/?" + query + ("&" if query else "") + "empty=1", 303)
        return RedirectResponse(f"/items/{item.id}" + (f"?{query}" if query else ""), 303)

    # -- item screen -------------------------------------------------------------------------

    def item_context(conn: Connection, item, cur: auth.Curator) -> dict[str, Any]:
        target = item.target or {}
        fld = target.get("field")
        rid = int(target["entity_id"])
        current = view.current_value(conn, "recording", rid, fld)
        album_value = view.current_value(conn, "recording", rid, "album")
        related = []
        aid = view.album_id(album_value.value) if album_value is not None else None
        if aid is not None:
            related = [s for s in view.song_lines(conn, view.recordings_of_album(
                conn, aid, 12)) if s.id != rid][:10]
        return {
            "item": item, "fld": fld, "spec": RECORDING_FIELDS.get(fld), "rid": rid,
            "song": song_line(conn, rid), "current": current,
            "shown": view.display(conn, fld, current.value) if current else "",
            "prefill": prefill(conn, fld, current.value if current else None),
            "sources": view.sources_of(conn, current.id, raw_columns.get(fld)) if current else [],
            "checks": view.checks_of(conn, current.id) if current else [],
            "versions": len(view.history(conn, "recording", rid, fld)) if current else 0,
            "related": related, "blind": item.kind in BLIND_KINDS,
            "decidable": target.get("entity_type") == "recording" and fld in RECORDING_FIELDS,
            "absent_ok": fld in ABSENT_FIELDS,
        }

    def view_check_context(conn: Connection, item) -> dict[str, Any]:
        rid = int(item.target["entity_id"])
        song = song_line(conn, rid)
        singers = view.current_value(conn, "recording", rid, "singers")
        return {"item": item, "rid": rid, "song": song,
                "automated": item.target.get("automated", {"views": 0, "uploads": []}),
                "singers": view.display(conn, "singers", singers.value) if singers else "",
                "query": " ".join(x for x in (song.title, song.album) if x)}

    def name_link_context(conn: Connection, item) -> dict[str, Any]:
        t = item.target
        rid = int(t["entity_id"])
        song = song_line(conn, rid)
        others = {f: view.display(conn, f, v.value) for f in ("singers", "music_director")
                  if (v := view.current_value(conn, "recording", rid, f)) is not None}
        typed_key = t["key"]
        names = namelink.entered(conn, rid)
        also = [namelink.FIELD_LABELS[f] for f, ns in names.items()
                if f != t["field"] and any(make_key(n) == typed_key for n in ns)]
        return {"item": item, "rid": rid, "song": song, "fld": t["field"],
                "role": namelink.FIELD_LABELS.get(t["field"], t["field"]),
                "role_word": namelink.ROLE_WORDS.get(t["field"], t["field"]),
                "role_phrase": namelink.ROLE_PHRASES.get(t["field"], t["field"]),
                "entered": names.get(t["field"], [t["name"]]), "typed_key": typed_key,
                "also_in": also, "make_key": make_key,
                "is_album": t["field"] == "album", "typed": t["name"],
                "step": t.get("step"), "others": others,
                "candidates": namelink.candidates(conn, t["field"], t["name"]),
                "album_types": namelink.ALBUM_TYPE_LABELS,
                "query": " ".join(x for x in (t["name"], song.title, song.album) if x)}

    def person_check_context(conn: Connection, item) -> dict[str, Any]:
        pid = int(item.target["entity_id"])
        s = people.screen(conn, pid)
        return {"item": item, "p": s, "kind_labels_person": people.KIND_LABELS,
                "query": " ".join(x for x in (s.name, s.roles[0][0].lower() if s.roles
                                              else "") if x)}

    def song_review_context(conn: Connection, item) -> dict[str, Any]:
        rid = int(item.target["entity_id"])
        s = songs.screen(conn, rid)
        return {"item": item, "rid": rid, "s": s, "song": s.song,
                "lyrics_problems": baseline.LYRICS_PROBLEMS, "script_labels": songs.SCRIPT_LABELS}

    def baseline_context(conn: Connection, item) -> dict[str, Any]:
        rid = int(item.target["entity_id"])
        done, total = baseline.progress(conn)
        return {"item": item, "rid": rid, "song": song_line(conn, rid),
                "shown": baseline.shown_values(conn, rid),
                "first_line": baseline.first_lyric_line(conn, rid),
                "lyrics_problems": baseline.LYRICS_PROBLEMS, "done": done, "total": total}

    @app.get("/items/{item_id}", response_class=HTMLResponse)
    def item_page(request: Request, item_id: int):
        with engine.begin() as conn:
            cur = who(request, conn)
            if cur is None:
                return to_login(request)
            item = queue.get_item(conn, item_id)
            if item is None:
                return page(request, conn, "message.html", cur, 404,
                            message="No such review item.")
            timer = timelog.open_timer(conn, item_id, cur.id) if item.state == "open" else None
            stream = queue.Filters.from_query(dict(request.query_params)).in_stream(item.kind)
            query = urlencode(stream.as_query())
            left = queue.count_open(conn, stream)
            pick = queue.pick_summary(conn) if stream.picking else None
            if item.kind == "baseline":
                return page(request, conn, "baseline.html", cur, timer=timer, error=None,
                            form={}, query_string=query, stream_left=left, pick=pick,
                            **baseline_context(conn, item))
            if item.kind == "view_check":
                return page(request, conn, "view_check.html", cur, timer=timer, error=None,
                            form={}, query_string=query, stream_left=left,
                            **view_check_context(conn, item))
            if item.kind == namelink.KIND:
                return page(request, conn, "name_link.html", cur, timer=timer, error=None,
                            form={}, query_string=query, stream_left=left,
                            **name_link_context(conn, item))
            if item.kind == people.KIND:
                return page(request, conn, "person_check.html", cur, timer=timer, error=None,
                            form={}, query_string=query, stream_left=left, pick=pick,
                            return_to=request.query_params.get("return_to", ""),
                            **person_check_context(conn, item))
            if item.kind == songs.KIND:
                return page(request, conn, "song_review.html", cur, timer=timer, error=None,
                            form={}, choices={}, query_string=query, stream_left=left,
                            **song_review_context(conn, item))
            ctx = item_context(conn, item, cur)
            return page(request, conn, "item.html", cur, timer=timer, error=None, form={},
                        choices={}, query=query, stream_left=left,
                        return_to=request.query_params.get("return_to", ""), **ctx)

    @app.post("/timers/{timer_id}/beat")
    def heartbeat(request: Request, timer_id: int):
        with engine.begin() as conn:
            cur = who(request, conn)
            if cur is None:
                return JSONResponse({"ok": False}, 401)
            result = timelog.beat(conn, timer_id, cur.id)
        if result is None:
            return JSONResponse({"ok": False}, 404)
        return {"ok": True, "seconds": result[0], "capped": result[1]}

    @app.post("/items/{item_id}/decide", response_class=HTMLResponse)
    async def item_decide(request: Request, item_id: int):
        form = {k: str(v) for k, v in (await request.form()).items()}
        timer = int(form["timer_id"]) if form.get("timer_id", "").isdigit() else None
        return_to = form.get("return_to", "")
        query = form.get("query", "")
        with engine.connect() as conn:
            cur = who(request, conn)
            if cur is None:
                return to_login(request)
            item = queue.get_item(conn, item_id)
            if item is None:
                return page(request, conn, "message.html", cur, 404,
                            message="No such review item.")
            conn.commit()  # end the read transaction; the decision gets its own
            error, choices = None, {}
            if item.kind == "baseline":
                try:
                    with conn.begin():
                        baseline.decide(conn, item_id, cur.id, form, timer)
                except DecisionError as e:
                    return page(request, conn, "baseline.html", cur, 422, timer=timer,
                                error=str(e), form=form, query_string=query,
                                **baseline_context(conn, item))
                return RedirectResponse("/next" + (f"?{query}" if query else ""), 303)
            if item.kind == "view_check":
                try:
                    with conn.begin():
                        evidence = Evidence(form.get("evidence_kind") or "none",
                                            form.get("citation", ""), "",
                                            form.get("justification", ""))
                        viewcheck.decide_views(conn, item_id, cur.id, form.get("action", ""),
                                               evidence, form.get("views", ""),
                                               form.get("uploads", ""), timer)
                except DecisionError as e:
                    return page(request, conn, "view_check.html", cur, 422, timer=timer,
                                error=str(e), form=form, query_string=query,
                                **view_check_context(conn, item))
                return RedirectResponse("/next" + (f"?{query}" if query else ""), 303)
            if item.kind == namelink.KIND:
                try:
                    with conn.begin():
                        namelink.decide(conn, item_id, cur.id, form, timer)
                except DecisionError as e:
                    return page(request, conn, "name_link.html", cur, 422, timer=timer,
                                error=str(e), form=form, query_string=query,
                                **name_link_context(conn, item))
                return RedirectResponse("/next" + (f"?{query}" if query else ""), 303)
            if item.kind == people.KIND:
                try:
                    with conn.begin():
                        people.decide(conn, item_id, cur.id, form, timer)
                except DecisionError as e:
                    return page(request, conn, "person_check.html", cur, 422, timer=timer,
                                error=str(e), form=form, query_string=query,
                                return_to=return_to, **person_check_context(conn, item))
                if return_to.startswith("/") and not return_to.startswith("//"):
                    return RedirectResponse(return_to, 303)
                return RedirectResponse("/next" + (f"?{query}" if query else ""), 303)
            if item.kind == songs.KIND:
                try:
                    with conn.begin():
                        songs.decide(conn, item_id, cur.id, form, timer)
                except songs.NeedsChoice as e:
                    return page(request, conn, "song_review.html", cur, 422, timer=timer,
                                error=str(e), form=form, choices=e.choices, query_string=query,
                                **song_review_context(conn, item))
                except DecisionError as e:
                    return page(request, conn, "song_review.html", cur, 422, timer=timer,
                                error=str(e), form=form, choices={}, query_string=query,
                                **song_review_context(conn, item))
                return RedirectResponse("/next" + (f"?{query}" if query else ""), 303)
            try:
                with conn.begin():
                    action = form.get("action", "")
                    evidence = Evidence(form.get("evidence_kind") or "none",
                                        form.get("citation", ""), form.get("citation_url", ""),
                                        form.get("justification", ""))
                    value = (parse_value(conn, (item.target or {}).get("field"), form)
                             if action == "enter" else None)
                    decide(conn, item_id, cur.id, action, evidence, value, timer)
            except NeedsChoice as e:
                choices = e.choices
                error = "Some names match more than one entry, or none: choose below."
            except DecisionError as e:
                error = str(e)
            if error is None:
                if return_to.startswith("/") and not return_to.startswith("//"):
                    return RedirectResponse(return_to, 303)
                return RedirectResponse("/next" + (f"?{query}" if query else ""), 303)
            ctx = item_context(conn, item, cur)
            return page(request, conn, "item.html", cur, 422, timer=timer, error=error,
                        form=form, choices=choices, query=query, return_to=return_to, **ctx)

    # -- search, songs, people, albums -------------------------------------------------------

    @app.get("/search", response_class=HTMLResponse)
    def search(request: Request, q: str = ""):
        with engine.connect() as conn:
            cur = who(request, conn)
            if cur is None:
                return to_login(request)
            hits = view.search(conn, q) if q.strip() else []
            songs = view.song_lines(conn, [h.entity_id for h in hits
                                           if h.entity_type == "recording"])
            people = [h for h in hits if h.entity_type == "person"]
            albums = [h for h in hits if h.entity_type == "album"]
            return page(request, conn, "search.html", cur, q=q, songs=songs, people=people,
                        albums=albums)

    @app.get("/songs/{rid}", response_class=HTMLResponse)
    def song(request: Request, rid: int):
        with engine.connect() as conn:
            cur = who(request, conn)
            if cur is None:
                return to_login(request)
            values = view.current_values(conn, "recording", rid)
            if not values and view.source_key_of(conn, rid) is None:
                return page(request, conn, "message.html", cur, 404, message="No such song.")
            rows = []
            for name, spec in RECORDING_FIELDS.items():
                v = values.get(name)
                rows.append((spec, v, view.display(conn, name, v.value) if v else "",
                             view.sources_of(conn, v.id) if v else [],
                             view.checks_of(conn, v.id) if v else []))
            open_items = {(it.target or {}).get("field"): it
                          for it in queue.items_for_recording(conn, rid)}
            review = next((it for it in queue.items_for_recording(conn, rid)
                           if it.kind == songs.KIND), None)
            album_value = values.get("album")
            people = {}
            for name in view.CREDIT_FIELDS:
                if name in values:
                    people[name] = view.person_ids(values[name].value)
            person_names = view.names(conn, "person",
                                      [i for ids in people.values() for i in ids])
            return page(request, conn, "song.html", cur, rid=rid, song=song_line(conn, rid),
                        rows=rows, open_items=open_items, people=people,
                        person_names=person_names, not_a_song=rid in view.not_songs(conn, [rid]),
                        review=review,
                        grade=grade_stage.song_grade(conn, rid),
                        attribute_labels=ATTRIBUTE_LABELS, cause_labels=CAUSE_LABELS,
                        role_labels=ROLE_LABELS,
                        album_id=view.album_id(album_value.value) if album_value else None,
                        source_key=view.source_key_of(conn, rid))

    @app.post("/songs/{rid}/flag")
    async def flag(request: Request, rid: int):
        form = await request.form()
        fld = str(form.get("field", ""))
        with engine.begin() as conn:
            cur = who(request, conn)
            if cur is None:
                return to_login(request)
            if fld not in RECORDING_FIELDS or view.source_key_of(conn, rid) is None:
                return page(request, conn, "message.html", cur, 400,
                            message="Cannot flag that field.")
            item_id = queue.raise_item(conn, cur.id, rid, fld, str(form.get("note", "")))
        return RedirectResponse(f"/items/{item_id}?return_to=/songs/{rid}", 303)

    @app.get("/songs/{rid}/history/{fld}", response_class=HTMLResponse)
    def field_history(request: Request, rid: int, fld: str):
        with engine.connect() as conn:
            cur = who(request, conn)
            if cur is None:
                return to_login(request)
            if fld not in RECORDING_FIELDS:
                return page(request, conn, "message.html", cur, 404, message="No such field.")
            versions = view.history(conn, "recording", rid, fld, raw_columns.get(fld))
            return page(request, conn, "history.html", cur, rid=rid, song=song_line(conn, rid),
                        spec=RECORDING_FIELDS[fld], versions=versions)

    @app.get("/people/{pid}", response_class=HTMLResponse)
    def person_page(request: Request, pid: int):
        with engine.connect() as conn:
            cur = who(request, conn)
            if cur is None:
                return to_login(request)
            name = view.names(conn, "person", [pid]).get(pid)
            if name is None:
                return page(request, conn, "message.html", cur, 404, message="No such person.")
            kind = view.current_value(conn, "person", pid, "kind")
            songs = view.song_lines(conn, view.recordings_of_person(conn, pid, 100))
            return page(request, conn, "entity.html", cur, title=name, what="Person",
                        detail=people.KIND_LABELS.get(kind.value, kind.value) if kind else "",
                        songs=songs, filter_key="person", entity_id=pid,
                        confirmed=people.is_confirmed(conn, pid))

    @app.post("/people/{pid}/check")
    def check_person(request: Request, pid: int):
        """Check this person (design §13): the open person check, or a new one."""
        with engine.begin() as conn:
            cur = who(request, conn)
            if cur is None:
                return to_login(request)
            if view.names(conn, "person", [pid]).get(pid) is None:
                return page(request, conn, "message.html", cur, 404, message="No such person.")
            item_id = people.raise_check(conn, cur.id, pid)
        return RedirectResponse(f"/items/{item_id}?return_to=/people/{pid}", 303)

    @app.get("/albums/{aid}", response_class=HTMLResponse)
    def album_page(request: Request, aid: int):
        with engine.connect() as conn:
            cur = who(request, conn)
            if cur is None:
                return to_login(request)
            name = view.names(conn, "album", [aid]).get(aid)
            if name is None:
                return page(request, conn, "message.html", cur, 404, message="No such album.")
            kind = view.current_value(conn, "album", aid, "album_type")
            songs = view.song_lines(conn, view.recordings_of_album(conn, aid, 200))
            return page(request, conn, "entity.html", cur, title=name, what="Film / album",
                        detail=kind.value if kind else "", songs=songs, filter_key="album",
                        entity_id=aid)

    @app.get("/records/{record_id}", response_class=HTMLResponse)
    def record(request: Request, record_id: int):
        with engine.connect() as conn:
            cur = who(request, conn)
            if cur is None:
                return to_login(request)
            row = conn.execute(select(source_record).where(
                source_record.c.id == record_id)).one_or_none()
            if row is None:
                return page(request, conn, "message.html", cur, 404, message="No such record.")
            payload = dict(row.payload)
            payload.pop("raw_base64", None)
            return page(request, conn, "record.html", cur, row=row,
                        payload=json.dumps(payload, ensure_ascii=False, indent=2))

    return app


# -- form values ------------------------------------------------------------------------------

def prefill(conn: Connection, fld: str | None, value: Any) -> dict[str, str]:
    """Form fields filled from the current value, so "enter" starts from it."""
    spec = RECORDING_FIELDS.get(fld or "")
    if spec is None or value is None or view.is_absent(value):
        return {}
    if spec.kind is Kind.ALBUM:
        return {"album_name": view.display(conn, fld, value)}
    if spec.kind is Kind.CREDITS:
        ids = view.person_ids(value)
        known = view.names(conn, "person", ids)
        return {"people": "\n".join(known.get(i, "") for i in ids),
                "order_status": value.get("order_status", "unspecified")}
    if spec.kind is Kind.TAGS:
        return {"tags": [t for t in value if isinstance(t, str)]}
    return {"value": str(value)}


def _resolve(conn: Connection, entity_type: str, name: str, choice: str) -> int | str | None:
    """A chosen entity id, "new", or None when the curator still has to choose."""
    if choice == "new":
        return "new"
    if choice.isdigit():
        return int(choice)
    matches = view.name_candidates(conn, entity_type, name)
    exact = [m for m in matches if m.text.casefold() == name.casefold()]
    if len(exact) == 1:
        return exact[0].entity_id
    return None


def split_people(text: str) -> list[str]:
    """Names from the credits box: one per line, and lines split at commas."""
    names = []
    for line in text.splitlines():
        for part in line.split(","):
            part = " ".join(part.split())
            for joiner in ("and ", "& "):
                if part.lower().startswith(joiner) and "," in line:
                    part = part[len(joiner):].strip()
            if part:
                names.append(part)
    return names


def parse_value(conn: Connection, fld: str | None, form: dict[str, str]) -> Any:
    """The entered value of a field, from the item form. Raises NeedsChoice when an entered
    person or album name has to be matched by the curator."""
    spec = RECORDING_FIELDS.get(fld or "")
    if spec is None:
        raise DecisionError("This item has no field to enter.")
    raw = form.get("value", "")
    if spec.kind is Kind.YEAR:
        if not raw.strip().isdigit():
            raise DecisionError("A release year is a number such as 1964.")
        return int(raw.strip())
    if spec.kind is Kind.TAGS:
        return category_list.load().normalize(
            baseline.ticked_tags(form, "tag_") + [t for t in raw.split(",") if t.strip()])
    if spec.kind is Kind.CHOICE:
        return raw.strip()
    if spec.kind in (Kind.TEXT, Kind.LONG_TEXT):
        return raw
    if spec.kind is Kind.ALBUM:
        name = " ".join(form.get("album_name", "").split())
        if not name:
            raise DecisionError("Enter the film or album name.")
        chosen = _resolve(conn, "album", name, form.get("album_choice", ""))
        if chosen is None:
            raise NeedsChoice({"album": {"name": name,
                                         "candidates": view.name_candidates(conn, "album",
                                                                            name)}})
        if chosen == "new":
            return NewAlbum(name, form.get("album_type", ""))
        return chosen
    # Credits: one name per line, in order. A line with commas ("A, B, and C") is split into
    # its names; "&" and "and" alone never split, because duos such as "Simon & Diamond" are
    # credited as one name.
    lines = split_people(form.get("people", ""))
    people: list[int | NewPerson] = []
    pending: dict[str, Any] = {}
    for i, name in enumerate(lines):
        chosen = _resolve(conn, "person", name, form.get(f"choice_{i}", ""))
        if chosen is None:
            pending[str(i)] = {"name": name,
                               "candidates": view.name_candidates(conn, "person", name)}
        elif chosen == "new":
            people.append(NewPerson(name, form.get(f"kind_{i}", "individual")))
        else:
            people.append(chosen)
    if pending:
        raise NeedsChoice({"people": pending})
    return Credits(people, form.get("order_status", "unspecified"))
