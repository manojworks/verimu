"""Baseline labels for the nine text attributes (slice 8a; spec FR-15, FR-43, FR-60, FR-61;
design §5.2, §11.2; product owner 2026-12-24). No database: the form is parsed against the
values shown."""

import pytest

from verimu.catalog.review import baseline as B

F = {f.name: f for f in B.FIELDS}


def shown(**over) -> list[B.Shown]:
    base = {
        "title": B.Shown(F["title"], "Ajeeb Dastan Hai Yeh", script="roman"),
        "album": B.Shown(F["album"], "Dil Apna Aur Preet Parai"),
        "release_year": B.Shown(F["release_year"], "1960"),
        "singers": B.Shown(F["singers"], "Lata Mangeshkar", ["Lata Mangeshkar"]),
        "music_director": B.Shown(F["music_director"], "Shankar, Jaikishan",
                                  ["Shankar", "Jaikishan"]),
        "lyricist": B.Shown(F["lyricist"], "Shailendra", ["Shailendra"]),
        "actors": B.Shown(F["actors"], ""),
        "categories": B.Shown(F["categories"], "Sad, Love", ["Sad", "Love, Lost"]),
        "lyrics": B.Shown(F["lyrics"], "ajeeb dastan hai yeh\nkahan shuru kahan khatam",
                          script="roman"),
    }
    return [over.get(n, s) for n, s in base.items()]


def form(action: str = "unknown", **extra) -> dict[str, str]:
    return {**{f"action_{f.name}": action for f in B.FIELDS}, **extra}


def answers(**kw) -> dict[str, B.FieldAnswer]:
    return {a.field.name: a for a in B.parse(form(**kw), shown())}


def test_nine_attributes_in_p01_order():
    assert [f.name for f in B.FIELDS] == [
        "title", "album", "release_year", "singers", "music_director", "lyricist",
        "actors", "categories", "lyrics"]
    assert [f.name for f in B.FIELDS if f.anchor] == ["title", "album"]


def test_absent_is_a_value_with_evidence_never_for_the_title():
    """FR-15: every attribute but the title may not exist; FR-43: a justification is
    enough; design §5.2: stored as {"absent": true} with action enter."""
    a = answers(action_actors="absent", evidence_kind="assertion",
                justification="Non-film song; no one appears on screen")
    assert a["actors"].value == {"absent": True} and B.ACTIONS["absent"] == "enter"
    assert a["actors"].evidence.kind == "assertion"
    with pytest.raises(B.DecisionError, match="Actors: A citation needs"):
        B.parse(form(action_actors="absent"), shown())
    with pytest.raises(B.DecisionError, match="Title: every song has a title"):
        B.parse(form(action_title="absent", citation="c"), shown())


def test_confirm_needs_a_source_value_and_says_absent_is_possible():
    with pytest.raises(B.DecisionError, match="Actors: the source has no value.*absent"):
        B.parse(form(action_actors="confirm", citation="c"), shown())


def test_categories_take_the_curators_judgement_as_evidence():
    """Product owner, 2026-12-24: categories are subjective; the curator's judgement with a
    justification is evidence. Confirm keeps the source tags whole."""
    a = answers(action_categories="correct", value_categories="Sad\nPhilosophical, Love",
                citation_categories="the song asks what life means")
    assert a["categories"].value == {"tags": ["Sad", "Philosophical", "Love"]}
    assert a["categories"].evidence == B.Evidence(
        "assertion", justification="the song asks what life means")
    a = answers(action_categories="confirm", citation="HFGK")
    assert a["categories"].value == {"tags": ["Sad", "Love, Lost"]}
    with pytest.raises(B.DecisionError, match="Categories: enter at least one category"):
        B.parse(form(action_categories="correct", value_categories=" ", citation="c"),
                shown())


def test_lyrics_confirmation_and_correction():
    """Design §11.2: one script, the right song and complete. A correction names the
    problem; the right text is optional and its script is detected."""
    text = shown()[-1].text
    a = answers(action_lyrics="confirm", citation="LP sleeve")
    assert a["lyrics"].value == {"verdict": "right", "script": "roman",
                                 "sha256": B.text_sha256(text)}
    with pytest.raises(B.DecisionError, match="Lyrics: choose what is wrong"):
        B.parse(form(action_lyrics="correct", citation="c"), shown())
    a = answers(action_lyrics="correct", problem_lyrics="wrong_song",
                value_lyrics="अजीब दास्ताँ है ये", citation="the film")
    assert a["lyrics"].value == {"verdict": "wrong", "problem": "wrong_song",
                                 "script": "roman", "sha256": B.text_sha256(text),
                                 "text": "अजीब दास्ताँ है ये", "text_script": "devanagari"}
    none_shown = shown(lyrics=B.Shown(F["lyrics"], ""))
    got = {a.field.name: a for a in B.parse(
        form(action_lyrics="correct", problem_lyrics="incomplete", citation="c"), none_shown)}
    assert got["lyrics"].value == {"verdict": "wrong", "problem": "incomplete"}


def test_title_label_records_its_script():
    a = answers(action_title="correct", value_title="अजीब दास्ताँ है ये", citation="c")
    assert a["title"].value == {"text": "अजीब दास्ताँ है ये", "script": "devanagari"}


def test_title_and_lyrics_fall_back_to_devanagari(monkeypatch):
    """FR-15: title and lyrics need one script; the Roman form is shown, else Devanagari."""
    values = {"title_devanagari": "अजीब दास्ताँ", "lyrics_roman": "",
              "lyrics_devanagari": "अजीब दास्ताँ है ये\nकहाँ शुरू"}

    class Row:
        def __init__(self, v):
            self.value = v

    monkeypatch.setattr(B.view, "current_value",
                        lambda conn, et, eid, fld: Row(values[fld]) if fld in values else None)
    monkeypatch.setattr(B.view, "display", lambda conn, fld, v: v or "")
    monkeypatch.setattr(B.view, "names", lambda conn, et, ids: {})
    got = {s.field.name: s for s in B.shown_values(None, 1)}
    assert (got["title"].text, got["title"].script) == ("अजीब दास्ताँ", "devanagari")
    assert got["lyrics"].script == "devanagari" and got["lyrics"].text.startswith("अजीब")
    assert got["actors"].text == "" and got["categories"].names == []
