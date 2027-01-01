"""The recording fields the curator app knows (spec §5), and how each is entered."""

from dataclasses import dataclass
from enum import StrEnum


class Kind(StrEnum):
    TEXT = "text"          # a single line of text
    LONG_TEXT = "long"     # lyrics
    YEAR = "year"
    ALBUM = "album"        # {"album_id": id}
    CREDITS = "credits"    # {"persons": [ids], "order_status": ...}
    TAGS = "tags"          # ["tag", ...]
    CHOICE = "choice"      # one of FieldSpec.choices


@dataclass(frozen=True)
class FieldSpec:
    name: str
    label: str
    kind: Kind
    core: bool
    choices: tuple[str, ...] = ()


RECORDING_FIELDS: dict[str, FieldSpec] = {f.name: f for f in (
    FieldSpec("title_roman", "Title (Roman)", Kind.TEXT, True),
    FieldSpec("title_devanagari", "Title (Devanagari)", Kind.TEXT, True),
    FieldSpec("album", "Film / album", Kind.ALBUM, True),
    FieldSpec("release_year", "Release year", Kind.YEAR, True),
    FieldSpec("singers", "Singers", Kind.CREDITS, True),
    FieldSpec("music_director", "Music director", Kind.CREDITS, True),
    FieldSpec("lyricist", "Lyricist", Kind.CREDITS, True),
    FieldSpec("on_screen_performers", "On-screen performers", Kind.CREDITS, False),
    FieldSpec("lyrics_roman", "Lyrics (Roman)", Kind.LONG_TEXT, False),
    FieldSpec("lyrics_devanagari", "Lyrics (Devanagari)", Kind.LONG_TEXT, False),
    FieldSpec("categories", "Categories (subjective)", Kind.TAGS, False),
    FieldSpec("source_page", "Scraped from", Kind.TEXT, False),
    FieldSpec("record_kind", "Is it a song?", Kind.CHOICE, False,
              choices=("song", "not_a_song")),
)}

RECORD_KINDS = {"song": "A song", "not_a_song": "Not a song"}
"""`record_kind` (product owner, 2026-12-25): a curator may decide, with evidence, that a
record is not a song (a list page, an empty record, a stub). No value means a song. A record
that is not a song is left out of focus-set versions, grading and the export; nothing is
deleted, and a later decision can restore it."""

ABSENT_NAMES = {"album": "film or album", "release_year": "release year", "singers": "singers",
                "music_director": "music director", "lyricist": "lyricist",
                "on_screen_performers": "on-screen performers", "categories": "categories",
                "lyrics_roman": "Roman lyrics", "lyrics_devanagari": "Devanagari lyrics"}
"""What *mark absent* says a song has none of (spec FR-15): every text attribute but the
title (product owner, 2026-12-30: name the attribute, so it never reads as dropping the
song)."""


def absent_text(fld: str) -> str:
    return f"this song has no {ABSENT_NAMES.get(fld, fld.replace('_', ' '))}"


LABEL_METHOD = "baseline_apply"
"""The method of a catalog value applied from a baseline label (spec FR-60; slice 16). Its
decision is the label's own; the publish reads such a value as the label (design §11.2)."""

ALBUM_TYPES = ("film_soundtrack", "non_film_album", "single")
PERSON_KINDS = ("individual", "group")
ORDER_STATUSES = ("credited", "unspecified")
YEAR_RANGE = (1900, 2100)
