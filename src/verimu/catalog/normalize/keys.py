"""Comparison keys and similarity (design §6, steps 4 and 5).

Text in either script produces one comparable Roman key: Devanagari runs are transliterated
(with schwa deletion), then the whole value goes through the same Roman folding.
"""

import unicodedata

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

from verimu.catalog.normalize.devanagari import to_roman
from verimu.catalog.normalize.roman import fold_roman
from verimu.catalog.normalize.script import script_runs

KEY_VERSION = "keys-1"
"""Recorded with stored keys. Changing any folding rule changes this version."""


def _romanize(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    return "".join(to_roman(run) if deva else run for deva, run in script_runs(text))


def comparison_key(text: str) -> str:
    """The comparison key of a value in Devanagari, Roman or mixed script."""
    return fold_roman(_romanize(text))


def similarity(a: str, b: str) -> float:
    """Similarity of two values' keys, from 0 to 1 (rapidfuzz token-set ratio)."""
    return fuzz.token_set_ratio(comparison_key(a), comparison_key(b)) / 100


def variant_distance(a: str, b: str) -> float:
    """How far apart the spellings are before folding, from 0 to 1 (an audit risk factor,
    FR-44). Devanagari is transliterated without folding, so scripts can be compared."""
    raw_a = " ".join(_romanize(a).lower().split())
    raw_b = " ".join(_romanize(b).lower().split())
    return Levenshtein.normalized_distance(raw_a, raw_b)
