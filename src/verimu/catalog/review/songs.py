"""Song review (design §11.1, §11.2; spec FR-41, FR-43; slice 10b; product owner, 2026-12-23,
2026-12-30 and 2027-01-01).

One band-1 item per focus song that is not golden and has something left to ask. The curator
settles all its open attributes on one screen, with one citation able to support several.
Every answer is a curator decision on the catalog value, so it takes effect at once.

- **What is asked.** An attribute that is not settled, unless a curator already decided it
  (verified, absent or unknown): it is not asked again (decision of 2026-12-30). Title and
  lyrics have a form per script: the attribute is asked while a form has a value nobody
  decided, or while no form is decided at all. So a song whose only open attributes are
  unknowns the curator chose gets no item (product owner, 2027-01-01, question 1).
- **Not while in the baseline.** A song with an open baseline item gets no song review: its
  baseline answers come first and are applied to the catalog (slice 16), so nothing is asked
  twice.
- The nightly stage `songs queue` creates the items, refreshes what they ask and closes, as
  *superseded*, those whose song became golden, left the focus set or has nothing to ask. A
  rerun creates nothing (rule 10).
- **Order** (design §11.1, `queue.py`): by the song's current priority score, with about P-13
  of picks from the long tail.
- **One decision per answered row**, with the shared evidence or the row's own. The logged
  time is split evenly over them (AC-12). The song is regraded once, at the end, in the same
  transaction (design §13).
- Credits and the film are resolved to catalog people and albums, or created with the
  decision (design §11.2). No typed names are left to link later.
"""

import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Connection, func, insert, select, text, update

from verimu.catalog.grade import rules
from verimu.catalog.grade import stage as grade_stage
from verimu.catalog.model.tables import album, curator, decision, person, review_item
from verimu.catalog.normalize import categories as category_list
from verimu.catalog.normalize import comparison_key as make_key
from verimu.catalog.review import baseline, timelog, view
from verimu.catalog.review.decisions import (
    DecisionError,
    Evidence,
    NewAlbum,
    NewPerson,
    _exists,
    _insert_value,
    _new_entity,
    _script,
    copy_sources,
    insert_decision,
    timed,
)
from verimu.catalog.review.fields import ALBUM_TYPES, PERSON_KINDS, YEAR_RANGE

KIND = "song_review"
BAND = 1
LABELS = {"title": "Title", "album": "Film / album", "release_year": "Release year",
          "singers": "Singers", "music_director": "Music director", "lyricist": "Lyricist",
          "actors": "Actors", "categories": "Categories", "lyrics": "Lyrics"}
ROW_ORDER = ("title", "album", "release_year", "singers", "music_director", "lyricist",
             "actors", "categories", "lyrics")
"""The screen's order: the song's identity first, as on the baseline screen."""
KINDS = {"title": "title", "album": "album", "release_year": "year", "singers": "names",
         "music_director": "names", "lyricist": "names", "actors": "names",
         "categories": "tags", "lyrics": "lyrics"}
SCRIPT_LABELS = {"title_roman": "Roman", "title_devanagari": "Devanagari",
                 "lyrics_roman": "Roman", "lyrics_devanagari": "Devanagari"}
ACTIONS = {"confirm": "accept", "correct": "enter", "absent": "enter", "unknown": "unknown"}
CAUSES = {"unchecked": "not checked yet", "missing": "missing", "disputed": "disputed",
          "not_audited": "not audited yet", "failed_check": "failed a check",
          "unknown": "unknown"}


# What is asked -----------------------------------------------------------------------------

@dataclass(frozen=True)
class Form:
    """One catalog field's current value, as the queue needs it."""
    present: bool
    """It has a value (absent counts as one)."""
    decided: bool
    """A curator decision wrote it."""


def asks_of(unsettled: set[str], forms: dict[str, Form]) -> list[str]:
    """The attributes to ask, in P-01 order: not settled, and not already decided by a
    curator. An attribute with a form nobody decided that has a value is asked, and so is one
    with no decided form at all."""
    out = []
    for attr, flds in rules.ATTRIBUTES.items():
        if attr not in unsettled:
            continue
        states = [forms[f] for f in flds if f in forms]
        open_value = any(s.present and not s.decided for s in states)
        if open_value or not any(s.decided for s in states):
            out.append(attr)
    return out


def load_forms(conn: Connection, ids: list[int]) -> dict[int, dict[str, Form]]:
    out: dict[int, dict[str, Form]] = {}
    if not ids:
        return out
    for r in conn.execute(text(
            "SELECT entity_id, field, decision_id IS NOT NULL AS decided, "
            "value IS NOT NULL AND jsonb_typeof(value) <> 'null' AS present "
            "FROM field_value_current WHERE entity_type = 'recording' "
            "AND field = ANY(:fields) AND entity_id = ANY(:ids)"),
            {"fields": list(rules.FIELDS), "ids": ids}):
        out.setdefault(r.entity_id, {})[r.field] = Form(bool(r.present), bool(r.decided))
    return out


def in_baseline(conn: Connection) -> set[int]:
    """Songs with an open baseline item."""
    return {int(r) for r in conn.execute(select(review_item.c.target["entity_id"].astext).where(
        review_item.c.kind == "baseline", review_item.c.state == "open")).scalars()}


@dataclass(frozen=True)
class Need:
    recording_id: int
    asks: tuple[str, ...]
    segment: str | None


@dataclass
class Found:
    needs: dict[int, Need] = field(default_factory=dict)
    left_out: int = 0
    """Focus songs, not golden, whose open attributes a curator already decided (unknowns)."""
    in_baseline: int = 0
    """Focus songs with something to ask that wait for their baseline item."""


def find(conn: Connection) -> Found:
    """Every focus song that is not golden and has something to ask, from the latest grades."""
    focus = sorted(grade_stage.focus_ids(conn))
    grades = grade_stage.latest_grades(conn, focus)
    candidates = {rid: {a["attribute"] for a in (g.reasons or {}).get("attributes", [])}
                  for rid, g in grades.items() if g.grade == rules.NOT_GOLDEN}
    candidates = {rid: attrs for rid, attrs in candidates.items() if attrs}
    forms = load_forms(conn, sorted(candidates))
    segment = {rid: s for rid, (_, _, s) in grade_stage.load_popularity(conn).items()}
    waiting = in_baseline(conn)
    out = Found()
    for rid in sorted(candidates):
        asks = asks_of(candidates[rid], forms.get(rid, {}))
        if not asks:
            out.left_out += 1
        elif rid in waiting:
            out.in_baseline += 1
        else:
            out.needs[rid] = Need(rid, tuple(asks), segment.get(rid))
    return out


def _target(n: Need) -> dict[str, Any]:
    return {"entity_type": "recording", "entity_id": n.recording_id, "asks": list(n.asks)}


@dataclass
class ItemPlan:
    new: list[Need] = field(default_factory=list)
    refresh: list[tuple[int, Need]] = field(default_factory=list)
    superseded: list[int] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.new or self.refresh or self.superseded)


def plan_items(conn: Connection, found: dict[int, Need]) -> ItemPlan:
    """What syncing the song reviews with `found` would write: a new item for a song with no
    open one, a refresh when what it asks or its segment changed, and *superseded* for an open
    item whose song no longer needs one."""
    p = ItemPlan()
    have: set[int] = set()
    for it in conn.execute(select(review_item).where(review_item.c.kind == KIND,
                                                     review_item.c.state == "open")
                           .order_by(review_item.c.id)):
        rid = int(it.target["entity_id"])
        need = found.get(rid)
        if need is None or rid in have:
            p.superseded.append(it.id)
            continue
        have.add(rid)
        if (it.target.get("asks"), it.segment) != (list(need.asks), need.segment):
            p.refresh.append((it.id, need))
    p.new = [n for rid, n in sorted(found.items()) if rid not in have]
    return p


def write_items(conn: Connection, p: ItemPlan, run_id: int | None) -> None:
    if p.new:
        conn.execute(insert(review_item), [{
            "kind": KIND, "band": BAND, "target": _target(n), "is_core": False,
            "records_affected": 1, "segment": n.segment, "created_by_run": run_id,
            "state": "open"} for n in p.new])
    for item_id, n in p.refresh:
        conn.execute(update(review_item).where(review_item.c.id == item_id).values(
            target=_target(n), segment=n.segment))
    if p.superseded:
        conn.execute(update(review_item).where(review_item.c.id.in_(p.superseded))
                     .values(state="superseded", closed_at=func.now()))


def left_out_count(conn: Connection) -> int:
    """For the home page: focus songs, not golden, with open attributes but no song review
    and no open baseline item. After the nightly queue these are the songs whose open
    attributes a curator marked unknown (product owner, 2027-01-01)."""
    return conn.execute(text(
        "WITH f AS (SELECT recording_id FROM focus_member WHERE focus_set_id = "
        "(SELECT id FROM focus_set ORDER BY version DESC LIMIT 1)), "
        "g AS (SELECT DISTINCT ON (recording_id) recording_id, grade, reasons FROM grade "
        "WHERE recording_id IN (SELECT recording_id FROM f) ORDER BY recording_id, id DESC), "
        "o AS (SELECT (target ->> 'entity_id')::bigint AS rid FROM review_item "
        "WHERE state = 'open' AND kind IN ('song_review', 'baseline')) "
        "SELECT count(*) FROM g WHERE grade = 'not_golden' "
        "AND jsonb_array_length(coalesce(reasons -> 'attributes', '[]')) > 0 "
        "AND recording_id NOT IN (SELECT rid FROM o WHERE rid IS NOT NULL)")).scalar_one()


# The screen --------------------------------------------------------------------------------

@dataclass
class Shown:
    """One catalog field of the song, as the screen shows it."""
    field: str
    label: str
    """The script, for title and lyrics; else empty."""
    value: Any
    text: str
    status: str | None
    present: bool
    decided: bool
    absent: bool
    sources: list[str]
    by: str
    """Who decided it, when, and on what evidence; empty if no curator did."""


@dataclass
class PersonShown:
    person_id: int
    name: str
    confirmed: bool
    check_id: int | None
    """The person's open person check, if any."""


@dataclass
class Row:
    key: str
    """The form's name for this row: the attribute, or a lyrics field when each script gets
    its own row."""
    attribute: str
    label: str
    kind: str
    """title, album, year, names, tags or lyrics."""
    state: str
    """ask, settled (verified or absent) or decided (a curator marked it unknown)."""
    shown: list[Shown]
    open_fields: list[str]
    """Fields this row's answer writes: forms no curator decided."""
    present_fields: list[str]
    """Of those, forms with a value to confirm."""
    people: list[PersonShown] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    """Prefill: names (credits), tags (categories), or the album name."""
    cause: str = ""

    @property
    def can_confirm(self) -> bool:
        return bool(self.present_fields) and not any(
            s.absent for s in self.shown if s.field in self.present_fields)

    @property
    def can_absent(self) -> bool:
        return self.attribute != "title"

    def prefill(self, fld: str) -> str:
        for s in self.shown:
            if s.field == fld and s.present and not s.absent:
                return s.text
        return ""


@dataclass
class Screen:
    recording_id: int
    song: view.SongLine
    first_line: str
    rows: list[Row]
    why: str
    segment: str | None
    score: Any
    decade: str

    @property
    def asked(self) -> list[Row]:
        return [r for r in self.rows if r.state == "ask"]


def _by(conn: Connection, decision_ids: list[int]) -> dict[int, str]:
    if not decision_ids:
        return {}
    rows = conn.execute(select(decision, curator.c.name.label("curator")).join(
        curator, curator.c.id == decision.c.curator_id).where(decision.c.id.in_(decision_ids)))
    out = {}
    for d in rows:
        cite = d.citation or d.justification or ""
        out[d.id] = (f"by {d.curator}, {d.created_at.strftime('%Y-%m-%d')}"
                     + (f" · “{cite[:60]}”" if cite else ""))
    return out


def _why(conn: Connection, reasons: dict[str, Any]) -> str:
    """"Not golden because …", from the song's latest grade reasons."""
    causes: dict[str, str] = {}
    for a in reasons.get("attributes", []):
        causes.setdefault(a["attribute"], a["cause"])
    counted = Counter(causes.values())
    parts = [f"{n} attribute{'' if n == 1 else 's'} {CAUSES.get(c, c)}"
             for c, n in sorted(counted.items(), key=lambda kv: (-kv[1], kv[0]))]
    pids = list(dict.fromkeys(int(p["person_id"]) for p in reasons.get("people", [])))
    if pids:
        known = view.names(conn, "person", pids)
        names = ", ".join(str(known.get(p, p)) for p in pids[:6]) + (
            ", …" if len(pids) > 6 else "")
        parts_people = f"{len(pids)} {'person' if len(pids) == 1 else 'people'} to check ({names})"
    else:
        parts_people = ""
    return "; ".join(x for x in (", ".join(parts), parts_people) if x)


def screen(conn: Connection, rid: int) -> Screen:
    values = view.current_values(conn, "recording", rid)
    g = grade_stage.song_grade(conn, rid)
    reasons = (g.reasons if g is not None else None) or {}
    unsettled = {a["attribute"] for a in reasons.get("attributes", [])}
    cause = {}
    for a in reasons.get("attributes", []):
        cause.setdefault(a["attribute"], a["cause"])
    forms = {f: Form(v.value is not None, v.decision_id is not None) for f, v in values.items()
             if f in rules.FIELDS}
    asks = set(asks_of(unsettled, forms))
    by = _by(conn, sorted({v.decision_id for f, v in values.items()
                           if f in rules.FIELDS and v.decision_id is not None}))
    confirmed = grade_stage.confirmed_people(conn)

    def shown(fld: str) -> Shown:
        v = values.get(fld)
        if v is None:
            return Shown(fld, SCRIPT_LABELS.get(fld, ""), None, "", None, False, False, False,
                         [], "")
        absent = view.is_absent(v.value)
        srcs = list(dict.fromkeys(s.source for s in view.sources_of(conn, v.id)))
        txt = v.value.strip() if isinstance(v.value, str) else (
            "" if v.value is None or absent else view.display(conn, fld, v.value))
        return Shown(fld, SCRIPT_LABELS.get(fld, ""), v.value, txt, v.status,
                     v.value is not None, v.decision_id is not None, absent, srcs,
                     by.get(v.decision_id, ""))

    rows: list[Row] = []
    for attr in ROW_ORDER:
        flds = rules.ATTRIBUTES[attr]
        items = [shown(f) for f in flds]
        state = "ask" if attr in asks else ("decided" if attr in unsettled else "settled")
        open_fields = [s.field for s in items if not s.decided]
        present_fields = [s.field for s in items if not s.decided and s.present]
        kind = KINDS[attr]
        if kind == "lyrics" and state == "ask" and len(present_fields) == 2:
            for s in items:  # both scripts have text nobody decided: a row each
                rows.append(Row(s.field, attr, f"Lyrics ({s.label})", kind, state, [s],
                                [s.field], [s.field], cause=cause.get(attr, "")))
            continue
        row = Row(attr, attr, LABELS[attr], kind, state, items, open_fields, present_fields,
                  cause=cause.get(attr, ""))
        v = values.get(flds[0])
        if kind == "names" and v is not None:
            ids = view.person_ids(v.value)
            known = view.names(conn, "person", ids)
            checks = _open_checks(conn, ids)
            row.people = [PersonShown(p, str(known.get(p, p)), p in confirmed, checks.get(p))
                          for p in ids]
            row.names = [pp.name for pp in row.people]
        elif kind == "tags" and v is not None and isinstance(v.value, list):
            row.names = [t for t in v.value if isinstance(t, str)]
        elif kind == "album" and v is not None and view.album_id(v.value) is not None:
            row.names = [items[0].text]
        rows.append(row)

    pr = g.priority if g is not None else None
    segment = conn.execute(text(
        "SELECT segment, decade FROM popularity WHERE recording_id = :r "
        "ORDER BY run_id DESC LIMIT 1"), {"r": rid}).first()
    return Screen(rid, view.song_lines(conn, [rid])[0], baseline.first_lyric_line(conn, rid),
                  rows, _why(conn, reasons), segment.segment if segment else None,
                  pr.score if pr is not None else None, segment.decade if segment else "")


def _open_checks(conn: Connection, pids: list[int]) -> dict[int, int]:
    if not pids:
        return {}
    rows = conn.execute(select(review_item.c.id, review_item.c.target["entity_id"].astext)
                        .where(review_item.c.kind == "person_check",
                               review_item.c.state == "open",
                               review_item.c.target["entity_id"].astext.in_(
                                   [str(p) for p in pids])))
    return {int(pid): item_id for item_id, pid in rows}


# The decision ------------------------------------------------------------------------------

class NeedsChoice(Exception):
    """A typed name matches no single person or album: the curator chooses. `choices` maps a
    row key to {"people": {i: {...}}} or {"album": {...}}."""

    def __init__(self, choices: dict[str, Any]):
        super().__init__("Some names match more than one entry, or none: choose below.")
        self.choices = choices


@dataclass
class Write:
    field: str
    value: Any
    status: str
    copy_from: int | None = None
    """The current value's id, when the written value is the current one (keeps sources)."""


@dataclass
class Answer:
    row: Row
    action: str
    """The decision's action: accept, enter, reject or unknown."""
    evidence: Evidence
    writes: list[Write]
    new_people: dict[int, NewPerson] = field(default_factory=dict)
    """Index in the credits -> a person to create."""
    people: list[int | NewPerson] = field(default_factory=list)
    new_album: NewAlbum | None = None


def _evidence(form: dict[str, str], row: Row) -> Evidence:
    own = form.get(f"citation_{row.key}", "").strip()
    if own:
        return (Evidence("assertion", justification=own) if row.kind == "tags"
                else Evidence("citation", own))
    return Evidence(form.get("evidence_kind") or "citation", form.get("citation", ""),
                    form.get("citation_url", ""), form.get("justification", ""))


def _resolve(conn: Connection, entity_type: str, name: str, choice: str,
             current: list[tuple[int, str]]) -> int | str | None:
    """A chosen id, "new", or None when the curator still has to choose. A name with the
    comparison key of someone already credited is that entry; else one exact match, or one
    entry with the same comparison key."""
    if choice == "new":
        return "new"
    if choice.isdigit():
        return int(choice)
    key = make_key(name)
    same = [i for i, n in current if key and make_key(n) == key]
    if len(same) == 1:
        return same[0]
    hits = view.name_candidates(conn, entity_type, name)
    exact = [h for h in hits if h.text.casefold() == name.casefold()]
    if len(exact) == 1:
        return exact[0].entity_id
    keyed = [h for h in hits if key and make_key(h.text) == key]
    if len(keyed) == 1:
        return keyed[0].entity_id
    return None


def _current(conn: Connection, rid: int, fld: str):
    return view.current_value(conn, "recording", rid, fld)


def _same_or_new(cur, value: Any) -> Write:
    """A verified write of `value`; it keeps the current value's sources when it says the
    same thing (AC-06)."""
    old = cur.value if cur is not None else None
    if isinstance(old, str) and isinstance(value, str):
        same = " ".join(old.split()) == value
    else:
        same = old == value
    return Write("", old if same else value, "verified", cur.id if same else None)


def _parse_row(conn: Connection, rid: int, row: Row, action: str, form: dict[str, str],
               choices: dict[str, Any]) -> Answer:
    label = row.label
    if action == "unknown":
        return Answer(row, "unknown", Evidence("none"),
                      [Write(f, None, "unknown") for f in row.open_fields])
    if action == "absent" and not row.can_absent:
        raise DecisionError(f"{label}: every song has a title; it cannot be absent.")
    if action == "confirm" and not row.can_confirm:
        raise DecisionError(f"{label}: there is no value to confirm; correct it, or mark it "
                            "absent or unknown.")
    evidence = _evidence(form, row)
    if not (evidence.citation.strip() or evidence.justification.strip()):
        raise DecisionError(f"{label}: Confirm, Correct and Absent need evidence: a citation "
                            "or your answer to “How do you know?”. Unknown needs none.")
    try:
        evidence.check(ACTIONS[action])
    except DecisionError as e:
        raise DecisionError(f"{label}: {e}") from None
    if action == "absent":
        return Answer(row, "enter", evidence,
                      [Write(f, {"absent": True}, "verified") for f in row.open_fields])
    if action == "confirm":
        writes = []
        for f in row.present_fields:
            cur = _current(conn, rid, f)
            writes.append(Write(f, cur.value, "verified", cur.id))
        return Answer(row, "accept", evidence, writes)

    # Correct.
    k = row.key
    if row.kind == "title":
        writes = []
        for f in rules.ATTRIBUTES["title"]:
            typed = " ".join(form.get(f"value_{f}", "").split())
            if not typed:
                continue
            script = _script(typed)
            want = f.removeprefix("title_")
            if script != want:
                raise DecisionError(f"{label}: type the {SCRIPT_LABELS[f]} title in "
                                    f"{SCRIPT_LABELS[f]} letters.")
            w = _same_or_new(_current(conn, rid, f), typed)
            w.field = f
            writes.append(w)
        if not writes:
            raise DecisionError(f"{label}: type the title in either script, or mark it "
                                "unknown.")
        return Answer(row, "enter", evidence, writes)
    if row.kind == "year":
        t = form.get(f"value_{k}", "").strip()
        if not t.isdigit() or not YEAR_RANGE[0] <= int(t) <= YEAR_RANGE[1]:
            raise DecisionError(f"{label}: a year is a number such as 1964.")
        w = _same_or_new(_current(conn, rid, "release_year"), int(t))
        w.field = "release_year"
        return Answer(row, "enter", evidence, [w])
    if row.kind == "tags":
        tags = category_list.load().normalize(
            baseline.ticked_tags(form, f"tag_{k}_") + baseline.split_tags(
                form.get(f"value_{k}", "")))
        if not tags:
            raise DecisionError(f"{label}: tick or type at least one category, or mark them "
                                "absent or unknown.")
        cur = _current(conn, rid, "categories")
        same = cur is not None and isinstance(cur.value, list) and sorted(
            category_list.load().normalize(cur.value)) == sorted(tags)
        return Answer(row, "enter", evidence,
                      [Write("categories", cur.value if same else tags, "verified",
                             cur.id if same else None)])
    if row.kind == "album":
        name = " ".join(form.get(f"value_{k}", "").split())
        if not name:
            raise DecisionError(f"{label}: type the film or album name, or mark it absent or "
                                "unknown.")
        cur = _current(conn, rid, "album")
        cur_id = view.album_id(cur.value) if cur is not None else None
        current = [(cur_id, view.names(conn, "album", [cur_id]).get(cur_id, ""))] \
            if cur_id is not None else []
        chosen = _resolve(conn, "album", name, form.get(f"choice_{k}", ""), current)
        if chosen is None:
            choices[k] = {"album": {"name": name,
                                    "candidates": view.name_candidates(conn, "album", name)}}
            return Answer(row, "enter", evidence, [])
        if chosen == "new":
            album_type = form.get(f"album_type_{k}", "")
            if album_type not in ALBUM_TYPES:
                raise DecisionError(f"{label}: choose the new album's type.")
            return Answer(row, "enter", evidence, [Write("album", None, "verified")],
                          new_album=NewAlbum(name, album_type))
        if not _exists(conn, album, chosen):
            raise DecisionError(f"{label}: that album does not exist.")
        value = {"album_id": chosen}
        return Answer(row, "enter", evidence,
                      [Write("album", cur.value if chosen == cur_id else value, "verified",
                             cur.id if chosen == cur_id else None)])
    if row.kind == "names":
        fld = rules.ATTRIBUTES[row.attribute][0]
        names = baseline.split_names(form.get(f"value_{k}", ""))
        if not names:
            raise DecisionError(f"{label}: enter at least one name, or mark it absent or "
                                "unknown.")
        current = [(p.person_id, p.name) for p in row.people]
        people: list[int | NewPerson] = []
        pending: dict[str, Any] = {}
        for i, name in enumerate(names):
            chosen = _resolve(conn, "person", name, form.get(f"choice_{k}_{i}", ""), current)
            if chosen is None:
                pending[str(i)] = {"name": name, "candidates": view.name_candidates(
                    conn, "person", name)}
            elif chosen == "new":
                kind = form.get(f"kind_{k}_{i}", "individual")
                if kind not in PERSON_KINDS:
                    raise DecisionError(f"{label}: a person is one person or a group.")
                people.append(NewPerson(name, kind))
            else:
                if not _exists(conn, person, chosen):
                    raise DecisionError(f"{label}: person {chosen} does not exist.")
                people.append(chosen)
        if pending:
            choices[k] = {"people": pending}
        return Answer(row, "enter", evidence, [Write(fld, None, "verified")], people=people)

    # Lyrics marked wrong: the shown texts are not settled; pasted text is stored in the
    # field of its script.
    pasted = form.get(f"value_{k}", "").strip()
    problem = form.get(f"problem_{k}", "")
    if row.present_fields and problem not in baseline.LYRICS_PROBLEMS:
        raise DecisionError(f"{label}: choose what is wrong (wrong song, incomplete, or "
                            "garbled or wrong words).")
    if not row.present_fields and not pasted:
        raise DecisionError(f"{label}: paste the lyrics, or mark them absent or unknown.")
    writes = []
    target = None
    if pasted:
        script = _script(pasted)
        target = f"lyrics_{script}" if script in ("roman", "devanagari") else None
        if target not in row.open_fields:
            scripts = " or ".join(SCRIPT_LABELS[f] for f in row.open_fields)
            raise DecisionError(f"{label}: paste {scripts} lyrics here.")
        writes.append(Write(target, pasted, "verified"))
    writes += [Write(f, None, "unknown") for f in row.present_fields if f != target]
    if problem in baseline.LYRICS_PROBLEMS:
        note = f"Lyrics problem: {baseline.LYRICS_PROBLEMS[problem].lower()}."
        evidence = Evidence(evidence.kind, evidence.citation, evidence.citation_url,
                            " ".join(x for x in (evidence.justification.strip(), note) if x))
    return Answer(row, "enter" if pasted else "reject", evidence, writes)


def parse(conn: Connection, rid: int, rows: list[Row], form: dict[str, str]) -> list[Answer]:
    """Every asked row's answer, checked. Raises DecisionError or NeedsChoice."""
    missing = [r.label for r in rows if form.get(f"action_{r.key}") not in ACTIONS]
    if missing:
        raise DecisionError(f"{', '.join(missing)}: choose an answer. Every open attribute "
                            "needs one; Unknown needs no evidence.")
    choices: dict[str, Any] = {}
    answers = [_parse_row(conn, rid, r, form[f"action_{r.key}"], form, choices) for r in rows]
    if choices:
        raise NeedsChoice(choices)
    return answers


def decide(conn: Connection, item_id: int, curator_id: int, form: dict[str, str],
           timer_id: int | None = None) -> list[int]:
    """Record one song review: a decision per asked row, then one regrade. Raises
    DecisionError or NeedsChoice, writing nothing."""
    item = conn.execute(select(review_item).where(review_item.c.id == item_id)
                        .with_for_update()).one_or_none()
    if item is None or item.kind != KIND:
        raise DecisionError("No such song review.")
    if item.state != "open":
        raise DecisionError("This item has already been decided.")
    rid = int(item.target["entity_id"])
    rows = screen(conn, rid).asked
    if not rows:
        raise DecisionError("Nothing is left to ask on this song: skip it. Tonight's queue "
                            "closes it.")
    answers = parse(conn, rid, rows, form)

    seconds, capped = timed(conn, curator_id, timer_id)
    ids = []
    for a, share in zip(answers, baseline.split_seconds(seconds, len(answers)), strict=True):
        decision_id = insert_decision(conn, item_id, curator_id, a.action, a.evidence, share,
                                      capped)
        ids.append(decision_id)
        for w in a.writes:
            value = w.value
            if a.new_album is not None:
                value = {"album_id": _new_entity(conn, decision_id, album, "album",
                                                 a.new_album.name,
                                                 {"album_type": a.new_album.album_type})}
            elif a.row.kind == "names" and w.status == "verified" and value is None:
                pids = [_new_entity(conn, decision_id, person, "person", p.name,
                                    {"kind": p.kind}) if isinstance(p, NewPerson) else p
                        for p in a.people]
                cur = _current(conn, rid, w.field)
                order = (cur.value.get("order_status", "unspecified")
                         if cur is not None and isinstance(cur.value, dict) else "unspecified")
                value = {"persons": list(dict.fromkeys(pids)), "order_status": order}
                if cur is not None and cur.value == value:
                    w.copy_from = cur.id
            cur = _current(conn, rid, w.field)
            value_id = _insert_value(
                conn, entity_type="recording", entity_id=rid, fld=w.field, value=value,
                status=w.status, decision_id=decision_id,
                supersedes=cur.id if cur is not None else None,
                script=_script(value) if isinstance(value, str) else None,
                keyed=w.field.startswith("title_") and w.status == "verified")
            if w.copy_from is not None:
                copy_sources(conn, w.copy_from, value_id)
    if timer_id is not None:
        timelog.attach(conn, timer_id, ids[0])
    conn.execute(update(review_item).where(review_item.c.id == item_id)
                 .values(state="done", closed_at=func.now()))
    grade_stage.regrade(conn, [rid], ids[-1])
    return ids


def long_tail_next(done_popular: int, done_long_tail: int, share: float) -> bool:
    """Whether the next song comes from the long tail (P-13): after every four popular songs
    done at 20 %, one long-tail song."""
    total = done_popular + done_long_tail
    return done_long_tail < math.floor((total + 1) * share + 1e-9)
