"""The category list (spec FR-25, design §6.1).

One list of category names for curators and for users of the golden data (product owner,
2026-12-25). `config/categories.yaml` names each category and the source tags merged into
it; a second group of tags (remix, title song, awards and the like) is kept as it is and
shown to curators beside the categories. A tag on neither list is kept as typed.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

DEFAULT_PATH = Path(__file__).resolve().parents[4] / "config" / "categories.yaml"
METHOD = "category_list"
_SONGS = re.compile(r"\s+songs?$")


class VocabularyError(ValueError):
    pass


def match_key(tag: str) -> str:
    """Case, spacing and a trailing "song" or "songs" do not matter."""
    t = " ".join(tag.split()).casefold()
    return _SONGS.sub("", t) if _SONGS.sub("", t) else t


@dataclass(frozen=True)
class Vocabulary:
    version: int
    categories: tuple[str, ...]
    """Category names, in the order curators see them."""
    tags: tuple[str, ...]
    """Tags kept as they are and shown in their own group."""
    synonyms: dict[str, str]
    """Match key -> name, for categories and kept tags."""
    prefixes: tuple[tuple[str, str], ...]
    """(key prefix, category): a tag whose key starts with the prefix is that category."""

    @property
    def names(self) -> tuple[str, ...]:
        return self.categories + self.tags

    def name_of(self, tag: str) -> str | None:
        """The list's name for a tag, or None when the list does not know it."""
        key = match_key(tag)
        if not key:
            return None
        if key in self.synonyms:
            return self.synonyms[key]
        for prefix, name in self.prefixes:
            if key == prefix or key.startswith(prefix + " ") or key.startswith(prefix + "-"):
                return name
        return None

    def normalize(self, tags: Iterable[str]) -> list[str]:
        """The tags under the list's names, once each: categories and kept tags in list order,
        then unknown tags as typed (spacing tidied) in their first order."""
        known, unknown = set(), []
        for t in tags:
            if not isinstance(t, str) or not t.strip():
                continue
            name = self.name_of(t)
            if name is not None:
                known.add(name)
            else:
                tidy = " ".join(t.split())
                if match_key(tidy) not in {match_key(u) for u in unknown}:
                    unknown.append(tidy)
        return [n for n in self.names if n in known] + unknown

    def unknown(self, tags: Iterable[str]) -> list[str]:
        return [t for t in self.normalize(tags) if t not in self.names]


def parse(data: dict) -> Vocabulary:
    try:
        version = int(data["version"])
        entries = data["categories"]
        kept = [str(t) for t in data.get("tags") or []]
    except (KeyError, TypeError, ValueError) as e:
        raise VocabularyError(f"The category list needs version and categories: {e}") from None
    synonyms: dict[str, str] = {}
    prefixes: list[tuple[str, str]] = []
    categories: list[str] = []

    def add(tag: str, name: str) -> None:
        key = match_key(tag)
        if synonyms.get(key, name) != name:
            raise VocabularyError(f'"{tag}" is listed under both {synonyms[key]} and {name}.')
        synonyms[key] = name

    for e in entries:
        name = str(e["name"])
        categories.append(name)
        add(name, name)
        for tag in e.get("from") or []:
            add(str(tag), name)
        prefixes += [(match_key(str(p)), name) for p in e.get("prefixes") or []]
    for tag in kept:
        add(tag, tag)
    return Vocabulary(version, tuple(categories), tuple(kept), synonyms, tuple(prefixes))


@lru_cache
def load(path: Path = DEFAULT_PATH) -> Vocabulary:
    with path.open(encoding="utf-8") as f:
        return parse(yaml.safe_load(f))
