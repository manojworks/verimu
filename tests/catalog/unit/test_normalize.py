"""Comparison keys and script detection (design §6, steps 1 to 5)."""

import unicodedata
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from verimu.catalog.normalize import (
    Script,
    comparison_key,
    detect_script,
    similarity,
    variant_distance,
)
from verimu.catalog.normalize.devanagari import to_roman

FIXTURES = Path(__file__).parents[1] / "fixtures"


def _known_variants() -> list[list[str]]:
    groups = []
    for line in (FIXTURES / "known_variants.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            groups.append([v.strip() for v in line.split(" | ")])
    return groups


@pytest.mark.parametrize("group", _known_variants(), ids=lambda g: g[-1])
def test_known_variants_share_one_key(group):
    keys = {value: comparison_key(value) for value in group}
    assert len(set(keys.values())) == 1, keys


@pytest.mark.parametrize("a, b", [
    ("भूले बिसरे गीत", "Bhule Bisare Geet"),  # inserted medial vowel
    ("Chaudhvin Ka Chand", "चौदहवीं का चाँद"),
    ("Ae Mere Watan Ke Logon", "Aye Mere Watan Ke Logo"),
])
def test_near_variants_clear_the_title_threshold(a, b):
    assert similarity(a, b) >= 0.85


@pytest.mark.parametrize("a, b", [
    ("Kishore Kumar", "Lata Mangeshkar"),
    ("Kishore Kumar", "Kumar Sanu"),
    ("Mukesh", "Mahesh"),
    ("Mera Naam Joker", "Lag Ja Gale"),
])
def test_different_names_stay_apart(a, b):
    assert similarity(a, b) < 0.9


@pytest.mark.parametrize("text, script", [
    ("किशोर कुमार", Script.DEVANAGARI),
    ("Kishore Kumar", Script.ROMAN),
    ("Kishore कुमार", Script.MIXED),
    ("Café", Script.ROMAN),
    ("1971", None),
    ("", None),
    ("।", None),
])
def test_detect_script(text, script):
    assert detect_script(text) == script


@pytest.mark.parametrize("devanagari, roman", [
    ("मंगेशकर", "mangeshkar"),  # medial schwa deleted, anusvara as n
    ("किशोर", "kishor"),  # final schwa deleted
    ("मित्र", "mitra"),  # kept after a conjunct
    ("न", "na"),  # kept in a one-syllable word
    ("ज़िंदगी", "jindagI"),  # nukta folded; kept after a nasalized syllable
    ("शंकर", "shankar"),
    ("ज्ञान", "gyAn"),
    ("१९७१", "1971"),
])
def test_devanagari_to_roman(devanagari, roman):
    assert to_roman(devanagari) == roman


def test_variant_distance():
    assert variant_distance("Kishore Kumar", "Kishore Kumar") == 0
    assert 0 < variant_distance("Kishore Kumar", "Kishor Kumar") < 0.2
    assert variant_distance("किशोर कुमार", "kishor kumar") == 0
    assert variant_distance("Kishore Kumar", "Lata Mangeshkar") > 0.5


# Property tests ------------------------------------------------------------------------

DEVANAGARI = st.characters(min_codepoint=0x0900, max_codepoint=0x097F)
ROMAN = st.sampled_from("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZéüñ")
OTHER = st.sampled_from(" -–.,'’()!?0123456789‌‍")
TEXT = st.text(st.one_of(DEVANAGARI, ROMAN, OTHER), max_size=40)


@given(st.text(max_size=60))
def test_key_never_fails_and_is_plain(text):
    key = comparison_key(text)
    assert set(key) <= set("abcdefghijklmnopqrstuvwxyz0123456789 ")
    assert key == " ".join(key.split())


@given(TEXT)
def test_key_ignores_unicode_normal_form(text):
    assert comparison_key(unicodedata.normalize("NFD", text)) == comparison_key(
        unicodedata.normalize("NFC", text))


@given(st.text(ROMAN, min_size=1, max_size=20), st.text(ROMAN, min_size=1, max_size=20))
def test_roman_key_ignores_case_and_separators(a, b):
    expected = comparison_key(f"{a} {b}")
    assert comparison_key(f"{a.upper()} {b.lower()}") == comparison_key(
        f"{a.upper()} {b.lower()}")
    for sep in (" - ", "–", ", ", ".  ", "  "):
        assert comparison_key(f"{a}{sep}{b}") == expected


@given(TEXT, TEXT)
def test_similarity_is_symmetric_and_bounded(a, b):
    s = similarity(a, b)
    assert 0 <= s <= 1
    assert s == similarity(b, a)
