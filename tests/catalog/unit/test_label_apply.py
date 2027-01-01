"""Applying baseline labels to the catalog, planned without a database (spec FR-60 "Label
reuse", design §11.2; slice 16; product owner, 2026-12-31). A fake catalog lookup."""

from verimu.catalog.normalize import categories as C
from verimu.catalog.normalize import comparison_key as key
from verimu.catalog.publish.build import Linked, sha256
from verimu.catalog.review.label_apply import Current, LabelRow, plan_song

VOCAB = C.load()
LYRICS = "lag ja gale ke phir ye\nhaseen raat ho na ho"
RID = 9


class Fake:
    people = {1: "Lata Mangeshkar", 2: "Madan Mohan", 3: "Raja Mehdi Ali Khan", 5: "Asha Bhosle"}
    albums = {77: "Woh Kaun Thi"}

    def __init__(self, links=None):
        self.links = links or {}

    def person_name(self, i):
        return self.people.get(i)

    def album_name(self, i):
        return self.albums.get(i)

    def name_link(self, rid, fld, k):
        return self.links.get((rid, fld, k))


def current(**over):
    base = {"title_roman": "Lag  Ja Gale", "album": {"album_id": 77}, "release_year": 1964,
            "singers": {"persons": [1], "order_status": "credited"},
            "music_director": {"persons": [2]}, "lyricist": {"persons": [3]},
            "categories": ["Love Songs"], "lyrics_roman": LYRICS + "\n"}
    base |= over
    return {f: v if isinstance(v, Current) else Current(100 + i, v, None)
            for i, (f, v) in enumerate(base.items())}


def lab(fld, value, action="accept", i=1):
    return LabelRow(i, fld, value, action, 500 + i)


def run(labels, cur=None, applied=(), links=None):
    return plan_song(RID, labels, cur or current(), set(applied), Fake(links), VOCAB)


def one(labels, **kw):
    writes, held = run(labels, **kw)
    assert len(writes) == 1 and not held, (writes, held)
    return writes[0]


def test_a_confirmation_keeps_the_value_and_its_sources():
    """AC-06: an unchanged value keeps its snapshot reference; the decision is the label's."""
    cur = current()
    w = one([lab("title", {"text": "Lag Ja Gale", "script": "roman"})], cur=cur)
    assert (w.field, w.value, w.status) == ("title_roman", "Lag  Ja Gale", "verified")
    assert (w.copy_sources, w.supersedes, w.decision_id) == (True, cur["title_roman"].id, 501)


def test_a_correction_writes_the_label_value():
    w = one([lab("title", {"text": "लग जा गले", "script": "devanagari"}, "enter")])
    assert (w.field, w.value, w.supersedes, w.copy_sources) == (
        "title_devanagari", "लग जा गले", None, False)
    w = one([lab("release_year", 1963, "enter")])
    assert (w.value, w.copy_sources) == (1963, False)
    w = one([lab("categories", {"tags": ["Sad", "Love Songs"]}, "enter")])
    assert w.value == ["Love Songs", "Sad Songs"]  # FR-25: the list's names, in its order


def test_names_resolve_to_the_credited_person_by_key():
    w = one([lab("singers", {"names": ["Lata Mangeshkar"]})])
    assert (w.value, w.copy_sources) == ({"persons": [1], "order_status": "credited"}, True)
    w = one([lab("singers", {"names": ["lata  mangeshkar"]}, "enter")])  # a spelling only
    assert w.value["persons"] == [1]


def test_a_name_link_resolves_a_name_and_a_new_list_is_unspecified():
    links = {(RID, "singers", key("Asha Bhosle")): Linked(5)}
    w = one([lab("singers", {"names": ["Lata Mangeshkar", "Asha Bhosle"]}, "enter")],
            links=links)
    assert (w.value, w.copy_sources) == ({"persons": [1, 5], "order_status": "unspecified"},
                                         False)


def test_a_name_waiting_for_a_link_holds_back_only_its_attribute():
    """Matched by name is not enough: two people can share a name (design §11.7)."""
    writes, held = run([lab("singers", {"names": ["Lata Mangeshkar", "Asha Bhosle"]}, "enter"),
                        lab("release_year", 1964, i=2)])
    assert [w.label_field for w in writes] == ["release_year"]
    assert [(h.label_field, h.reason, h.detail) for h in held] == [
        ("singers", "waiting_for_link", "Asha Bhosle")]


def test_a_name_no_one_could_tell_is_not_applied():
    links = {(RID, "album", key("Kohra")): Linked(None)}
    writes, held = run([lab("album", {"text": "Kohra"}, "enter")], links=links)
    assert not writes and [h.reason for h in held] == ["cant_tell"]
    w = one([lab("album", {"text": "Woh Kaun Thi?"})])
    assert (w.value, w.copy_sources) == ({"album_id": 77}, True)


def test_absent_and_unknown():
    """Absent is verified; unknown is written as unknown (product owner, 2026-12-31, q1)."""
    w = one([lab("actors", {"absent": True}, "enter")])
    assert (w.field, w.value, w.status, w.supersedes) == (
        "on_screen_performers", {"absent": True}, "verified", None)
    w = one([lab("lyricist", None, "unknown")])
    assert (w.field, w.value, w.status, w.copy_sources) == ("lyricist", None, "unknown", False)
    w = one([lab("title", None, "unknown")])
    assert w.field == "title_roman"
    w = one([lab("title", None, "unknown")], cur=current(title_roman=""))
    assert w.field == "title_devanagari"


def test_lyrics():
    """A confirmation applies only to the text confirmed; wrong lyrics with no right text are
    unknown (product owner, 2026-12-31, q2); pasted text is written in its own script."""
    right = {"verdict": "right", "script": "roman", "sha256": sha256(LYRICS)}
    w = one([lab("lyrics_roman", right)])
    assert (w.value, w.status, w.copy_sources) == (LYRICS + "\n", "verified", True)
    writes, held = run([lab("lyrics_roman", right)], cur=current(lyrics_roman="other text"))
    assert not writes and held[0].reason == "lyrics_changed"
    wrong = {"verdict": "wrong", "problem": "bad_text", "script": "roman",
             "sha256": sha256(LYRICS)}
    w = one([lab("lyrics_roman", wrong, "enter")])
    assert (w.value, w.status) == (None, "unknown")
    pasted = wrong | {"text": " लग जा गले \n", "text_script": "devanagari"}
    w = one([lab("lyrics_devanagari", pasted, "enter")])
    assert (w.field, w.value, w.status) == ("lyrics_devanagari", "लग जा गले", "verified")
    writes, held = run([lab("lyrics_roman", pasted, "enter")])
    assert not writes and held[0].reason == "other_script"


def test_a_curator_decision_is_never_overwritten_and_a_label_applies_once():
    """CLAUDE.md rule 5 (FR-47) and rule 10."""
    cur = current(release_year=Current(7, 1965, 42))
    writes, held = run([lab("release_year", 1964)], cur=cur)
    assert not writes and held[0].reason == "decided"
    writes, held = run([lab("release_year", 1964)], applied={501})
    assert not writes and not held
    writes, held = run([lab("record_kind", {"not_a_song": True}, "enter")])
    assert not writes and not held  # applied when decided (slice 13)
