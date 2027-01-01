"""Person check (design §11.2, §13; slice 10a; product owner, 2026-12-30 and 2027-01-01).

A person is confirmed once, by a decision about the person, and then counts as confirmed on
every song that credits them (design §13). The person check is how that decision is made.

- Items are kind `person_check`, band 2, one per unconfirmed person credited on a focus song
  that is not golden (the focus filter, rule 8). The nightly stage `people queue` creates
  them, refreshes their counts and closes, as *superseded*, those no longer needed.
- Order (product owner, 2027-01-01): people credited on songs that wait only for people
  first (`target.waiting`), then by how many focus songs credit them (`records_affected`).
- The curator confirms the name (*accept*), corrects its spelling (*enter*: a new keyed
  name) or says they can't tell (no evidence; the person stays unconfirmed). The kind (one
  person or a group) is decided with the name. Every song that credits the person is
  regraded in the same transaction.
- A curator may open a check for any person from the person page (curator-raised).
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Connection, func, insert, select, text, update

from verimu.catalog.grade import stage as grade_stage
from verimu.catalog.model.tables import decision, review_item
from verimu.catalog.normalize import comparison_key as make_key
from verimu.catalog.review import namelink, view
from verimu.catalog.review.decisions import (
    DecisionError,
    Evidence,
    _insert_value,
    _script,
    copy_sources,
    record_decision,
)
from verimu.catalog.review.fields import PERSON_KINDS

KIND = "person_check"
BAND = 2
CREDIT_FIELDS = {"singers": "Singer", "music_director": "Music director",
                 "lyricist": "Lyricist", "on_screen_performers": "Actor (on screen)"}
KIND_LABELS = {"individual": "One person", "group": "A group (a duo, a band)"}
EXAMPLES = 6
CITATIONS = 5
SIMILAR = 5


# The queue ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class Need:
    """An unconfirmed person credited on focus songs that are not golden."""
    person_id: int
    songs: int
    """Focus songs, not golden, that credit the person."""
    waiting: int
    """Of those, songs that wait only for people: every attribute is settled."""


def needs(conn: Connection) -> dict[int, Need]:
    """Every unconfirmed person on a focus song that is not golden, from the songs' latest
    grades (their reasons name each unconfirmed person)."""
    focus = sorted(grade_stage.focus_ids(conn))
    confirmed = grade_stage.confirmed_people(conn)
    songs: dict[int, set[int]] = {}
    waiting: dict[int, set[int]] = {}
    for rid, g in sorted(grade_stage.latest_grades(conn, focus).items()):
        if g.grade != "not_golden":
            continue
        reasons = g.reasons or {}
        people = {int(p["person_id"]) for p in reasons.get("people", [])} - confirmed
        for pid in people:
            songs.setdefault(pid, set()).add(rid)
            if not reasons.get("attributes"):
                waiting.setdefault(pid, set()).add(rid)
    return {pid: Need(pid, len(rids), len(waiting.get(pid, ())))
            for pid, rids in sorted(songs.items())}


def _target(pid: int, waiting: int) -> dict[str, Any]:
    return {"entity_type": "person", "entity_id": pid, "waiting": waiting}


@dataclass
class ItemPlan:
    new: list[Need] = field(default_factory=list)
    refresh: list[tuple[int, Need]] = field(default_factory=list)
    """(item id, its new counts) for open items whose counts changed."""
    superseded: list[int] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.new or self.refresh or self.superseded)


def plan_items(conn: Connection, found: dict[int, Need]) -> ItemPlan:
    """What syncing the person checks with `found` would write.

    - A person with no item, open or done, gets one. A done item is not reopened: a person
      the curator could not tell stays unconfirmed until someone checks them again from the
      person page.
    - An open item whose counts changed is refreshed, so the order stays right.
    - An open item whose person is no longer needed (confirmed some other way, or no longer
      on a focus song that is not golden) is closed as superseded. A curator-raised item is
      kept until its person is confirmed.
    """
    confirmed = grade_stage.confirmed_people(conn)
    p = ItemPlan()
    have: set[int] = set()
    for it in conn.execute(select(review_item).where(review_item.c.kind == KIND,
                                                     review_item.c.state != "superseded")
                           .order_by(review_item.c.id)):
        pid = int(it.target["entity_id"])
        have.add(pid)
        if it.state != "open":
            continue
        need = found.get(pid)
        if need is None:
            if it.created_by_curator is None or pid in confirmed:
                p.superseded.append(it.id)
        elif (it.records_affected, it.target.get("waiting")) != (need.songs, need.waiting):
            p.refresh.append((it.id, need))
    p.new = [n for pid, n in sorted(found.items()) if pid not in have]
    return p


def write_items(conn: Connection, p: ItemPlan, run_id: int | None) -> None:
    if p.new:
        conn.execute(insert(review_item), [{
            "kind": KIND, "band": BAND, "target": _target(n.person_id, n.waiting),
            "is_core": False, "records_affected": n.songs, "segment": None,
            "created_by_run": run_id, "state": "open"} for n in p.new])
    for item_id, n in p.refresh:
        conn.execute(update(review_item).where(review_item.c.id == item_id).values(
            target=_target(n.person_id, n.waiting), records_affected=n.songs))
    if p.superseded:
        conn.execute(update(review_item).where(review_item.c.id.in_(p.superseded))
                     .values(state="superseded", closed_at=func.now()))


def raise_check(conn: Connection, curator_id: int, pid: int) -> int:
    """A person check opened from the person page: the open one, or a new curator-raised
    item (rule 8 lets a curator raise an item about anyone)."""
    existing = conn.execute(select(review_item.c.id).where(
        review_item.c.kind == KIND, review_item.c.state == "open",
        review_item.c.target["entity_id"].astext == str(pid))).scalar()
    if existing is not None:
        return existing
    need = needs_of(conn, pid)
    return conn.execute(insert(review_item).values(
        kind=KIND, band=BAND, target=_target(pid, need.waiting), is_core=False,
        records_affected=need.songs, created_by_curator=curator_id).returning(review_item.c.id)
    ).scalar_one()


def is_confirmed(conn: Connection, pid: int) -> bool:
    return pid in grade_stage.confirmed_people(conn)


# The screen --------------------------------------------------------------------------------

@dataclass(frozen=True)
class Credit:
    recording_id: int
    field: str
    value_id: int
    decision_id: int | None


def credits_of(conn: Connection, pid: int) -> list[Credit]:
    """Every current credit of the person, in recording and field order."""
    rows = conn.execute(text(
        "SELECT entity_id, field, id, decision_id FROM field_value_current "
        "WHERE entity_type = 'recording' AND field = ANY(:fields) "
        "AND value @> jsonb_build_object('persons', jsonb_build_array(:p)) "
        "ORDER BY entity_id, field"), {"fields": list(CREDIT_FIELDS), "p": pid})
    return [Credit(r.entity_id, r.field, r.id, r.decision_id) for r in rows]


def needs_of(conn: Connection, pid: int) -> Need:
    """The person's focus songs that are not golden, and those waiting only for people."""
    rids = sorted({c.recording_id for c in credits_of(conn, pid)} & grade_stage.focus_ids(conn))
    songs = waiting = 0
    for g in grade_stage.latest_grades(conn, rids).values():
        if g.grade == "not_golden":
            songs += 1
            waiting += not (g.reasons or {}).get("attributes")
    return Need(pid, songs, waiting)


@dataclass
class Example:
    song: view.SongLine
    roles: str
    state: str
    """waiting (only people left), open (not golden), golden or outside (the focus set)."""


@dataclass
class Citation:
    kind: str
    citation: str
    citation_url: str
    justification: str
    song: view.SongLine
    role: str


@dataclass
class Screen:
    person_id: int
    name: str
    kind: str | None
    confirmed: bool
    roles: list[tuple[str, int]]
    songs: int
    focus: int
    years: str
    examples: list[Example]
    citations: list[Citation]
    similar: list[Any]
    waiting: int
    """Focus songs that credit the person and wait only for people."""
    unlocks: int
    """Of those, songs whose only unconfirmed person is this one: confirming them makes those
    songs text golden."""


def _years(lines: list[view.SongLine]) -> str:
    years = sorted(int(s.year) for s in lines if str(s.year).isdigit())
    if not years:
        return ""
    return str(years[0]) if years[0] == years[-1] else f"{years[0]}–{years[-1]}"


def screen(conn: Connection, pid: int) -> Screen:
    name = str(view.names(conn, "person", [pid]).get(pid, ""))
    kind = view.current_value(conn, "person", pid, "kind")
    credits = credits_of(conn, pid)
    rids = sorted({c.recording_id for c in credits})
    roles_of: dict[int, list[str]] = {}
    role_counts: dict[str, int] = {}
    for c in credits:
        roles_of.setdefault(c.recording_id, []).append(CREDIT_FIELDS[c.field])
        role_counts[c.field] = role_counts.get(c.field, 0) + 1
    focus = grade_stage.focus_ids(conn)
    grades = grade_stage.latest_grades(conn, rids)
    state: dict[int, str] = {}
    waiting = unlocks = 0
    for rid in rids:
        g = grades.get(rid)
        if rid not in focus:
            state[rid] = "outside"
        elif g is not None and g.grade == "not_golden":
            reasons = g.reasons or {}
            if not reasons.get("attributes"):
                state[rid] = "waiting"
                waiting += 1
                others = {int(p["person_id"]) for p in reasons.get("people", [])} - {pid}
                unlocks += not others
            else:
                state[rid] = "open"
        else:
            state[rid] = "golden" if g is not None and g.grade else "open"
    rank = {"waiting": 0, "open": 1, "golden": 2, "outside": 3}
    shown = sorted(rids, key=lambda r: (rank[state[r]], r))[:EXAMPLES]
    lines = {s.id: s for s in view.song_lines(conn, shown)}

    decided = [c for c in credits if c.decision_id is not None]
    rows = conn.execute(select(decision).where(
        decision.c.id.in_(sorted({c.decision_id for c in decided})))).all() if decided else []
    by_id = {r.id: r for r in rows}
    cites: list[Citation] = []
    seen: set[tuple[str, str, str]] = set()
    cite_lines = {s.id: s for s in view.song_lines(conn, sorted({c.recording_id
                                                                for c in decided}))}
    for c in sorted(decided, key=lambda c: (-c.decision_id, c.field)):
        d = by_id.get(c.decision_id)
        if d is None or d.evidence_kind == "none":
            continue
        key = (d.citation or "", d.citation_url or "", d.justification or "")
        if key in seen:
            continue
        seen.add(key)
        cites.append(Citation(d.evidence_kind, *key, cite_lines[c.recording_id],
                              CREDIT_FIELDS[c.field]))
        if len(cites) == CITATIONS:
            break

    similar = []
    if name:  # the name link's candidates, reused: same key first, then similar spellings
        similar = [c for c in namelink.candidates(conn, "singers", name, SIMILAR + 1)
                   if c.entity_id != pid][:SIMILAR]

    return Screen(
        pid, name, kind.value if kind is not None else None, is_confirmed(conn, pid),
        sorted(((CREDIT_FIELDS[f], n) for f, n in role_counts.items()), key=lambda r: -r[1]),
        len(rids), len(set(rids) & focus),
        _years(view.song_lines(conn, rids[:300])),
        [Example(lines[r], " · ".join(dict.fromkeys(roles_of[r])), state[r]) for r in shown],
        cites, similar, waiting, unlocks)


# The decision ------------------------------------------------------------------------------

CHOICES = ("accept", "enter", "unknown")


def decide(conn: Connection, item_id: int, curator_id: int, form: dict[str, str],
           timer_id: int | None = None) -> int:
    """Record one person check. `choice` is `accept` (the name is right), `enter` (correct
    the spelling, in `new_name`) or `unknown` (can't tell). `person_kind` is the kind, for
    accept and enter. Raises DecisionError, writing nothing."""
    item = conn.execute(select(review_item).where(review_item.c.id == item_id)
                        .with_for_update()).one_or_none()
    if item is None or item.kind != KIND:
        raise DecisionError("No such person check.")
    if item.state != "open":
        raise DecisionError("This item has already been decided.")
    pid = int(item.target["entity_id"])
    current = view.current_value(conn, "person", pid, "name")
    if current is None or not isinstance(current.value, str):
        raise DecisionError("This person has no name to check.")
    choice = (form.get("choice") or "").strip()
    if choice not in CHOICES:
        raise DecisionError("Choose whether the name is right, correct its spelling, or "
                            "choose can't tell.")
    evidence = Evidence(form.get("evidence_kind") or "none", form.get("citation", ""),
                        form.get("citation_url", ""), form.get("justification", ""))
    if choice == "unknown" and not (evidence.citation.strip()
                                    or evidence.justification.strip()):
        evidence = Evidence("none")  # FR-43: can't tell needs no evidence
    if choice != "unknown" and evidence.kind == "none":
        raise DecisionError("Confirming or correcting a name needs evidence: a citation or a "
                            "curator assertion. Can't tell needs none.")
    evidence.check(choice)
    new_name = " ".join((form.get("new_name") or "").split())
    if choice == "enter":
        if not new_name:
            raise DecisionError("Type the right spelling of the name.")
        if new_name == current.value:
            raise DecisionError("That is the spelling shown: choose \"The name is right\".")
    kind = form.get("person_kind") or "individual"
    if choice != "unknown" and kind not in PERSON_KINDS:
        raise DecisionError("A person is one person or a group.")

    decision_id = record_decision(conn, item_id, curator_id, choice, evidence, timer_id)
    if choice != "unknown":
        stored = current.value if choice == "accept" else new_name
        value_id = _insert_value(
            conn, entity_type="person", entity_id=pid, fld="name", value=stored,
            status="verified", decision_id=decision_id, supersedes=current.id,
            script=_script(stored), keyed=bool(make_key(stored)))
        if choice == "accept":
            copy_sources(conn, current.id, value_id)
        old_kind = view.current_value(conn, "person", pid, "kind")
        if (old_kind is None or old_kind.value != kind or old_kind.status != "verified"
                or old_kind.decision_id is None):
            _insert_value(conn, entity_type="person", entity_id=pid, fld="kind", value=kind,
                          status="verified", decision_id=decision_id,
                          supersedes=old_kind.id if old_kind is not None else None)
    conn.execute(update(review_item).where(review_item.c.id == item_id)
                 .values(state="done", closed_at=func.now()))
    if choice != "unknown":
        grade_stage.regrade(conn, sorted({c.recording_id for c in credits_of(conn, pid)}),
                            decision_id)
    return decision_id
