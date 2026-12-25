"""The category list (spec FR-25, design §6.1; product owner, 2026-12-25)."""

import pytest

from verimu.catalog.normalize import categories as C


def test_the_approved_list_merges_similar_names():
    v = C.load()
    assert v.categories[:6] == ("Love Songs", "Sad Songs", "Playful Songs", "Happy Songs",
                                "Devotional Songs", "Sentimental Songs")
    assert v.normalize(["Romantic Songs", "Love Song"]) == ["Love Songs"]
    assert v.normalize(["Religious Songs", "Prayer", "devotional song"]) == ["Devotional Songs"]
    assert v.normalize(["Sentimental"]) == ["Sentimental Songs"]
    assert v.normalize(["Raga - Bhairavi", "Raga- Yaman"]) == ["Classical (Raag Based)"]
    assert v.normalize(["Masti Bhare Geet", "Dard Bhare Geet"]) == ["Sad Songs",
                                                                    "Playful Songs"]


def test_kept_tags_stay_so_the_remix_rule_still_sees_them():
    """Design §14.2: remixes are found by a category containing "remix"."""
    v = C.load()
    assert v.normalize(["Remix Songs", "Dance Songs"]) == ["Dance and Party Songs",
                                                           "Remix Songs"]
    assert "Remix Songs" in v.tags and "Remix Songs" not in v.categories


def test_unknown_tags_are_kept_as_typed_once_and_reported():
    v = C.load()
    assert v.normalize(["  Wedding   Night ", "wedding night", "Sad"]) == ["Sad Songs",
                                                                         "Wedding Night"]
    assert v.unknown(["Wedding Night", "Sad"]) == ["Wedding Night"]
    assert v.normalize(["", None, "  "]) == []


def test_a_tag_under_two_names_is_refused():
    with pytest.raises(C.VocabularyError, match="both"):
        C.parse({"version": 1, "categories": [{"name": "Love Songs", "from": ["Romantic"]},
                                              {"name": "Sad Songs", "from": ["Romantic"]}]})
