"""Name links (design §11.7; slice 15; product owner, 2026-12-29).

A baseline label holds names as text (spec FR-60). When the publish cannot link a typed name
to the person or film the source credited (it was *matched by name*, or is *not linked*), a
reviewer decides: the same as a catalog person or album, a new one, or that they cannot tell.

- Items are kind `name_link`, band 5, one per song, field and name. A reviewer opens them
  with their own Start button; they never come before song or baseline work.
- The outcome goes in `name_link` (append-only) with the decision's evidence. The catalog's
  credit values are not changed; the publish uses the link before any automatic match.
- A new person or album is created through the entity-creation step (design §11.2), with the
  same decision, and counts as confirmed.
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Connection, func, insert, select, update

from verimu.catalog.model.tables import (
    album,
    baseline_label,
    baseline_member,
    decision,
    name_link,
    person,
    review_item,
)
from verimu.catalog.normalize import comparison_key as make_key
from verimu.catalog.publish.build import ROLES, Song
from verimu.catalog.registry.parameters import current_parameter_set
from verimu.catalog.review import timelog, view
from verimu.catalog.review.decisions import DecisionError, Evidence, _new_entity
from verimu.catalog.review.fields import ALBUM_TYPES, PERSON_KINDS

KIND = "name_link"
BAND = 5
STEPS = ("by_name", "unlinked")
"""The publish's link steps that need a reviewer: one catalog person shares the name, or
none or several do."""
ROLE_FIELD = {role: label_field for _, label_field, role in ROLES}
"""Published role -> the label field it comes from."""
FIELD_LABELS = {"singers": "Singer", "music_director": "Music director",
                "lyricist": "Lyricist", "actors": "Actor (on screen)", "album": "Film or album"}
ROLE_WORDS = {"singers": "singer", "music_director": "music director", "lyricist": "lyricist",
              "actors": "actor", "album": "film or album"}
"""The attribute in a sentence: "entered as the actor of this song" (product owner,
2026-12-30: the screen names the song attribute whose value is being linked)."""
ROLE_PHRASES = {"singers": "a singer", "music_director": "a music director",
                "lyricist": "a lyricist", "actors": "an actor", "album": "the film or album"}
CATALOG_FIELD = {"singers": "singers", "music_director": "music_director",
                 "lyricist": "lyricist", "actors": "on_screen_performers"}
ALBUM_TYPE_LABELS = {"film_soundtrack": "Film soundtrack", "non_film_album": "Non-film album",
                     "single": "Single"}
SAMPLE_SONGS = 3


@dataclass(frozen=True)
class Pending:
    recording_id: int
    field: str
    name: str
    key: str
    step: str
    matched_id: int | None


def pending(songs: dict[int, Song]) -> list[Pending]:
    """Typed names the publish could not link to the credited person or film, in song,
    field and position order."""
    out = []
    for rid, s in sorted(songs.items()):
        refs = [(ROLE_FIELD[role], r) for role, _, r in s.credits]
        if s.film is not None:
            refs.append(("album", s.film))
        for fld, r in refs:
            if r.step in STEPS:
                out.append(Pending(rid, fld, r.name, r.key, r.step, r.catalog_id))
    return out


def _target(p: Pending) -> dict[str, Any]:
    return {"entity_type": "recording", "entity_id": p.recording_id, "field": p.field,
            "name": p.name, "key": p.key}


def create_items(conn: Connection, run_id: int | None, items: list[Pending]) -> int:
    """One item per song, field and name that has none yet, open or done (rule 10)."""
    have = {(int(t["entity_id"]), t["field"], t["key"]) for (t,) in conn.execute(
        select(review_item.c.target).where(review_item.c.kind == KIND))}
    segments = dict(conn.execute(select(baseline_member.c.recording_id,
                                        baseline_member.c.segment)).all())
    new = [p for p in dict.fromkeys(items)
           if (p.recording_id, p.field, p.key) not in have]
    if new:
        conn.execute(insert(review_item), [{
            "kind": KIND, "band": BAND, "target": _target(p) | {"step": p.step},
            "is_core": False, "records_affected": 1, "segment": segments.get(p.recording_id),
            "created_by_run": run_id, "state": "open"} for p in new])
    return len(new)


def new_items(conn: Connection, items: list[Pending]) -> list[Pending]:
    have = {(int(t["entity_id"]), t["field"], t["key"]) for (t,) in conn.execute(
        select(review_item.c.target).where(review_item.c.kind == KIND))}
    return [p for p in dict.fromkeys(items) if (p.recording_id, p.field, p.key) not in have]


# The item screen ---------------------------------------------------------------------------

@dataclass
class Candidate:
    entity_id: int
    name: str
    same_key: bool
    """Its name folds to the same comparison key as the typed name."""
    songs: int
    sample: list[view.SongLine]
    years: str
    album_type: str = ""
    in_role: int | None = None
    """Songs that credit this person in the attribute being linked (None for an album)."""
    roles: list[tuple[str, str, int]] = field(default_factory=list)
    """Every attribute that credits this person: (label field, label, songs), most songs
    first (product owner, 2026-12-30: two people with one name may have different roles)."""


def _entity(fld: str) -> tuple[str, Any]:
    return ("album", album) if fld == "album" else ("person", person)


def candidates(conn: Connection, fld: str, name: str, limit: int = 8) -> list[Candidate]:
    """Catalog people (or albums) the typed name may be: those with the same comparison key
    first, then similar spellings (view.name_candidates)."""
    entity_type, _ = _entity(fld)
    key = make_key(name)
    hits = view.name_candidates(conn, entity_type, name, limit)
    ids = list(dict.fromkeys(h.entity_id for h in hits))
    names = view.names(conn, entity_type, ids)
    out = []
    for i in ids:
        recs = (view.recordings_of_album(conn, i, 1000) if entity_type == "album"
                else view.recordings_of_person(conn, i, 1000))
        lines = view.song_lines(conn, recs[:SAMPLE_SONGS])
        years = sorted(int(y) for y in (s.year for s in view.song_lines(conn, recs[:200]))
                       if str(y).isdigit())
        kind = ""
        if entity_type == "album":
            t = view.current_value(conn, "album", i, "album_type")
            kind = ALBUM_TYPE_LABELS.get(t.value, "") if t is not None else ""
        in_role = None
        roles: list[tuple[str, str, int]] = []
        if entity_type == "person":
            for label_field, catalog_field in CATALOG_FIELD.items():
                n = len(view.recordings_with(
                    conn, "field = :f AND value @> jsonb_build_object('persons', "
                    "jsonb_build_array(:p))", {"f": catalog_field, "p": i}, 1000))
                if n:
                    roles.append((label_field, FIELD_LABELS[label_field], n))
                if label_field == fld:
                    in_role = n
            roles.sort(key=lambda r: (r[0] != fld, -r[2]))
        shown = str(names.get(i, ""))
        out.append(Candidate(i, shown, make_key(shown) == key, len(recs), lines,
                             (f"{years[0]}" if years[0] == years[-1]
                              else f"{years[0]} to {years[-1]}") if years else "",
                             kind, in_role, roles))
    out.sort(key=lambda c: (not c.same_key, -(c.in_role or 0), -c.songs, c.name))
    return out


def entered(conn: Connection, rid: int) -> dict[str, list[str]]:
    """The names a curator entered for each linkable attribute of the song (its baseline
    labels): field -> names in order."""
    out: dict[str, list[str]] = {}
    for fld, value in conn.execute(
            select(baseline_label.c.field, baseline_label.c.value)
            .where(baseline_label.c.recording_id == rid,
                   baseline_label.c.field.in_(list(FIELD_LABELS)))
            .order_by(baseline_label.c.id)):
        if isinstance(value, dict):
            names = value.get("names") or ([value["text"]] if value.get("text") else [])
            out[fld] = [str(n) for n in names if str(n).strip()]
    return out


# The decision ------------------------------------------------------------------------------

def decide(conn: Connection, item_id: int, curator_id: int, form: dict[str, str],
           timer_id: int | None = None) -> int:
    """Record one name link. `choice` is `same:<id>`, `new` or `unknown`. Raises
    DecisionError, writing nothing."""
    item = conn.execute(select(review_item).where(review_item.c.id == item_id)
                        .with_for_update()).one_or_none()
    if item is None or item.kind != KIND:
        raise DecisionError("No such name link.")
    if item.state != "open":
        raise DecisionError("This item has already been decided.")
    t = item.target
    fld = t["field"]
    entity_type, table = _entity(fld)
    choice = (form.get("choice") or "").strip()
    evidence = Evidence(form.get("evidence_kind") or "none", form.get("citation", ""),
                        form.get("citation_url", ""), form.get("justification", ""))
    if choice == "unknown":
        action = "unknown"
        if not (evidence.citation.strip() or evidence.justification.strip()):
            evidence = Evidence("none")
    elif choice == "new":
        action = "enter"
    elif choice.startswith("same:") and choice[5:].isdigit():
        action = "accept"
        chosen = int(choice[5:])
        if conn.execute(select(table.c.id).where(table.c.id == chosen)).first() is None:
            raise DecisionError(f"That {entity_type} does not exist.")
    else:
        raise DecisionError(f"Choose the catalog {entity_type} it is, a new one, or "
                            "can't tell.")
    evidence.check(action)
    new_name = " ".join((form.get("new_name") or t["name"]).split())
    attrs: dict[str, str] = {}
    if choice == "new":
        if entity_type == "album":
            kind = form.get("album_type", "")
            if kind not in ALBUM_TYPES:
                raise DecisionError("Choose the album type: film soundtrack, non-film album "
                                    "or single.")
            attrs = {"album_type": kind}
        else:
            kind = form.get("person_kind", "individual")
            if kind not in PERSON_KINDS:
                raise DecisionError("A person is an individual or a group.")
            attrs = {"kind": kind}

    seconds, capped = 0, False
    if timer_id is not None:
        timed = timelog.beat(conn, timer_id, curator_id)
        if timed is not None:
            seconds, capped = timed
    _, params = current_parameter_set(conn)
    decision_id = conn.execute(insert(decision).values(
        review_item_id=item_id, curator_id=curator_id, action=action,
        evidence_kind=evidence.kind, citation=evidence.citation.strip() or None,
        citation_url=evidence.citation_url.strip() or None,
        justification=evidence.justification.strip() or None, seconds_spent=seconds,
        seconds_capped=capped, single_reviewer=not params.get("second_review_enabled", False),
    ).returning(decision.c.id)).scalar_one()
    if timer_id is not None:
        timelog.attach(conn, timer_id, decision_id)

    entity_id: int | None = None
    if choice == "new":
        entity_id = _new_entity(conn, decision_id, table, entity_type, new_name, attrs)
    elif action == "accept":
        entity_id = chosen
    conn.execute(insert(name_link).values(
        review_item_id=item_id, recording_id=int(t["entity_id"]), field=fld, name=t["name"],
        name_key=t["key"], outcome={"accept": "same", "enter": "new"}.get(action, "unknown"),
        person_id=entity_id if entity_type == "person" else None,
        album_id=entity_id if entity_type == "album" else None, decision_id=decision_id))
    conn.execute(update(review_item).where(review_item.c.id == item_id)
                 .values(state="done", closed_at=func.now()))
    return decision_id
