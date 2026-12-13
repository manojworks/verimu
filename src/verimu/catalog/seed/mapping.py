"""The reviewed column-to-field mapping (config/source_mapping.yaml; design §4, §5.6)."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

TEXT_FIELDS = ("title_roman", "title_devanagari", "album")
LIST_FIELDS = ("singers", "music_director", "lyricist", "on_screen_performers")
CREDIT_FIELDS = LIST_FIELDS
SCRIPT_ACTIONS = ("propose", "propose_and_flag", "skip")


class MappingError(ValueError):
    """The mapping file is missing, unreviewed or malformed."""


@dataclass(frozen=True)
class Mapping:
    version: int
    song_table: str
    columns: dict[str, str]
    """Catalog field -> source column."""
    title_devanagari_rules: dict[str, str]
    """Detected script (devanagari, mixed, roman, none) -> propose, propose_and_flag or skip."""
    categories_column: str | None
    lyrics_cross_check: dict[str, str]
    """Script (roman, devanagari) -> database column holding the same text as the files."""
    provenance_column: str | None
    raw: dict[str, Any] = field(repr=False, default_factory=dict)

    @property
    def method_version(self) -> str:
        return f"mapping-{self.version}"


def load_mapping(path: Path, require_reviewed: bool = True) -> Mapping:
    if not path.exists():
        raise MappingError(f"No mapping file at {path}: run `verimu catalog survey pg` first.")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if require_reviewed and raw.get("reviewed") is not True:
        raise MappingError(f"{path} has not been reviewed: set reviewed: true after review.")
    try:
        fields = raw["fields"]
        columns = {name: spec["column"] for name, spec in fields.items()
                   if name != "categories"}
        rules = fields.get("title_devanagari", {}).get("script_rules", {
            "devanagari": "propose", "mixed": "propose", "roman": "propose", "none": "skip"})
        for script in ("devanagari", "mixed", "roman", "none"):
            if rules.get(script) not in SCRIPT_ACTIONS:
                raise MappingError(f"title_devanagari.script_rules.{script} must be one of "
                                   f"{', '.join(SCRIPT_ACTIONS)}.")
        lyrics = raw.get("lyrics", {})
        if lyrics and lyrics.get("master") != "lyrics_files":
            raise MappingError("Only lyrics.master: lyrics_files is supported.")
        return Mapping(
            version=int(raw["version"]),
            song_table=raw["song_table"],
            columns=columns,
            title_devanagari_rules=rules,
            categories_column=fields.get("categories", {}).get("column"),
            lyrics_cross_check=dict(lyrics.get("cross_check", {})),
            provenance_column=(raw.get("provenance") or {}).get("column"),
            raw=raw,
        )
    except (KeyError, TypeError) as e:
        raise MappingError(f"{path} is missing {e}.") from e
