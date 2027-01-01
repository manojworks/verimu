"""Apply the baseline labels to the catalog (spec FR-60 "Label reuse", design §11.2; slice 16;
product owner, 2026-12-31).

Each baseline answer becomes a catalog value, decided by the curator's own baseline decision.
No new decision is made, so no time is counted twice (AC-12) and the value and its label point
at one decision. The labels themselves are never changed.

- *Confirm*, *correct* and *absent* are written as **verified**.
- *Unknown* is written as **unknown**, as *mark unknown* on the item screen does (question 1).
- Lyrics marked wrong with no right text are written as **unknown**, as a *reject* does: a
  wrong text is never settled (question 2).

Names in a label are text. A name resolves to the person or album the source credited when
the comparison keys agree, or to the entry a reviewer's name link chose (design §11.7). An
attribute is applied only when every name in it resolves; *matched by name* is not enough,
since two people can share a name. A name a reviewer could not tell is never applied.

Never overwritten (CLAUDE.md rule 5, FR-47): an attribute that already has a curator decision
is not applied, and each label is applied once, even if a later decision has superseded the
value. So a rerun writes nothing (rule 10).

`plan_song` is a pure function of one song's labels, current values and links.
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Connection, insert, select

from verimu.catalog.model.tables import baseline_label, decision, field_value, field_value_source
from verimu.catalog.normalize import comparison_key as make_key
from verimu.catalog.normalize import detect_script
from verimu.catalog.normalize.categories import Vocabulary
from verimu.catalog.publish import sync
from verimu.catalog.publish.build import Lookup, sha256
from verimu.catalog.review import view
from verimu.catalog.review.decisions import KEYED_KINDS, _insert_value
from verimu.catalog.review.fields import LABEL_METHOD, RECORDING_FIELDS

METHOD_VERSION = "1"
CATALOG_FIELD = {"album": "album", "release_year": "release_year", "singers": "singers",
                 "music_director": "music_director", "lyricist": "lyricist",
                 "actors": "on_screen_performers", "categories": "categories",
                 "lyrics_roman": "lyrics_roman", "lyrics_devanagari": "lyrics_devanagari"}
"""Label field -> catalog field; the title goes to the script its label records."""
NAME_FIELDS = ("singers", "music_director", "lyricist", "actors")
HELD = {"waiting_for_link": "names waiting for a name link",
        "cant_tell": "a reviewer could not tell who a name is",
        "lyrics_changed": "lyrics changed since they were confirmed",
        "decided": "the attribute already has a curator decision",
        "other_script": "pasted lyrics in the other script"}
"""Why a label is not applied (yet). Waiting labels are applied once their link is decided."""


@dataclass(frozen=True)
class LabelRow:
    id: int
    field: str
    value: Any
    action: str
    """The label's decision: accept (confirm), enter (correct, absent) or unknown."""
    decision_id: int


@dataclass(frozen=True)
class Current:
    id: int
    value: Any
    decision_id: int | None


@dataclass(frozen=True)
class Write:
    recording_id: int
    label_field: str
    field: str
    value: Any
    status: str
    decision_id: int
    supersedes: int | None
    copy_sources: bool
    """The value equals the current one, so it keeps that value's source links (AC-06)."""


@dataclass(frozen=True)
class Held:
    recording_id: int
    label_field: str
    reason: str
    detail: str = ""

    def describe(self) -> str:
        return f"recording {self.recording_id} {self.label_field}" + (
            f": {self.detail}" if self.detail else "")


@dataclass
class Plan:
    songs: int = 0
    writes: list[Write] = field(default_factory=list)
    held: list[Held] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.writes

    def report(self) -> dict[str, Any]:
        by_field: dict[str, int] = {}
        by_status: dict[str, int] = {}
        for w in self.writes:
            by_field[w.label_field] = by_field.get(w.label_field, 0) + 1
            by_status[w.status] = by_status.get(w.status, 0) + 1
        return {"songs": self.songs, "applied": len(self.writes),
                "by_field": dict(sorted(by_field.items())),
                "by_status": dict(sorted(by_status.items())),
                "held": {r: [h.describe() for h in self.held if h.reason == r]
                         for r in HELD}}


_WAITING, _CANT_TELL = "waiting_for_link", "cant_tell"


def _resolve(lookup: Lookup, rid: int, label_field: str, name: str,
             credited: list[int]) -> tuple[str, int | None]:
    """("ok", id), ("cant_tell", None) or ("waiting_for_link", None)."""
    key = make_key(name)
    linked = lookup.name_link(rid, label_field, key or name.casefold())
    if linked is not None:
        return ("ok", linked.entity_id) if linked.entity_id is not None else (_CANT_TELL, None)
    for cid in credited:
        known = (lookup.album_name(cid) if label_field == "album"
                 else lookup.person_name(cid))
        if known and key and make_key(known) == key:
            return "ok", cid
    return _WAITING, None


def _ids(value: Any, key: str) -> list[int]:
    if isinstance(value, dict):
        v = value.get(key)
        return [i for i in (v if isinstance(v, list) else [v]) if isinstance(i, int)]
    return []


def _present(c: Current | None) -> bool:
    return c is not None and c.value not in (None, "", [], {})


def _target(label: LabelRow, current: dict[str, Current]) -> str:
    if label.field == "title":
        script = label.value.get("script") if isinstance(label.value, dict) else None
        if script in ("roman", "devanagari"):
            return f"title_{script}"
        # An unknown title: the script the baseline screen showed (Roman, else Devanagari).
        return "title_roman" if _present(current.get("title_roman")) else "title_devanagari"
    return CATALOG_FIELD[label.field]


def _value(label: LabelRow, target: str, cur: Current | None, lookup: Lookup, rid: int,
           vocabulary: Vocabulary) -> tuple[str, Any, str]:
    """(outcome, value, status): outcome is "ok" or a HELD reason."""
    v = label.value
    if label.action == "unknown":
        return "ok", None, "unknown"
    if isinstance(v, dict) and v.get("absent") is True:
        return "ok", {"absent": True}, "verified"
    f = label.field
    if f == "title":
        return "ok", v["text"], "verified"
    if f == "release_year":
        return "ok", v, "verified"
    if f == "categories":
        return "ok", vocabulary.normalize(v.get("tags", [])), "verified"
    if f == "album":
        outcome, aid = _resolve(lookup, rid, f, v["text"], _ids(cur and cur.value, "album_id"))
        detail = v["text"]
        return (outcome, {"album_id": aid}, "verified") if outcome == "ok" else (
            outcome, detail, "")
    if f in NAME_FIELDS:
        credited = _ids(cur and cur.value, "persons")
        ids, waiting = [], []
        for name in v.get("names", []):
            outcome, pid = _resolve(lookup, rid, f, name, credited)
            if outcome == _CANT_TELL:
                return _CANT_TELL, name, ""
            if outcome == _WAITING:
                waiting.append(name)
            else:
                ids.append(pid)
        if waiting:
            return _WAITING, ", ".join(waiting), ""
        return "ok", {"persons": list(dict.fromkeys(ids)), "order_status": "unspecified"}, \
            "verified"
    # Lyrics.
    text = cur.value.strip() if cur is not None and isinstance(cur.value, str) else ""
    if v.get("verdict") == "right":
        if text and sha256(text) == v.get("sha256"):
            return "ok", cur.value, "verified"
        return "lyrics_changed", "", ""
    pasted = v.get("text")
    if isinstance(pasted, str) and pasted.strip():
        return "ok", pasted.strip(), "verified"
    return "ok", None, "unknown"  # wrong, and the right text is not known (question 2)


def _same(f: str, value: Any, cur: Current, vocabulary: Vocabulary) -> bool:
    """Whether the written value says what the current value says."""
    c = cur.value
    if f == "title":
        return isinstance(c, str) and " ".join(c.split()) == value
    if f == "categories":
        return isinstance(c, list) and sorted(vocabulary.normalize(c)) == sorted(value)
    if f == "album":
        return isinstance(value, dict) and "album_id" in value \
            and _ids(c, "album_id") == [value["album_id"]]
    if f in NAME_FIELDS:
        return isinstance(value, dict) and "persons" in value \
            and _ids(c, "persons") == value["persons"]
    return c == value


def plan_song(rid: int, labels: list[LabelRow], current: dict[str, Current],
              applied: set[int], lookup: Lookup, vocabulary: Vocabulary
              ) -> tuple[list[Write], list[Held]]:
    """The values one song's labels give, and the labels held back, in label order."""
    writes: list[Write] = []
    held: list[Held] = []
    for label in sorted(labels, key=lambda x: x.id):
        if label.decision_id in applied or label.field not in ("title", *CATALOG_FIELD):
            continue  # applied once (rule 10); record_kind is applied when decided (FR-16)
        v = label.value
        if (label.field.startswith("lyrics_") and isinstance(v, dict)
                and isinstance(v.get("text"), str) and v["text"].strip()
                and v.get("text_script") not in (None, label.field.removeprefix("lyrics_"))):
            held.append(Held(rid, label.field, "other_script"))
            continue
        target = _target(label, current)
        cur = current.get(target)
        if cur is not None and cur.decision_id is not None:
            held.append(Held(rid, label.field, "decided"))
            continue
        outcome, value, status = _value(label, target, cur, lookup, rid, vocabulary)
        if outcome != "ok":
            held.append(Held(rid, label.field, outcome, value or ""))
            continue
        same = (cur is not None and status == "verified"
                and _same(label.field, value, cur, vocabulary))
        writes.append(Write(rid, label.field, target, cur.value if same else value, status,
                            label.decision_id, cur.id if cur is not None else None, same))
    return writes, held


# The database --------------------------------------------------------------------------------

def load_labels(conn: Connection, ids: list[int]) -> dict[int, list[LabelRow]]:
    out: dict[int, list[LabelRow]] = {rid: [] for rid in ids}
    if not ids:
        return out
    for r in conn.execute(
            select(baseline_label.c.id, baseline_label.c.recording_id, baseline_label.c.field,
                   baseline_label.c.value, decision.c.action, baseline_label.c.decision_id)
            .join(decision, decision.c.id == baseline_label.c.decision_id)
            .where(baseline_label.c.recording_id.in_(ids)).order_by(baseline_label.c.id)):
        out[r.recording_id].append(LabelRow(r.id, r.field, r.value, r.action, r.decision_id))
    return out


def applied_decisions(conn: Connection, decision_ids: list[int]) -> set[int]:
    """Label decisions that already carry a catalog value."""
    if not decision_ids:
        return set()
    return set(conn.execute(select(field_value.c.decision_id).distinct().where(
        field_value.c.decision_id.in_(decision_ids))).scalars())


def plan(conn: Connection, vocabulary: Vocabulary) -> Plan:
    """What applying every done baseline song's labels would write."""
    ids = sorted(sync.reviewed_songs(conn))
    labels = load_labels(conn, ids)
    applied = applied_decisions(conn, [x.decision_id for ls in labels.values() for x in ls])
    lookup = sync.DbLookup(conn)
    out = Plan(songs=len(ids))
    for rid in ids:
        current = {f: Current(r.id, r.value, r.decision_id)
                   for f, r in view.current_values(conn, "recording", rid).items()}
        writes, held = plan_song(rid, labels[rid], current, applied, lookup, vocabulary)
        out.writes += writes
        out.held += held
    return out


def write(conn: Connection, p: Plan) -> list[int]:
    """Write the planned values; returns the recordings touched."""
    for w in p.writes:
        kind = RECORDING_FIELDS[w.field].kind
        script = detect_script(w.value) if isinstance(w.value, str) else None
        value_id = _insert_value(
            conn, entity_type="recording", entity_id=w.recording_id, fld=w.field,
            value=w.value, status=w.status, decision_id=w.decision_id,
            supersedes=w.supersedes, script=script.value if script else None,
            keyed=kind in KEYED_KINDS and w.status == "verified", method=LABEL_METHOD,
            method_version=METHOD_VERSION)
        if w.copy_sources and w.supersedes is not None:
            links = conn.execute(select(field_value_source).where(
                field_value_source.c.field_value_id == w.supersedes)).all()
            if links:
                conn.execute(insert(field_value_source), [
                    {"field_value_id": value_id, "source_record_id": r.source_record_id,
                     "role": r.role} for r in links])
    return sorted({w.recording_id for w in p.writes})
