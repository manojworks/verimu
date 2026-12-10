"""Script detection by Unicode block (design §6, step 1)."""

import unicodedata
from enum import StrEnum


class Script(StrEnum):
    DEVANAGARI = "devanagari"
    ROMAN = "roman"
    MIXED = "mixed"


def is_devanagari(ch: str) -> bool:
    return "\u0900" <= ch <= "\u097f"


def is_roman(ch: str) -> bool:
    """Basic Latin and Latin-1 letters (with their accented forms)."""
    return ch.isalpha() and ch <= "\u024f"


def detect_script(text: str) -> Script | None:
    """The script of a value's letters: Devanagari, Roman or mixed. None if it has no letters
    from either script (for example only digits, or only another script)."""
    text = unicodedata.normalize("NFC", text)
    deva = any(is_devanagari(ch) and unicodedata.category(ch)[0] in "LM" for ch in text)
    roman = any(is_roman(ch) for ch in text)
    if deva and roman:
        return Script.MIXED
    if deva:
        return Script.DEVANAGARI
    if roman:
        return Script.ROMAN
    return None


def script_runs(text: str) -> list[tuple[bool, str]]:
    """Split text into runs: (True, devanagari_run) or (False, other_run)."""
    runs: list[tuple[bool, str]] = []
    for ch in text:
        deva = is_devanagari(ch)
        if runs and runs[-1][0] == deva:
            runs[-1] = (deva, runs[-1][1] + ch)
        else:
            runs.append((deva, ch))
    return runs
