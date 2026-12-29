"""One published song from catalog values and baseline labels (music player plan §5.2;
product owner 2026-12-25 and 2026-12-26). No database: a fake catalog lookup."""

from datetime import UTC, datetime

from verimu.catalog.normalize import categories as C
from verimu.catalog.normalize import comparison_key as key
from verimu.catalog.publish.build import (
    CatalogValue,
    Decided,
    Label,
    Linked,
    SongInput,
    build,
    sha256,
)

T = datetime(2026, 12, 25, 5, 0, tzinfo=UTC)
LYRICS = "lag ja gale ke phir ye\nhaseen raat ho na ho"


class Fake:
    people = {1: "Lata Mangeshkar", 2: "Madan Mohan", 3: "Raja Mehdi Ali Khan", 4: "Sadhana",
              5: "Asha Bhosle", 6: "Shankar", 7: "Shankar"}
    albums = {77: "Woh Kaun Thi", 78: "Mera Saaya"}
    links: dict = {}

    def person_name(self, i):
        return self.people.get(i)

    def persons_named(self, k):
        return sorted(i for i, n in self.people.items() if key(n) == k)

    def album_name(self, i):
        return self.albums.get(i)

    def albums_named(self, k):
        return sorted(i for i, n in self.albums.items() if key(n) == k)

    def album_type(self, i):
        return "film"

    def name_link(self, rid, fld, k):
        return self.links.get((rid, fld, k))


def catalog(**over):
    base = {"title_roman": "Lag Ja Gale", "title_devanagari": "लग जा गले",
            "album": {"album_id": 77}, "release_year": 1964,
            "singers": {"persons": [1]}, "music_director": {"persons": [2]},
            "lyricist": {"persons": [3]}, "on_screen_performers": {"persons": [4]},
            "categories": ["Love Songs"], "lyrics_roman": LYRICS}
    base |= over
    return {f: v if isinstance(v, CatalogValue) else CatalogValue(v) for f, v in base.items()}


def label(value, action="accept", evidence="citation"):
    return Label(value, action, evidence, T)


def confirmed(**over):
    base = {"title": label({"text": "Lag Ja Gale", "script": "roman"}),
            "album": label({"text": "Woh Kaun Thi"}), "release_year": label(1964),
            "singers": label({"names": ["Lata Mangeshkar"]}),
            "music_director": label({"names": ["Madan Mohan"]}),
            "lyricist": label({"names": ["Raja Mehdi Ali Khan"]}),
            "actors": label({"names": ["Sadhana"]}),
            "categories": label({"tags": ["Love Songs"]}),
            "lyrics_roman": label({"verdict": "right", "script": "roman",
                                   "sha256": sha256(LYRICS)}),
            "lyrics_devanagari": label(None, "unknown", "none")}
    base |= over
    return base


def song(labels=None, cat=None, links=None):
    fake = Fake()
    fake.links = links or {}
    return build(SongInput(348, T, cat or catalog(), labels if labels is not None
                           else confirmed()), fake, C.load())


def test_a_confirmed_song_links_every_credit_to_the_catalog():
    s = song()
    assert (s.title_en, s.title_dn, s.release_year) == ("Lag Ja Gale", "लग जा गले", 1964)
    assert (s.film.catalog_id, s.film.step, s.film.name) == (77, "credited", "Woh Kaun Thi")
    assert [(role, pos, r.catalog_id, r.step) for role, pos, r in s.credits] == [
        ("singer", 1, 1, "credited"), ("music_director", 1, 2, "credited"),
        ("lyricist", 1, 3, "credited"), ("actor", 1, 4, "credited")]
    assert s.categories == ["Love Songs"]
    assert [(x.script, x.verdict) for x in s.lyrics] == [("roman", "right")]
    assert s.attributes["title"].origin == "label" and s.attributes["title"].answer == "confirm"
    assert s.attributes["lyrics_devanagari"].origin == "source"
    assert key("Lag Ja Gale") in s.keys and key("Lata Mangeshkar") in s.keys


def test_precedence_decision_then_label_then_catalog():
    decided = CatalogValue(1965, Decided("citation", T))
    s = song(cat=catalog(release_year=decided))
    assert s.release_year == 1965 and s.attributes["release_year"].origin == "decision"
    s = song(confirmed(release_year=label(1963, "enter")))
    assert s.release_year == 1963 and s.attributes["release_year"].answer == "correct"
    s = song(confirmed(release_year=label(None, "unknown", "none")))
    assert s.release_year == 1964 and s.attributes["release_year"].origin == "source"
    assert s.attributes["release_year"].answer == "unknown"


def test_the_three_link_steps_for_typed_names():
    """Step 1 a respelt credited name; step 2 one catalog person; step 3 not linked,
    including a name two people share (product owner, 2026-12-26)."""
    s = song(confirmed(singers=label({"names": ["Lata Mangeshker", "Asha Bhosle", "Shankar",
                                                "Sushma Shreshtha"]}, "enter")))
    got = [(r.name, r.catalog_id, r.step) for role, _, r in s.credits if role == "singer"]
    assert got == [("Lata Mangeshkar", 1, "credited"), ("Asha Bhosle", 5, "by_name"),
                   ("Shankar", None, "unlinked"), ("Sushma Shreshtha", None, "unlinked")]
    assert s.attributes["singers"].matches[1] == {"name": "Asha Bhosle", "catalog_id": 5,
                                                  "step": "by_name"}


def test_a_reviewers_name_link_comes_first():
    """Design §11.7 (slice 15): the person the reviewer chose, even when two share the name;
    a name they could not tell stays as typed."""
    labels = confirmed(singers=label({"names": ["Shankar", "Sushma Shreshtha"]}, "enter"),
                       album=label({"text": "Ek Naya Album"}, "enter"))
    links = {(348, "singers", key("Shankar")): Linked(7),
             (348, "singers", key("Sushma Shreshtha")): Linked(None),
             (348, "album", key("Ek Naya Album")): Linked(78)}
    s = song(labels, links=links)
    got = [(r.name, r.catalog_id, r.step) for role, _, r in s.credits if role == "singer"]
    assert got == [("Shankar", 7, "decision"), ("Sushma Shreshtha", None, "unknown")]
    assert (s.film.catalog_id, s.film.step, s.film.name) == (78, "decision", "Mera Saaya")


def test_films_follow_the_same_steps():
    assert song(confirmed(album=label({"text": "Mera Saya"}, "enter"))).film.catalog_id == 78
    s = song(confirmed(album=label({"text": "Ek Naya Album"}, "enter")))
    assert (s.film.catalog_id, s.film.step) == (None, "unlinked")


def test_absent_leaves_the_attribute_empty():
    s = song(confirmed(actors=label({"absent": True}, "enter"),
                       album=label({"absent": True}, "enter"),
                       categories=label({"absent": True}, "enter")))
    assert not [r for role, _, r in s.credits if role == "actor"]
    assert s.film is None and s.categories == []
    assert s.attributes["actors"].answer == "absent" and s.attributes["actors"].value == []


def test_the_title_label_sets_one_script_and_the_other_comes_from_the_catalog():
    s = song(confirmed(title=label({"text": "लग जा गले ना", "script": "devanagari"}, "enter")))
    assert (s.title_en, s.title_dn) == ("Lag Ja Gale", "लग जा गले ना")
    assert s.attributes["title"].origin == "label"


def test_lyrics_verdicts():
    """Right only while the text is the one confirmed; wrong with or without the
    curator's text; unknown gives the catalog text, not reviewed."""
    changed = song(cat=catalog(lyrics_roman=LYRICS + "\nnew line"))
    assert [(x.verdict, changed.attributes["lyrics_roman"].origin) for x in changed.lyrics] \
        == [("not_reviewed", "source")]
    wrong = song(confirmed(lyrics_roman=label(
        {"verdict": "wrong", "problem": "incomplete", "text": "the full text"}, "enter")))
    assert [(x.text, x.verdict, x.problem) for x in wrong.lyrics] == [
        ("the full text", "wrong", "incomplete")]
    empty = song(confirmed(lyrics_roman=label({"verdict": "wrong", "problem": "wrong_song"},
                                              "enter")))
    assert [(x.text, x.verdict) for x in empty.lyrics] == [(None, "wrong")]
    unknown = song(confirmed(lyrics_roman=label(None, "unknown", "none")))
    assert [(x.text, x.verdict) for x in unknown.lyrics] == [(LYRICS, "not_reviewed")]


def test_categories_use_the_list_names():
    s = song(confirmed(categories=label({"tags": ["Romantic", "Wedding Night"]}, "enter")))
    assert s.categories == ["Love Songs", "Wedding Night"]
