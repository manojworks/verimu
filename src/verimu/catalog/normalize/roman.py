"""Roman and Hinglish folding for comparison keys (design §6, step 3).

The rules run in a fixed order. Each word is folded on its own. The output contains only
lowercase a-z, digits and single spaces.
"""

import re
import unicodedata

VOWELS = "aeiou"
_CONSONANT = "[bcdfghjklmnpqrstvwxyz]"
_VOWEL_GROUP = re.compile("[aeiou]+")


def _strip_diacritics(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _syllables(word: str) -> int:
    return len(_VOWEL_GROUP.findall(word))


def fold_word(word: str) -> str:
    """Fold one lowercase a-z word."""
    # Letters with the same sound in Hinglish spellings.
    word = word.replace("x", "ks").replace("q", "k").replace("w", "v").replace("z", "j")
    word = word.replace("ph", "f")
    # Vowel spellings: ee -> i, oo -> u, au/ou -> o.
    word = word.replace("ee", "i").replace("oo", "u")
    word = re.sub("au|ou", "o", word)
    word = word.replace("ei", "e")  # mein = men
    word = re.sub("aye$|ae", "ai", word)  # ae = aye = ai (the vowel of ai)
    # Aspirate h after a consonant is dropped (kh, gh, ch, jh, th, dh, bh, sh).
    word = re.sub("([bcdfgjklmnpqrstvwxyz])h+", r"\1", word)
    # Doubled letters reduced (aa -> a, mm -> m, ...).
    word = re.sub(r"(.)\1+", r"\1", word)
    # i-y-vowel and i-vowel are one spelling (kiya = kia, Ludhiyanvi = Ludhianvi).
    word = re.sub(f"iy(?=[{VOWELS}])", "i", word)
    # A silent h at the end of a word after a vowel (toh = to).
    word = re.sub(f"(?<=[{VOWELS}])h$", "", word)
    # y after a vowel and not before one is a vowel glide (jay = jai).
    word = re.sub(f"(?<=[{VOWELS}])y(?![{VOWELS}])", "i", word)
    # A nasal before a consonant: m and n fold together (ambar = anbar = अंबर).
    word = re.sub(f"m(?={_CONSONANT})", "n", word)
    if _syllables(word) >= 2:
        # e and a in a word-final closed syllable (Jaikishen = Jaikishan, -ker = -kar).
        # This runs before the final-e rule, so "mere" does not become "mar".
        word = re.sub(f"e({_CONSONANT}+)$", r"a\1", word)
        # Silent final e after a consonant (Kishore = Kishor).
        word = re.sub(f"(?<={_CONSONANT})e$", "", word)
    if _syllables(word) >= 2:
        # Final schwa variants: a or aa at the end of the word (Rama = Ram).
        word = re.sub(f"(?<={_CONSONANT})a$", "", word)
    return word


def fold_roman(text: str) -> str:
    """Lowercase, strip diacritics, treat punctuation and particles as spaces, fold each word."""
    text = _strip_diacritics(text).lower()
    text = text.replace("'", "").replace("\u2019", "")  # apostrophes join (dil'ruba = dilruba)
    words = re.findall(r"[a-z]+|[0-9]+", text)  # "-e-", hyphens, dashes and dots split words
    return " ".join(fold_word(w) if w.isalpha() else w for w in words)
