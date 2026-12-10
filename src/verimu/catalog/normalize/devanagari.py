"""Devanagari normalization and transliteration for comparison keys (design §6, steps 2 and 4).

Everything here serves the comparison key only. Displayed values keep their original form.
"""

import re
import unicodedata

from indic_transliteration import sanscript

VIRAMA = "\u094d"
NUKTA = "\u093c"
ANUSVARA = "\u0902"
CHANDRABINDU = "\u0901"
VISARGA = "\u0903"
NA = "\u0928"

# Precomposed nukta letters -> base letters (qa khha ghha za dddha rha fa yya).
_NUKTA_FOLD = str.maketrans({
    "\u0958": "\u0915", "\u0959": "\u0916", "\u095a": "\u0917", "\u095b": "\u091c",
    "\u095c": "\u0921", "\u095d": "\u0922", "\u095e": "\u092b", "\u095f": "\u092f",
})
# Nukta, zero-width non-joiner and joiner, danda and double danda.
_REMOVE = {NUKTA, "\u200c", "\u200d", "\u0964", "\u0965"}
# Nasal half-consonants (nga, nya, nna, na, ma + virama) before another consonant fold into
# the anusvara. A doubled nasal (the mm of Mohammad, nn) is a geminate and stays.
_NASAL_HALF = re.compile(
    "([\u0919\u091e\u0923\u0928\u092e])\u094d(?!\\1)(?=[\u0915-\u0939])"
)
# Devanagari ja + virama + nya (jnya) is pronounced and written "gy" in Hindi (gyan).
_JNYA = "\u091c\u094d\u091e"
_GYA = "\u0917\u094d\u092f"
_DEVANAGARI_DIGITS = str.maketrans(
    "\u0966\u0967\u0968\u0969\u096a\u096b\u096c\u096d\u096e\u096f", "0123456789"
)


def _is_consonant(ch: str) -> bool:
    return "\u0915" <= ch <= "\u0939" or "\u0978" <= ch <= "\u097f"


def _is_matra(ch: str) -> bool:
    return "\u093e" <= ch <= "\u094c" or ch in "\u0962\u0963"


def _is_independent_vowel(ch: str) -> bool:
    return "\u0904" <= ch <= "\u0914" or ch in "\u0960\u0961"


def normalize_devanagari(text: str) -> str:
    """NFC; fold nukta forms, chandrabindu and nasal half-consonants; drop joiners and dandas."""
    text = unicodedata.normalize("NFC", text).translate(_NUKTA_FOLD)
    text = "".join(ch for ch in text if ch not in _REMOVE)
    text = text.replace(CHANDRABINDU, ANUSVARA)
    text = _NASAL_HALF.sub(ANUSVARA, text)
    text = text.replace(_JNYA, _GYA)
    return text.translate(_DEVANAGARI_DIGITS)


def _units(word: str) -> list[dict]:
    """Split a Devanagari word into units: a consonant with its vowel sign, or a vowel."""
    units: list[dict] = []
    for ch in word:
        if _is_consonant(ch):
            units.append({"text": ch, "kind": "C", "vowel": "schwa", "signs": ""})
        elif _is_independent_vowel(ch):
            units.append({"text": ch, "kind": "V", "vowel": "explicit", "signs": ""})
        elif units and ch == VIRAMA and units[-1]["kind"] == "C":
            units[-1]["text"] += ch
            units[-1]["vowel"] = "none"
        elif units and _is_matra(ch) and units[-1]["kind"] == "C":
            units[-1]["text"] += ch
            units[-1]["vowel"] = "explicit"
        elif units and ch in (ANUSVARA, VISARGA):
            units[-1]["signs"] += ch
        else:
            units.append({"text": ch, "kind": "other", "vowel": "none", "signs": ""})
    return units


def _has_vowel(unit: dict) -> bool:
    return unit["kind"] in ("C", "V") and unit["vowel"] != "none"


def delete_schwas(word: str) -> str:
    """Hindi schwa deletion, so the key matches how the word is said and romanized.

    Right to left: the word-final inherent vowel is dropped, and a medial one is dropped in
    the context vowel-consonant-[a]-consonant-vowel, unless the syllable before it carries an
    anusvara or visarga. A consonant that carries an anusvara or visarga keeps its vowel.
    For example मंगेशकर becomes mangeshkar, not mangeshakara.
    """
    units = _units(word)
    for i in range(len(units) - 1, -1, -1):
        u = units[i]
        if u["kind"] != "C" or u["vowel"] != "schwa" or u["signs"]:
            continue
        is_last = i == len(units) - 1
        prev_ok = i > 0 and _has_vowel(units[i - 1])
        if is_last:
            # Keep it after a conjunct (मित्र = mitra) and in one-syllable words (न = na).
            if prev_ok:
                u["vowel"] = "none"
        elif (prev_ok and not units[i - 1]["signs"]
              and units[i + 1]["kind"] == "C" and _has_vowel(units[i + 1])):
            # After a nasalized syllable the vowel stays (zindagi, not zindgi).
            u["vowel"] = "none"
    out = []
    for u in units:
        text = u["text"] + (VIRAMA if u["kind"] == "C" and u["vowel"] == "none"
                            and not u["text"].endswith(VIRAMA) else "")
        out.append(text + u["signs"])
    return "".join(out)


def to_roman(text: str) -> str:
    """Devanagari to a plain ITRANS-like Roman spelling, for the comparison key.

    The anusvara is written as "n" (मैं = main, शंकर = shankar).
    """
    words = re.split(r"(\s+)", normalize_devanagari(text))
    deleted = "".join(delete_schwas(w) if w.strip() else w for w in words)
    deleted = deleted.replace(ANUSVARA, NA + VIRAMA)
    return sanscript.transliterate(deleted, sanscript.DEVANAGARI, sanscript.ITRANS)
