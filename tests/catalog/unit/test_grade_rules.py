"""The song grader's rules (design §13; spec FR-41, FR-50; slice 9). No database."""

import math

import pytest

from verimu.catalog.grade.rules import (
    NOT_GOLDEN,
    TEXT_GOLDEN,
    Inputs,
    Params,
    Value,
    grade,
    popularity,
)

V = Value("verified")
ABSENT = Value("verified")  # {"absent": true}: a verified value
P = Value("proposed")


def settled(**over) -> dict[str, Value]:
    base = {"title_roman": V, "release_year": V, "album": V,
            "singers": Value("verified", persons=(1,)),
            "music_director": Value("verified", persons=(2,)),
            "lyricist": Value("verified", persons=(3,)),
            "on_screen_performers": ABSENT, "categories": V, "lyrics_roman": V}
    base |= over
    return {k: v for k, v in base.items() if v is not None}


def g(values, confirmed=frozenset({1, 2, 3}), views=None, lists=0):
    return grade(Inputs(values, confirmed, views, lists))


def causes(result):
    return [(r["attribute"], r["cause"]) for r in result.reasons["attributes"]]


def test_all_settled_and_people_confirmed_is_text_golden():
    r = g(settled())
    assert r.bucket == TEXT_GOLDEN and r.reasons == {"attributes": [], "people": []}
    assert r.readiness == 1.0


def test_one_script_is_enough_for_title_and_lyrics():
    """FR-15: either script; the other is welcome, never required."""
    r = g(settled(title_roman=None, title_devanagari=V, lyrics_devanagari=P))
    assert r.bucket == TEXT_GOLDEN


@pytest.mark.parametrize("status, cause", [("proposed", "unchecked"),
                                           ("provisionally_accepted", "not_audited"),
                                           ("unknown", "unknown"), ("disputed", "disputed")])
def test_an_unsettled_attribute_holds_the_song_back(status, cause):
    r = g(settled(release_year=Value(status)))
    assert r.bucket == NOT_GOLDEN and causes(r) == [("release_year", cause)]


def test_a_missing_attribute_holds_it_back_until_marked_absent():
    r = g(settled(categories=None))
    assert causes(r) == [("categories", "missing")]
    assert g(settled(categories=ABSENT)).bucket == TEXT_GOLDEN


def test_an_unconfirmed_person_holds_it_back():
    r = g(settled(singers=Value("verified", persons=(1, 9))))
    assert r.bucket == NOT_GOLDEN and causes(r) == []
    assert r.reasons["people"] == [{"person_id": 9, "role": "singer"}]


def test_a_failed_lyrics_check_holds_it_back_but_not_checkable_does_not():
    """FR-50: a failed check blocks, even with the other script settled; a human verifying
    the value clears it (the new value carries no check)."""
    failed = Value("proposed", failed_checks=("db_cross_check",))
    r = g(settled(lyrics_devanagari=failed))
    assert r.bucket == NOT_GOLDEN
    assert r.reasons["attributes"] == [{"attribute": "lyrics", "field": "lyrics_devanagari",
                                        "status": "proposed", "cause": "failed_check",
                                        "checks": ["db_cross_check"]}]
    assert g(settled(lyrics_devanagari=V)).bucket == TEXT_GOLDEN


def test_readiness_weights_by_state():
    """Design §13: settled 1, confirmed people 0.75, proposed people 0.5, unchecked 0.25,
    missing 0; the mean over the nine attributes."""
    values = {"title_roman": V,                                       # 1
              "release_year": P,                                      # 0.25
              "singers": Value("proposed", persons=(1,)),             # 0.75, confirmed
              "music_director": Value("proposed", persons=(1, 9)),    # 0.5, one is not
              "lyricist": Value("unknown", present=False)}            # 0; the rest missing
    r = g(values, confirmed={1})
    assert r.readiness == round((1 + 0.25 + 0.75 + 0.5) / 9, 4)


def test_popularity_and_score():
    assert popularity(None, 0) == 0
    assert popularity(10_000_000, 0) == 1.0
    assert popularity(1000, 0) == pytest.approx(3 / 7)
    assert popularity(1000, 1) == 0.5 and popularity(10, 3) == 1.0
    r = g({"title_roman": P}, views=1_000_000)
    assert r.audio == 0
    assert r.score == round(0.5 * (0.25 / 9) + 0.3 * (math.log10(1e6) / 7), 4)


def test_weights_come_from_the_parameter_set():
    p = Params.from_values({"P-12": {"readiness": 1.0, "popularity": 0, "audio": 0},
                            "readiness_weights": {"unchecked": 0.5}})
    assert grade(Inputs({"title_roman": P}, set()), p).score == round(0.5 / 9, 4)
