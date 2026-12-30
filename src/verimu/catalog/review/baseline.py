"""Baseline records (design §11.2 "Baseline items", §14 baseline workflow; spec FR-60, FR-61).

One item per sampled record. The curator sees the record's identity (title, film, first
lyric line) highlighted, with the source's other text attributes below (product owner,
2026-12-17). All nine text attributes are labelled (P-01; product owner, 2026-12-24): title
and film, release year, singers, music director, lyricist, actors, categories and lyrics.
For each the curator confirms the shown value, corrects it, marks it absent (the song has
none; not for the title, spec FR-15) or marks it unknown.

- The title needs one script (FR-15): the Roman form is shown, else the Devanagari.
- Lyrics are shown and labelled in both scripts, one row each, so both texts are checked in
  one visit (product owner, 2026-12-24). Each is checked for being the right song and
  complete. A correction names the problem; pasting the right text is optional. The lyrics
  attribute still needs only one script for golden (FR-15).
- Categories are ticked from the category list (spec FR-25; product owner, 2026-12-25), one
  or more, or typed when the list lacks one; typed names are put under the list's names.
- Categories are subjective. Only a category that clearly does not fit is an error, and a
  missing one is not, unless the curator is sure one applies; the curator's judgement, with a
  justification, is evidence (product owner, 2026-12-24).
- An absent label is stored as `{"absent": true}` (design §5.2) with action `enter`, and
  needs evidence like a correction; a justification is enough (FR-43).

*Not a song* (product owner, 2026-12-25): a record that is no song at all (a list page, an
empty record, a stub) is closed with one decision, with the shared evidence. It writes one
label, `record_kind` = `{"not_a_song": true}`, so the baseline reports the share of such
records, and the curator decision `record_kind` = `not_a_song` on the catalog, which leaves
the record out of focus-set versions, grading and the export. It is the one baseline answer
that changes the catalog, because it is a decision about the record, not a label of a value.
A real song with bad data is not this: its attributes are corrected.

Each field gets one `decision` and one `baseline_label`. Labels are text: they never create
a person or album and never change a catalog value (spec FR-60; product owner, 2026-12-18).
One shared citation fills every field's evidence; a field may give its own (2026-12-17).
The item's logged time is split evenly over its decisions, so weekly totals stay exact
(AC-12).
"""

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Connection, func, insert, select, update

from verimu.catalog.grade import stage as grade_stage
from verimu.catalog.model.tables import baseline_label, baseline_member, decision, review_item
from verimu.catalog.normalize import categories as category_list
from verimu.catalog.registry.parameters import current_parameter_set
from verimu.catalog.review import timelog, view
from verimu.catalog.review.decisions import DecisionError, Evidence, _insert_value
from verimu.catalog.review.fields import YEAR_RANGE


@dataclass(frozen=True)
class LabelField:
    name: str
    """The P-01 field name stored in `baseline_label.field`."""
    catalog_fields: tuple[str, ...]
    """Catalog fields to show, first present wins (title: Roman, else Devanagari)."""
    label: str
    kind: str
    """text, year, names, tags or lyrics."""
    anchor: bool
    """Highlighted at the top: it tells the curator which song this is."""
    judgement: bool = False
    """The field's own evidence box takes the curator's justification (categories)."""

    @property
    def can_be_absent(self) -> bool:
        return self.name != "title"


FIELDS = (
    LabelField("title", ("title_roman", "title_devanagari"), "Title", "text", True),
    LabelField("album", ("album",), "Film / album", "text", True),
    LabelField("release_year", ("release_year",), "Release year", "year", False),
    LabelField("singers", ("singers",), "Singers", "names", False),
    LabelField("music_director", ("music_director",), "Music director", "names", False),
    LabelField("lyricist", ("lyricist",), "Lyricist", "names", False),
    LabelField("actors", ("on_screen_performers",), "Actors", "names", False),
    LabelField("categories", ("categories",), "Categories", "tags", False, judgement=True),
    LabelField("lyrics_roman", ("lyrics_roman",), "Lyrics (Roman)", "lyrics", False),
    LabelField("lyrics_devanagari", ("lyrics_devanagari",), "Lyrics (Devanagari)", "lyrics",
               False),
)
ATTRIBUTES = 9
"""P-01's nine text attributes; lyrics take two rows, one per script."""
ACTIONS = {"confirm": "accept", "correct": "enter", "absent": "enter", "unknown": "unknown"}
LYRICS_PROBLEMS = {"wrong_song": "Wrong song", "incomplete": "Incomplete",
                   "bad_text": "Garbled or wrong words"}
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")


def script_of(text: str) -> str:
    return "devanagari" if _DEVANAGARI.search(text) else "roman"


@dataclass
class Shown:
    field: LabelField
    text: str
    """The source value as shown; what *confirm* labels."""
    names: list[str] = field(default_factory=list)
    """For name and tag fields: the entries, one per line in the form."""
    script: str = ""
    """For title and lyrics: the script shown."""


def _names(conn: Connection, value: Any) -> list[str]:
    ids = view.person_ids(value)
    known = view.names(conn, "person", ids)
    return [known[i] for i in ids if i in known]


def _first_present(conn: Connection, recording_id: int, f: LabelField) -> tuple[str, Any]:
    for fld in f.catalog_fields:
        current = view.current_value(conn, "recording", recording_id, fld)
        if current is not None and current.value not in (None, "", [], {}):
            return fld, current.value
    return f.catalog_fields[0], None


def shown_values(conn: Connection, recording_id: int) -> list[Shown]:
    out = []
    for f in FIELDS:
        fld, value = _first_present(conn, recording_id, f)
        if f.kind == "names":
            names = _names(conn, value)
            out.append(Shown(f, ", ".join(names), names))
        elif f.kind == "tags":
            tags = [t for t in (value or []) if isinstance(t, str) and t.strip()]
            out.append(Shown(f, ", ".join(tags), tags))
        elif f.kind == "lyrics":
            text = value.strip() if isinstance(value, str) else ""
            out.append(Shown(f, text, script=fld.removeprefix("lyrics_") if text else ""))
        else:
            text = view.display(conn, fld, value)
            script = fld.removeprefix("title_") if f.name == "title" and text else ""
            out.append(Shown(f, text, script=script))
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


def split_tags(text: str) -> list[str]:
    """Categories as typed: one per line, or separated by commas."""
    return [" ".join(t.split()) for line in text.splitlines() for t in line.split(",")
            if t.strip()]


def ticked_tags(form: dict[str, str], prefix: str) -> list[str]:
    """The ticked category boxes, in box order (spec FR-25)."""
    boxes = sorted((int(k[len(prefix):]), v) for k, v in form.items()
                   if k.startswith(prefix) and k[len(prefix):].isdigit())
    return [v for _, v in boxes if v.strip()]


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def label_value(f: LabelField, text: str) -> Any:
    """A label's stored value from the text shown or typed. Raises DecisionError."""
    if f.kind == "tags":
        tags = category_list.load().normalize(split_tags(text))
        if not tags:
            raise DecisionError(f"{f.label}: tick or type at least one category, or mark "
                                "them absent or unknown.")
        return {"tags": tags}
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
    if f.name == "title":
        return {"text": t, "script": script_of(t)}
    return {"text": t}


def lyrics_value(s: Shown, action: str, problem: str, text: str) -> dict[str, Any]:
    """A lyrics label. *Confirm* records which text was confirmed (script and SHA-256), so
    the label stays tied to it; a correction names the problem, with the right text if the
    curator pasted it. Raises DecisionError."""
    if action == "confirm":
        return {"verdict": "right", "script": s.script, "sha256": text_sha256(s.text)}
    if problem not in LYRICS_PROBLEMS:
        raise DecisionError(f"{s.field.label}: choose what is wrong (wrong song, incomplete, "
                            "or garbled or wrong words).")
    out: dict[str, Any] = {"verdict": "wrong", "problem": problem}
    if s.text:
        out |= {"script": s.script, "sha256": text_sha256(s.text)}
    pasted = text.strip()
    if pasted:
        out["text"] = pasted
        out["text_script"] = script_of(pasted)
    return out


@dataclass(frozen=True)
class FieldAnswer:
    field: LabelField
    action: str
    value: Any
    evidence: Evidence


def parse(form: dict[str, str], shown: list[Shown]) -> list[FieldAnswer]:
    """Every field's answer from the form, checked. Raises DecisionError."""
    shared = _shared_evidence(form)
    missing = [s.field.label for s in shown if form.get(f"action_{s.field.name}") not in ACTIONS]
    if missing:
        raise DecisionError(f"{', '.join(missing)}: choose confirm, correct, absent or unknown.")
    answers = []
    for s in shown:
        f = s.field
        action = form[f"action_{f.name}"]
        if action == "unknown":
            answers.append(FieldAnswer(f, action, None, Evidence("none")))
            continue
        if action == "absent" and not f.can_be_absent:
            raise DecisionError(f"{f.label}: every song has a title; it cannot be absent.")
        if action == "confirm" and not s.text:
            raise DecisionError(f"{f.label}: the source has no value to confirm; "
                                "correct it, or mark it absent or unknown.")
        own = form.get(f"citation_{f.name}", "").strip()
        if not own:
            evidence = shared
        elif f.judgement:
            evidence = Evidence("assertion", justification=own)
        else:
            evidence = Evidence("citation", own)
        try:
            evidence.check(ACTIONS[action])
        except DecisionError as e:
            raise DecisionError(f"{f.label}: {e}") from None
        if action == "absent":
            value: Any = {"absent": True}
        elif f.kind == "lyrics":
            value = lyrics_value(s, action, form.get(f"problem_{f.name}", ""),
                                 form.get(f"value_{f.name}", ""))
        elif action == "confirm" and f.kind == "tags":
            value = {"tags": list(s.names)}
        elif action == "confirm":
            value = label_value(f, "\n".join(s.names) if f.kind == "names" else s.text)
        elif f.kind == "tags":
            value = label_value(f, "\n".join(ticked_tags(form, f"tag_{f.name}_")
                                              + split_tags(form.get(f"value_{f.name}", ""))))
        else:
            value = label_value(f, form.get(f"value_{f.name}", ""))
        answers.append(FieldAnswer(f, action, value, evidence))
    return answers


def split_seconds(total: int, parts: int) -> list[int]:
    """`total` over `parts`, as evenly as possible; the shares add up to `total` (AC-12)."""
    base, extra = divmod(total, parts)
    return [base + (1 if i < extra else 0) for i in range(parts)]


def _shared_evidence(form: dict[str, str]) -> Evidence:
    return Evidence(form.get("evidence_kind") or "citation", form.get("citation", ""),
                    form.get("citation_url", ""), form.get("justification", ""))


def _check_not_a_song(form: dict[str, str]) -> Evidence:
    """*Not a song* needs evidence, from the shared box. Raises DecisionError."""
    evidence = _shared_evidence(form)
    try:
        evidence.check("enter")
    except DecisionError as e:
        raise DecisionError(f"Not a song: {e} Use the shared evidence box below.") from None
    return evidence


def _not_a_song(conn: Connection, item_id: int, member, curator_id: int,
                form: dict[str, str], seconds: int, capped: bool, single: bool) -> int:
    evidence = _check_not_a_song(form)
    decision_id = conn.execute(insert(decision).values(
        review_item_id=item_id, curator_id=curator_id, action="enter",
        evidence_kind=evidence.kind, citation=evidence.citation.strip() or None,
        citation_url=evidence.citation_url.strip() or None,
        justification=evidence.justification.strip() or None, seconds_spent=seconds,
        seconds_capped=capped, single_reviewer=single,
    ).returning(decision.c.id)).scalar_one()
    conn.execute(insert(baseline_label).values(
        sample_id=member.sample_id, recording_id=member.recording_id, field="record_kind",
        value={"not_a_song": True}, decision_id=decision_id))
    current = view.current_value(conn, "recording", member.recording_id, "record_kind")
    _insert_value(conn, entity_type="recording", entity_id=member.recording_id,
                  fld="record_kind", value="not_a_song", status="verified",
                  decision_id=decision_id, supersedes=current.id if current else None)
    grade_stage.regrade(conn, [member.recording_id], decision_id)  # left out (design §13)
    return decision_id


def decide(conn: Connection, item_id: int, curator_id: int, form: dict[str, str],
           timer_id: int | None = None) -> list[int]:
    """Record a baseline record's labels, one per row. Raises DecisionError, writing nothing."""
    item = conn.execute(select(review_item).where(review_item.c.id == item_id)
                        .with_for_update()).one_or_none()
    if item is None or item.kind != "baseline":
        raise DecisionError("No such baseline record.")
    if item.state != "open":
        raise DecisionError("This item has already been decided.")
    member = conn.execute(select(baseline_member).where(
        baseline_member.c.review_item_id == item_id)).one()
    not_a_song = form.get("not_a_song") == "1"
    if not_a_song:
        _check_not_a_song(form)  # before anything is written
        answers: list[FieldAnswer] = []
    else:
        answers = parse(form, shown_values(conn, member.recording_id))

    seconds, capped = 0, False
    if timer_id is not None:
        timed = timelog.beat(conn, timer_id, curator_id)
        if timed is not None:
            seconds, capped = timed
    _, params = current_parameter_set(conn)
    single = not params.get("second_review_enabled", False)
    if not_a_song:
        decision_id = _not_a_song(conn, item_id, member, curator_id, form, seconds, capped,
                                  single)
        if timer_id is not None:
            timelog.attach(conn, timer_id, decision_id)
        conn.execute(update(review_item).where(review_item.c.id == item_id)
                     .values(state="done", closed_at=func.now()))
        return [decision_id]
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
