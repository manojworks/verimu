"""Baseline records (design §11.2 "Baseline items", §14 baseline workflow; spec FR-60, FR-61).

One item per sampled record. The curator sees the record's identity (title, film, first
lyric line) highlighted, with the source's release year, singers, music director and
lyricist below (product owner, 2026-12-17). For each of the six core fields they confirm
the shown value, correct it, or mark it unknown.

Each field gets one `decision` and one `baseline_label`. Labels are text: they never create
a person or album and never change a catalog value (spec FR-60; product owner, 2026-12-18).
One shared citation fills every field's evidence; a field may give its own (2026-12-17).
The item's logged time is split evenly over its decisions, so weekly totals stay exact
(AC-12).
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, func, insert, select, update

from verimu.catalog.model.tables import baseline_label, baseline_member, decision, review_item
from verimu.catalog.registry.parameters import current_parameter_set
from verimu.catalog.review import timelog, view
from verimu.catalog.review.decisions import DecisionError, Evidence
from verimu.catalog.review.fields import YEAR_RANGE


@dataclass(frozen=True)
class LabelField:
    name: str
    """The P-01 field name stored in `baseline_label.field`."""
    catalog_field: str
    label: str
    kind: str
    """text, year or names."""
    anchor: bool
    """Highlighted at the top: it tells the curator which song this is."""


FIELDS = (
    LabelField("title", "title_roman", "Title", "text", True),
    LabelField("album", "album", "Film / album", "text", True),
    LabelField("release_year", "release_year", "Release year", "year", False),
    LabelField("singers", "singers", "Singers", "names", False),
    LabelField("music_director", "music_director", "Music director", "names", False),
    LabelField("lyricist", "lyricist", "Lyricist", "names", False),
)
ACTIONS = {"confirm": "accept", "correct": "enter", "unknown": "unknown"}


@dataclass
class Shown:
    field: LabelField
    text: str
    """The source value as shown; what *confirm* labels."""
    names: list[str]
    """For name fields: the names, one per line in the form."""


def _names(conn: Connection, value: Any) -> list[str]:
    ids = view.person_ids(value)
    known = view.names(conn, "person", ids)
    return [known[i] for i in ids if i in known]


def shown_values(conn: Connection, recording_id: int) -> list[Shown]:
    out = []
    for f in FIELDS:
        current = view.current_value(conn, "recording", recording_id, f.catalog_field)
        value = current.value if current else None
        if f.kind == "names":
            names = _names(conn, value)
            out.append(Shown(f, ", ".join(names), names))
        else:
            out.append(Shown(f, view.display(conn, f.catalog_field, value), []))
    return out


def first_lyric_line(conn: Connection, recording_id: int) -> str:
    for fld in ("lyrics_roman", "lyrics_devanagari"):
        current = view.current_value(conn, "recording", recording_id, fld)
        if current and isinstance(current.value, str):
            for line in current.value.splitlines():
                if line.strip():
                    return line.strip()
    return ""


def split_names(text: str) -> list[str]:
    """Names as typed: one per line; a line may also hold several, separated by semicolons."""
    return [" ".join(n.split()) for line in text.splitlines() for n in line.split(";")
            if n.strip()]


def label_value(f: LabelField, text: str) -> Any:
    """A label's stored value from the text shown or typed. Raises DecisionError."""
    if f.kind == "year":
        t = text.strip()
        if not t.isdigit() or not YEAR_RANGE[0] <= int(t) <= YEAR_RANGE[1]:
            raise DecisionError(f"{f.label}: a year is a number such as 1964.")
        return int(t)
    if f.kind == "names":
        names = split_names(text)
        if not names:
            raise DecisionError(f"{f.label}: enter at least one name, or mark it unknown.")
        return {"names": names}
    t = " ".join(text.split())
    if not t:
        raise DecisionError(f"{f.label}: enter the value, or mark it unknown.")
    return {"text": t}


@dataclass(frozen=True)
class FieldAnswer:
    field: LabelField
    action: str
    value: Any
    evidence: Evidence


def parse(form: dict[str, str], shown: list[Shown]) -> list[FieldAnswer]:
    """Every field's answer from the form, checked. Raises DecisionError."""
    shared = Evidence(form.get("evidence_kind") or "citation", form.get("citation", ""),
                      form.get("citation_url", ""), form.get("justification", ""))
    missing = [s.field.label for s in shown if form.get(f"action_{s.field.name}") not in ACTIONS]
    if missing:
        raise DecisionError(f"{', '.join(missing)}: choose confirm, correct or unknown.")
    answers = []
    for s in shown:
        f = s.field
        action = form[f"action_{f.name}"]
        if action == "unknown":
            answers.append(FieldAnswer(f, action, None, Evidence("none")))
            continue
        if action == "confirm":
            if not s.text:
                raise DecisionError(f"{f.label}: the source has no value to confirm; "
                                    "correct it or mark it unknown.")
            text = "\n".join(s.names) if f.kind == "names" else s.text
        else:
            text = form.get(f"value_{f.name}", "")
        own = form.get(f"citation_{f.name}", "").strip()
        evidence = Evidence("citation", own) if own else shared
        try:
            evidence.check(ACTIONS[action])
        except DecisionError as e:
            raise DecisionError(f"{f.label}: {e}") from None
        answers.append(FieldAnswer(f, action, label_value(f, text), evidence))
    return answers


def split_seconds(total: int, parts: int) -> list[int]:
    """`total` over `parts`, as evenly as possible; the shares add up to `total` (AC-12)."""
    base, extra = divmod(total, parts)
    return [base + (1 if i < extra else 0) for i in range(parts)]


def decide(conn: Connection, item_id: int, curator_id: int, form: dict[str, str],
           timer_id: int | None = None) -> list[int]:
    """Record a baseline record's six labels. Raises DecisionError, writing nothing."""
    item = conn.execute(select(review_item).where(review_item.c.id == item_id)
                        .with_for_update()).one_or_none()
    if item is None or item.kind != "baseline":
        raise DecisionError("No such baseline record.")
    if item.state != "open":
        raise DecisionError("This item has already been decided.")
    member = conn.execute(select(baseline_member).where(
        baseline_member.c.review_item_id == item_id)).one()
    answers = parse(form, shown_values(conn, member.recording_id))

    seconds, capped = 0, False
    if timer_id is not None:
        timed = timelog.beat(conn, timer_id, curator_id)
        if timed is not None:
            seconds, capped = timed
    _, params = current_parameter_set(conn)
    single = not params.get("second_review_enabled", False)
    ids = []
    for a, share in zip(answers, split_seconds(seconds, len(answers)), strict=True):
        e = a.evidence
        decision_id = conn.execute(insert(decision).values(
            review_item_id=item_id, curator_id=curator_id, action=ACTIONS[a.action],
            evidence_kind=e.kind, citation=e.citation.strip() or None,
            citation_url=e.citation_url.strip() or None,
            justification=e.justification.strip() or None, seconds_spent=share,
            seconds_capped=capped, single_reviewer=single,
        ).returning(decision.c.id)).scalar_one()
        conn.execute(insert(baseline_label).values(
            sample_id=member.sample_id, recording_id=member.recording_id, field=a.field.name,
            value=a.value, decision_id=decision_id))
        ids.append(decision_id)
    if timer_id is not None:
        timelog.attach(conn, timer_id, ids[0])
    conn.execute(update(review_item).where(review_item.c.id == item_id)
                 .values(state="done", closed_at=func.now()))
    return ids


def progress(conn: Connection) -> tuple[int, int]:
    """(done, total) baseline records, for the home page."""
    rows = dict(conn.execute(select(review_item.c.state, func.count())
                             .where(review_item.c.kind == "baseline")
                             .group_by(review_item.c.state)).all())
    return rows.get("done", 0), sum(rows.values())
