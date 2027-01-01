"""Curator decisions (design §5.5, §11.2; spec FR-43, NFR-01, NFR-04).

A decision is the only way a curator changes the catalog. It writes, in one transaction:
1. a `decision` row with the action, the evidence, the curator and the time spent;
2. any person or album the curator created, with the same decision;
3. a new version of the field: *verified* for accept, enter and mark absent, *unknown* for
   reject and mark unknown. It supersedes the previous version, which stays in the history;
4. the review item, closed;
5. the song regraded (design §13).

*Mark absent* (spec FR-15, FR-43; slice 9) stores `{"absent": true}` as verified, with action
`enter`, like the baseline. Every attribute but the title may be absent; it needs evidence,
and a written justification is enough.
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Connection, func, insert, select, update

from verimu.catalog.grade import stage as grade_stage
from verimu.catalog.model.tables import (
    album,
    comparison_key,
    decision,
    field_value,
    field_value_source,
    person,
    review_item,
)
from verimu.catalog.normalize import KEY_VERSION, detect_script
from verimu.catalog.normalize import comparison_key as make_key
from verimu.catalog.registry.parameters import current_parameter_set
from verimu.catalog.review import timelog
from verimu.catalog.review.fields import (
    ABSENT_NAMES,
    ALBUM_TYPES,
    ORDER_STATUSES,
    PERSON_KINDS,
    RECORDING_FIELDS,
    YEAR_RANGE,
    Kind,
)
from verimu.catalog.review.view import current_value

METHOD = "curator_decision"
METHOD_VERSION = "app-1"
ACTIONS = ("accept", "enter", "absent", "reject", "unknown")
ABSENT_FIELDS = tuple(ABSENT_NAMES)
"""The fields a song may lack (FR-15): all text attributes but the title."""
KEYED_KINDS = (Kind.TEXT,)


class DecisionError(ValueError):
    """The decision was refused; nothing was written."""


@dataclass(frozen=True)
class Evidence:
    kind: str  # citation, assertion or none
    citation: str = ""
    citation_url: str = ""
    justification: str = ""

    def check(self, action: str) -> None:
        if self.kind == "citation" and not self.citation.strip():
            raise DecisionError("A citation needs a description of the source.")
        if self.kind == "assertion" and not self.justification.strip():
            raise DecisionError("A curator assertion needs an answer to \"How do you know?\".")
        if self.kind == "none" and action != "unknown":
            raise DecisionError("Every action except mark unknown needs evidence: a citation "
                                "or a curator assertion.")
        if self.kind not in ("citation", "assertion", "none"):
            raise DecisionError(f"Unknown evidence kind {self.kind!r}.")


@dataclass(frozen=True)
class NewPerson:
    name: str
    kind: str = "individual"


@dataclass(frozen=True)
class NewAlbum:
    name: str
    album_type: str


@dataclass(frozen=True)
class Credits:
    people: list[int | NewPerson]
    order_status: str = "unspecified"


@dataclass
class Outcome:
    decision_id: int
    value_id: int
    created: list[tuple[str, int]] = field(default_factory=list)


def _script(text: str) -> str | None:
    script = detect_script(text)
    return script.value if script else None


def _insert_value(conn: Connection, *, entity_type: str, entity_id: int, fld: str, value: Any,
                  status: str, decision_id: int, supersedes: int | None,
                  script: str | None = None, keyed: bool = False, method: str = METHOD,
                  method_version: str = METHOD_VERSION) -> int:
    value_id = conn.execute(insert(field_value).values(
        entity_type=entity_type, entity_id=entity_id, field=fld, value=value, script=script,
        status=status, confidence=1 if status == "verified" else None, method=method,
        method_version=method_version, decision_id=decision_id, supersedes_id=supersedes,
    ).returning(field_value.c.id)).scalar_one()
    if keyed and isinstance(value, str) and make_key(value):
        conn.execute(insert(comparison_key).values(field_value_id=value_id,
                                                   key_version=KEY_VERSION,
                                                   key=make_key(value)))
    return value_id


def timed(conn: Connection, curator_id: int, timer_id: int | None) -> tuple[int, bool]:
    """(seconds, capped) logged on the item's timer so far (AC-12); (0, False) without one."""
    if timer_id is not None:
        result = timelog.beat(conn, timer_id, curator_id)
        if result is not None:
            return result
    return 0, False


def insert_decision(conn: Connection, item_id: int, curator_id: int, action: str,
                    evidence: Evidence, seconds: int, capped: bool) -> int:
    """One `decision` row."""
    _, params = current_parameter_set(conn)
    return conn.execute(insert(decision).values(
        review_item_id=item_id, curator_id=curator_id, action=action,
        evidence_kind=evidence.kind, citation=evidence.citation.strip() or None,
        citation_url=evidence.citation_url.strip() or None,
        justification=evidence.justification.strip() or None, seconds_spent=seconds,
        seconds_capped=capped, single_reviewer=not params.get("second_review_enabled", False),
    ).returning(decision.c.id)).scalar_one()


def record_decision(conn: Connection, item_id: int, curator_id: int, action: str,
                    evidence: Evidence, timer_id: int | None = None) -> int:
    """The `decision` row, with the time logged on the item's timer (AC-12)."""
    seconds, capped = timed(conn, curator_id, timer_id)
    decision_id = insert_decision(conn, item_id, curator_id, action, evidence, seconds, capped)
    if timer_id is not None:
        timelog.attach(conn, timer_id, decision_id)
    return decision_id


def copy_sources(conn: Connection, from_id: int, to_id: int) -> None:
    """An accepted value keeps the snapshot references of the value it confirms (AC-06)."""
    links = conn.execute(select(field_value_source).where(
        field_value_source.c.field_value_id == from_id)).all()
    if links:
        conn.execute(insert(field_value_source), [
            {"field_value_id": to_id, "source_record_id": r.source_record_id, "role": r.role}
            for r in links])


def _new_entity(conn: Connection, decision_id: int, table, entity_type: str, name: str,
                attrs: dict[str, str]) -> int:
    name = " ".join(name.split())
    if not name:
        raise DecisionError(f"A new {entity_type} needs a name.")
    entity_id = conn.execute(insert(table).values(decision_id=decision_id)
                             .returning(table.c.id)).scalar_one()
    _insert_value(conn, entity_type=entity_type, entity_id=entity_id, fld="name", value=name,
                  status="verified", decision_id=decision_id, supersedes=None,
                  script=_script(name), keyed=True)
    for fld, value in attrs.items():
        _insert_value(conn, entity_type=entity_type, entity_id=entity_id, fld=fld, value=value,
                      status="verified", decision_id=decision_id, supersedes=None)
    return entity_id


def _exists(conn: Connection, table, entity_id: int) -> bool:
    return conn.execute(select(table.c.id).where(table.c.id == entity_id)).first() is not None


def validate(fld: str, value: Any) -> None:
    """Check an entered value's shape before anything is written."""
    kind = RECORDING_FIELDS[fld].kind
    if kind in (Kind.TEXT, Kind.LONG_TEXT):
        if not isinstance(value, str) or not value.strip():
            raise DecisionError("Enter a value, or choose mark unknown.")
    elif kind is Kind.YEAR:
        if not isinstance(value, int) or not YEAR_RANGE[0] <= value <= YEAR_RANGE[1]:
            raise DecisionError(f"A release year is a year from {YEAR_RANGE[0]} to "
                                f"{YEAR_RANGE[1]}.")
    elif kind is Kind.ALBUM:
        if isinstance(value, NewAlbum):
            if value.album_type not in ALBUM_TYPES:
                raise DecisionError(f"Album type must be one of {', '.join(ALBUM_TYPES)}.")
        elif not isinstance(value, int):
            raise DecisionError("Choose an album, or create a new one.")
    elif kind is Kind.CREDITS:
        if not isinstance(value, Credits) or not value.people:
            raise DecisionError("Enter at least one person, or choose mark unknown.")
        if value.order_status not in ORDER_STATUSES:
            raise DecisionError("Order must be credited or unspecified.")
        for p in value.people:
            if isinstance(p, NewPerson) and p.kind not in PERSON_KINDS:
                raise DecisionError(f"Person kind must be one of {', '.join(PERSON_KINDS)}.")
    elif kind is Kind.TAGS and (not isinstance(value, list) or not value
                                or not all(isinstance(t, str) and t for t in value)):
        raise DecisionError("Enter one or more tags.")
    elif kind is Kind.CHOICE and value not in RECORDING_FIELDS[fld].choices:
        raise DecisionError("Choose one of the options.")


def decide(conn: Connection, item_id: int, curator_id: int, action: str, evidence: Evidence,
           value: Any = None, timer_id: int | None = None) -> Outcome:
    """Apply one decision to a field review item. Raises DecisionError, writing nothing."""
    item = conn.execute(select(review_item).where(review_item.c.id == item_id)
                        .with_for_update()).one_or_none()
    if item is None:
        raise DecisionError("No such review item.")
    if item.state != "open":
        raise DecisionError("This item has already been decided.")
    target = item.target or {}
    fld = target.get("field")
    if target.get("entity_type") != "recording" or fld not in RECORDING_FIELDS:
        raise DecisionError(f"Items of kind {item.kind} cannot be decided here yet.")
    if action not in ACTIONS:
        raise DecisionError(f"Unknown action {action!r}.")
    if action == "unknown" and not (evidence.citation.strip() or evidence.justification.strip()):
        evidence = Evidence("none")  # FR-43: mark unknown needs no evidence; blank fields are none
    evidence.check(action)
    recording_id = int(target["entity_id"])
    current = current_value(conn, "recording", recording_id, fld)
    if action == "absent" and fld not in ABSENT_FIELDS:
        raise DecisionError("Every song has a title; it cannot be absent."
                            if fld.startswith("title") else "This field cannot be absent.")
    if action == "accept" and (current is None or current.value is None):
        raise DecisionError("There is no value to accept: enter one or mark unknown.")
    if action == "enter":
        validate(fld, value)
        if isinstance(value, int) and RECORDING_FIELDS[fld].kind is Kind.ALBUM and not _exists(
                conn, album, value):
            raise DecisionError("That album does not exist.")
        if isinstance(value, Credits):
            for p in value.people:
                if isinstance(p, int) and not _exists(conn, person, p):
                    raise DecisionError(f"Person {p} does not exist.")

    decision_id = record_decision(conn, item_id, curator_id,
                                  "enter" if action == "absent" else action, evidence, timer_id)

    outcome = Outcome(decision_id, 0)
    kind = RECORDING_FIELDS[fld].kind
    stored: Any = None
    status = "verified"
    if action == "accept":
        stored = current.value
    elif action == "absent":
        stored = {"absent": True}
    elif action == "enter":
        if kind is Kind.ALBUM:
            album_id = value
            if isinstance(value, NewAlbum):
                album_id = _new_entity(conn, decision_id, album, "album", value.name,
                                       {"album_type": value.album_type})
                outcome.created.append(("album", album_id))
            stored = {"album_id": album_id}
        elif kind is Kind.CREDITS:
            ids = []
            for p in value.people:
                if isinstance(p, NewPerson):
                    pid = _new_entity(conn, decision_id, person, "person", p.name,
                                      {"kind": p.kind})
                    outcome.created.append(("person", pid))
                    ids.append(pid)
                else:
                    ids.append(p)
            stored = {"persons": list(dict.fromkeys(ids)), "order_status": value.order_status}
        elif kind in (Kind.TEXT, Kind.LONG_TEXT):
            stored = value if kind is Kind.LONG_TEXT else " ".join(value.split())
        else:
            stored = value
    else:
        status = "unknown"

    script = _script(stored) if isinstance(stored, str) else None
    outcome.value_id = _insert_value(
        conn, entity_type="recording", entity_id=recording_id, fld=fld, value=stored,
        status=status, decision_id=decision_id,
        supersedes=current.id if current is not None else None, script=script,
        keyed=kind in KEYED_KINDS)
    if action == "accept":
        copy_sources(conn, current.id, outcome.value_id)
    conn.execute(update(review_item).where(review_item.c.id == item_id)
                 .values(state="done", closed_at=func.now()))
    grade_stage.regrade(conn, [recording_id], decision_id)
    return outcome
