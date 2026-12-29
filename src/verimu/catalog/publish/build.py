"""One published song from its catalog values and baseline labels (music player plan §5.2).

No database here: the catalog is read through `Lookup`, so every rule is unit-tested.

For each attribute, the first that applies:
1. a curator decision on the catalog value (origin `decision`);
2. the baseline label, if the answer is confirm, correct or absent (origin `label`);
3. the current catalog value (origin `source`, shown as not reviewed).

Names in a label are text (labels never create catalog people or films, spec FR-60). Each is
linked in three steps: the person (or film) already credited, if the comparison keys agree;
else the one catalog person with that key, reported as *matched by name*; else a published
person known only by the name, not linked (product owner, 2026-12-26). A reviewer's name link
(design §11.7; slice 15) comes before all three: the person or album they chose (step
`decision`), or the name as typed when they could not tell (step `unknown`).
"""

import hashlib
import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Protocol

from verimu.catalog.normalize import comparison_key as make_key
from verimu.catalog.normalize.categories import Vocabulary

ROLES = (("singers", "singers", "singer"), ("music_director", "music_director", "music_director"),
         ("lyricist", "lyricist", "lyricist"), ("on_screen_performers", "actors", "actor"))
"""(catalog field, label field, published role)."""
SCRIPTS = ("roman", "devanagari")
ANSWERS = {"accept": "confirm", "unknown": "unknown"}
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")


def sha256(text: str) -> str:
    """As the baseline screen hashes the lyrics it shows (baseline.text_sha256)."""
    return hashlib.sha256(text.strip().encode()).hexdigest()


def split_script(name: str) -> tuple[str | None, str | None]:
    """(Roman form, Devanagari form) of one name."""
    return (None, name) if _DEVANAGARI.search(name) else (name, None)


@dataclass(frozen=True)
class Decided:
    evidence_kind: str
    at: datetime


@dataclass(frozen=True)
class CatalogValue:
    value: Any
    decision: Decided | None = None
    """Set when a curator decision made this value verified."""


@dataclass(frozen=True)
class Label:
    value: Any
    action: str
    evidence_kind: str
    at: datetime


class Lookup(Protocol):
    def person_name(self, person_id: int) -> str | None: ...
    def persons_named(self, key: str) -> list[int]: ...
    def album_name(self, album_id: int) -> str | None: ...
    def albums_named(self, key: str) -> list[int]: ...
    def album_type(self, album_id: int) -> str | None: ...
    def name_link(self, recording_id: int, field: str, key: str) -> "Linked | None": ...


@dataclass(frozen=True)
class Linked:
    """A reviewer's name link: `entity_id` is None when they could not tell."""
    entity_id: int | None


@dataclass(frozen=True)
class Ref:
    """A published person or film: linked to a catalog id, or known only by its name."""
    catalog_id: int | None
    name: str
    key: str
    step: str
    """decision, source, credited, by_name, unlinked, or unknown (a reviewer could not
    tell)."""
    album_type: str | None = None

    def as_json(self) -> dict[str, Any]:
        return {"name": self.name, "catalog_id": self.catalog_id, "step": self.step}


@dataclass(frozen=True)
class Lyrics:
    script: str
    text: str | None
    verdict: str
    problem: str | None = None


@dataclass(frozen=True)
class Attribute:
    origin: str
    answer: str | None
    evidence_kind: str | None
    decided_at: datetime | None
    value: Any
    matches: Any = None
    source_value: Any = None
    """The catalog's value, when the curator corrected it (the internal view's "What the
    curator changed", plan §7.1)."""


@dataclass
class Song:
    id: int
    reviewed_at: datetime
    title_en: str | None = None
    title_dn: str | None = None
    film: Ref | None = None
    release_year: int | None = None
    credits: list[tuple[str, int, Ref]] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    lyrics: list[Lyrics] = field(default_factory=list)
    attributes: dict[str, Attribute] = field(default_factory=dict)
    keys: str = ""
    title_keys: str = ""
    views: int | None = None
    list_score: int | None = None

    @property
    def lyrics_text(self) -> str:
        return "\n".join(x.text for x in self.lyrics if x.text)


@dataclass(frozen=True)
class SongInput:
    recording_id: int
    reviewed_at: datetime
    catalog: dict[str, CatalogValue]
    labels: dict[str, Label]
    views: int | None = None
    list_score: int | None = None


@dataclass(frozen=True)
class _Choice:
    origin: str
    value: Any
    evidence_kind: str | None
    at: datetime | None


def answer(label: Label | None) -> str | None:
    if label is None:
        return None
    if label.action == "enter":
        return "absent" if _absent(label.value) else "correct"
    return ANSWERS.get(label.action)


def _absent(value: Any) -> bool:
    return isinstance(value, dict) and value.get("absent") is True


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _pick(song: SongInput, catalog_field: str, label: Label | None,
          label_applies: bool = True) -> _Choice:
    cv = song.catalog.get(catalog_field)
    if cv is not None and cv.decision is not None:
        return _Choice("decision", cv.value, cv.decision.evidence_kind, cv.decision.at)
    if label is not None and label.action in ("accept", "enter") and label_applies:
        return _Choice("label", label.value, label.evidence_kind, label.at)
    return _Choice("source", cv.value if cv is not None else None, None, None)


def _attribute(c: _Choice, label: Label | None, value: Any, matches: Any = None) -> Attribute:
    return Attribute(c.origin, answer(label), c.evidence_kind, c.at, value, matches)


def _person(lookup: Lookup, person_id: int, step: str) -> Ref | None:
    name = lookup.person_name(person_id)
    return Ref(person_id, name, make_key(name), step) if name else None


def _link_person(lookup: Lookup, name: str, credited: list[int], recording_id: int,
                 label_field: str) -> Ref:
    key = make_key(name)
    linked = lookup.name_link(recording_id, label_field, key or name.casefold())
    if linked is not None:
        if linked.entity_id is None:
            return Ref(None, name, key or name.casefold(), "unknown")
        return Ref(linked.entity_id, lookup.person_name(linked.entity_id) or name,
                   key, "decision")
    for pid in credited:
        known = lookup.person_name(pid)
        if known and key and make_key(known) == key:
            return Ref(pid, known, key, "credited")
    found = lookup.persons_named(key) if key else []
    if len(found) == 1:
        return Ref(found[0], lookup.person_name(found[0]) or name, key, "by_name")
    return Ref(None, name, key or name.casefold(), "unlinked")


def _film(lookup: Lookup, album_id: int, step: str) -> Ref | None:
    name = lookup.album_name(album_id)
    return (Ref(album_id, name, make_key(name), step, lookup.album_type(album_id))
            if name else None)


def _link_film(lookup: Lookup, name: str, credited: int | None, recording_id: int) -> Ref:
    key = make_key(name)
    linked = lookup.name_link(recording_id, "album", key or name.casefold())
    if linked is not None:
        if linked.entity_id is None:
            return Ref(None, name, key or name.casefold(), "unknown")
        aid = linked.entity_id
        return Ref(aid, lookup.album_name(aid) or name, key, "decision", lookup.album_type(aid))
    if credited is not None:
        known = lookup.album_name(credited)
        if known and key and make_key(known) == key:
            return Ref(credited, known, key, "credited", lookup.album_type(credited))
    found = lookup.albums_named(key) if key else []
    if len(found) == 1:
        return Ref(found[0], lookup.album_name(found[0]) or name, key, "by_name",
                   lookup.album_type(found[0]))
    return Ref(None, name, key or name.casefold(), "unlinked")


def _ids(value: Any, key: str) -> list[int]:
    if isinstance(value, dict):
        v = value.get(key)
        return [i for i in (v if isinstance(v, list) else [v]) if isinstance(i, int)]
    return []


def build(song: SongInput, lookup: Lookup, vocabulary: Vocabulary) -> Song:
    """The published song. An attribute the curator corrected also carries the value the
    catalog alone would publish, as `source_value`."""
    out = _build(song, lookup, vocabulary)
    corrected = [a for a, v in out.attributes.items() if v.answer == "correct"]
    if corrected:
        source = _build(replace(song, labels={}), lookup, vocabulary)
        for a in corrected:
            out.attributes[a] = replace(out.attributes[a],
                                        source_value=source.attributes[a].value)
    return out


def _keys(names: list[str | None]) -> str:
    return " | ".join(dict.fromkeys(k for k in (make_key(n) for n in names if n) if k))


def _build(song: SongInput, lookup: Lookup, vocabulary: Vocabulary) -> Song:
    out = Song(song.recording_id, song.reviewed_at, views=song.views,
               list_score=song.list_score)
    labels = song.labels

    # Title: the label holds one script; the other comes from the catalog.
    lab = labels.get("title")
    lab_script = lab.value.get("script") if lab and isinstance(lab.value, dict) else None
    choices = {}
    for script, catalog_field in (("roman", "title_roman"), ("devanagari", "title_devanagari")):
        c = _pick(song, catalog_field, lab, lab_script == script)
        choices[script] = c
        text = _text(c.value.get("text")) if c.origin == "label" else _text(c.value)
        if script == "roman":
            out.title_en = text
        else:
            out.title_dn = text
    c = choices["devanagari" if lab_script == "devanagari" else "roman"]
    out.attributes["title"] = _attribute(c, lab, {"en": out.title_en, "dn": out.title_dn})

    # Film.
    lab = labels.get("album")
    c = _pick(song, "album", lab)
    matches = None
    if c.origin == "label":
        if not _absent(c.value) and _text((c.value or {}).get("text")):
            credited = _ids((song.catalog.get("album") or CatalogValue(None)).value, "album_id")
            out.film = _link_film(lookup, _text(c.value["text"]), next(iter(credited), None),
                                  song.recording_id)
            matches = [out.film.as_json()]
    else:
        album_ids = _ids(c.value, "album_id")
        out.film = _film(lookup, album_ids[0], c.origin) if album_ids else None
    out.attributes["album"] = _attribute(c, lab, out.film.as_json() if out.film else None,
                                         matches)

    # Release year.
    lab = labels.get("release_year")
    c = _pick(song, "release_year", lab)
    out.release_year = c.value if isinstance(c.value, int) else None
    out.attributes["release_year"] = _attribute(c, lab, out.release_year)

    # Credits.
    for catalog_field, label_field, role in ROLES:
        lab = labels.get(label_field)
        c = _pick(song, catalog_field, lab)
        refs: list[Ref] = []
        matches = None
        if c.origin == "label":
            if not _absent(c.value):
                credited = _ids((song.catalog.get(catalog_field) or CatalogValue(None)).value,
                                "persons")
                refs = [_link_person(lookup, n, credited, song.recording_id, label_field)
                        for n in (c.value or {}).get("names", []) if _text(n)]
                matches = [r.as_json() for r in refs]
        else:
            refs = [r for r in (_person(lookup, i, c.origin) for i in _ids(c.value, "persons"))
                    if r is not None]
        out.credits += [(role, i, r) for i, r in enumerate(refs, start=1)]
        out.attributes[label_field] = _attribute(c, lab, [r.as_json() for r in refs], matches)

    # Categories, under the category list's names (FR-25).
    lab = labels.get("categories")
    c = _pick(song, "categories", lab)
    if c.origin == "label":
        tags = [] if _absent(c.value) else (c.value or {}).get("tags", [])
    else:
        tags = c.value if isinstance(c.value, list) else []
    out.categories = vocabulary.normalize(tags)
    out.attributes["categories"] = _attribute(c, lab, out.categories)

    # Lyrics, per script.
    for script in SCRIPTS:
        fld = f"lyrics_{script}"
        lab = labels.get(fld)
        c = _pick(song, fld, lab)
        catalog_text = _text((song.catalog.get(fld) or CatalogValue(None)).value)
        row: Lyrics | None = None
        if c.origin == "decision":
            row = Lyrics(script, catalog_text, "right") if catalog_text else None
        elif c.origin == "label" and not _absent(c.value):
            v = c.value or {}
            if v.get("verdict") == "right":
                if catalog_text and sha256(catalog_text) == v.get("sha256"):
                    row = Lyrics(script, catalog_text, "right")
                else:  # the text changed since the curator confirmed it
                    c = _Choice("source", None, None, None)
                    row = Lyrics(script, catalog_text, "not_reviewed") if catalog_text else None
            else:
                row = Lyrics(script, _text(v.get("text")), "wrong", v.get("problem"))
        elif c.origin == "source" and catalog_text:
            row = Lyrics(script, catalog_text, "not_reviewed")
        if row is not None:
            out.lyrics.append(row)
        value = None if row is None else {
            "verdict": row.verdict, "problem": row.problem,
            "sha256": sha256(row.text) if row.text else None}
        out.attributes[fld] = _attribute(c, lab, value)

    names = [out.title_en, out.title_dn, out.film.name if out.film else None]
    names += [r.name for _, _, r in out.credits] + out.categories
    out.keys = _keys(names)
    out.title_keys = _keys([out.title_en, out.title_dn])
    return out
