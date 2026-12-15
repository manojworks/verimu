"""Songs, video crediting and the YouTube adapter (design §14.1), without a database."""

from verimu.catalog.adapters import youtube_views as yt
from verimu.catalog.normalize import comparison_key as key
from verimu.catalog.popularity import songs as S


def rec(i, title="pyar hua", lyrics=None, deva=None, **kw):
    return S.Rec(id=i, title_key=key(title) if title else None,
                 lyrics_roman=key(lyrics) if lyrics else None,
                 lyrics_devanagari=key(deva) if deva else None, **kw)


SONG = "pyar hua iqrar hua hai pyar se phir kyun darta hai dil kehta hai dil rasta mushkil"


def test_video_ids_from_links():
    assert yt.video_id("https://www.youtube.com/embed/cDWMO_mxS-g") == "cDWMO_mxS-g"
    assert yt.video_id("https://www.youtube.com/watch?v=MpUuZPxCP9Y&t=3") == "MpUuZPxCP9Y"
    assert yt.video_id("https://youtu.be/n6eM92PxYzY") == "n6eM92PxYzY"
    assert yt.video_id("https://www.youtube.com/embed/") is None
    assert yt.video_id("https://www.youtube.com/embed/tooLongId12345") is None
    assert yt.video_id(None) is None


def test_medleys():
    assert S.is_medley("Medley - Jab Tumko Humse Pyar Nahin")
    assert S.is_medley("90s Hits Audio Jukebox")
    assert S.is_medley("Bollywood Mashup 2019") and S.is_medley("Non-Stop Garba")
    assert S.is_medley("माँ दुर्गा भक्ति ज्यूकबॉक्स | Durga Khote Songs")
    assert not S.is_medley("Panchhi Boley | Baahubali")


def test_same_title_and_lyrics_is_one_song_whoever_composed_it():
    g = S.group_songs([rec(1, lyrics=SONG, composers=frozenset({7}), year=1955),
                       rec(2, lyrics=SONG.upper() + " (remix)", composers=frozenset({9}),
                           year=2005),
                       rec(3, lyrics="pyar hua" + " kuch aur hi baat hai yeh dil ki raat" * 3)])
    assert g.song_of[1] == g.song_of[2] == 1
    assert g.song_of[3] == 3


def test_contained_lyrics_join_and_borderline_pairs_are_listed():
    g = S.group_songs([rec(1, lyrics=SONG), rec(2, lyrics="pyar hua iqrar hua hai")])
    assert g.song_of[2] == 1
    g = S.group_songs([rec(1, lyrics="dil hai ki manta nahin yeh bekarari"),
                       rec(2, lyrics="dil hai ki manta nahin mushkil badi hai")])
    assert g.song_of[2] == 2 and [(p.a, p.b) for p in g.borderline] == [(1, 2)]


def test_no_lyrics_junk_titles_and_other_scripts_are_never_grouped():
    g = S.group_songs([rec(1, lyrics=SONG, album_id=4), rec(2, album_id=4),
                       rec(3, title="List of songs", lyrics=SONG),
                       rec(4, title="List of songs", lyrics=SONG),
                       rec(5, deva="प्यार हुआ इकरार हुआ"), rec(6, title=None, lyrics=SONG)])
    assert all(g.song_of[i] == i for i in range(1, 7))
    assert g.shared_title_without_lyrics == 1 and g.junk_title_recordings == 2


def test_original_is_earliest_non_remix_non_compilation():
    recs = [rec(1, lyrics=SONG, year=2005, remix=True), rec(2, lyrics=SONG, year=1990,
            album_id=50), rec(3, lyrics=SONG, year=None), rec(4, lyrics=SONG, year=1999)]
    comp = [rec(10 + y, title=f"t{y}", year=1980 + y, album_id=50) for y in range(3)]
    g = S.group_songs(recs + comp)
    assert S.compilation_albums(recs + comp) == {50}
    assert S.originals(recs + comp, g, {50})[1] == 4
    only_remix = [rec(1, lyrics=SONG, year=2005, remix=True)]
    assert S.originals(only_remix, S.group_songs(only_remix), set())[1] == 1


def test_video_crediting():
    recs = [rec(1, lyrics=SONG, video="v1"), rec(2, lyrics=SONG, video="v1"),
            rec(3, title="other", video="v3"), rec(4, title="third", video="v3"),
            rec(5, title="medley", video="v5"), rec(6, title="gone", video="v6"),
            rec(7, title="hidden", video="v7"), rec(8, lyrics=SONG, video="v8")]
    videos = {"v1": {"available": True, "views": 900_000, "title": "Pyar Hua"},
              "v3": {"available": True, "views": 5_000_000, "title": "Full album"},
              "v5": {"available": True, "views": 9_000_000, "title": "Old hits medley"},
              "v6": {"available": False},
              "v7": {"available": True, "views": None, "title": "x"},
              "v8": {"available": True, "views": 200_000, "title": "Pyar Hua remix"}}
    g = S.group_songs(recs)
    use = S.credit_videos(recs, g.song_of, videos)
    assert dict(use.credited) == {1: {"v1", "v8"}}
    assert use.shared_between_songs == {"v3"} and use.medley == {"v5"}
    assert use.unavailable == {"v6"} and use.no_count == {"v7"}
    assert S.song_views(use, videos) == {1: 1_100_000}


def test_fetch_records_batches_and_marks_missing_videos():
    calls = []

    def fetch(ids):
        calls.append(len(ids))
        return [{"id": i, "snippet": {"title": f"T{i}", "description": "d" * 5000},
                 "statistics": {"viewCount": "12"}} for i in ids if not i.endswith("9")]

    ids = [f"vid{n:08d}" for n in range(120)]
    out = list(yt.fetch_records(reversed(ids), fetch, workers=2))
    assert sorted(calls) == [20, 50, 50]
    assert [k for k, _ in out] == ids
    assert out[0][1]["views"] == 12 and len(out[0][1]["description"]) == yt.DESCRIPTION_CHARS
    assert out[9][1] == {"video_id": "vid00000009", "available": False}


def test_video_title_check():
    def ok(song, video):
        return S.title_matches(key(song), key(video))

    assert ok("Khairiyat Puchho Kabhi To (Happy)", "Full Song: KHAIRIYAT (BONUS TRACK)")
    assert ok("Bole Chudiya Bole Kangna", "Bole Chudiyan Full Video - K3G | Amitabh")
    assert ok("Aaj Ki Raat Maza Husn Ka", "Aaj Ki Raat - Full Song | Stree 2")
    assert ok("लग जा गले", "Lag Jaa Gale | Woh Kaun Thi")
    assert not ok("Lag Ja Gale Ki Phir Ye Hasi Raat Ho Na Ho",
                  "Kesariya Jugni | Feat. Nooran Sisters | Saheb Biwi Aur Gangster 3")


def test_near_identical_titles_join_when_lyrics_match():
    assert S.near_title_pairs([key("Lag Ja Gale Ki Phir Ye Hasin Raat Ho Na Ho"),
                               key("Lag Ja Gale Ki Phir Ye Hasi Raat Ho Na Ho"),
                               key("Lag Ja Gale")]) == [
        (key("Lag Ja Gale Ki Phir Ye Hasi Raat Ho Na Ho"),
         key("Lag Ja Gale Ki Phir Ye Hasin Raat Ho Na Ho"))]
    lyrics = "lag ja gale ki phir ye hasin raat ho na ho shayad phir is janam mein mulaqat"
    g = S.group_songs([rec(1, "Lag Ja Gale Ki Phir Ye Hasin Raat Ho Na Ho", lyrics),
                       rec(2, "Lag Ja Gale Ki Phir Ye Hasi Raat Ho Na Ho", lyrics),
                       rec(3, "Lag Ja Gale Ki Phir Ye Hasi Raat Ho Na", "kuch aur hi geet")])
    assert g.song_of == {1: 1, 2: 1, 3: 3} and g.joined_by_near_title == 1


def test_links_to_a_different_song_are_not_credited():
    gerua = "rang de tu mohe gerua raanjhe yaar"
    recs = [rec(1, "Rang De Tu Mohe Gerua", gerua, video="v1"),
            rec(2, "Lag Ja Gale Ki Phir Ye Hasi Raat", "lag ja gale ki phir", video="v2"),
            rec(3, "Main Chaleya Teri Or", "main chaleya teri or", video="v3", album_id=9),
            rec(4, "Bam Bhole Bam Bhole Ki Masti", "bam bhole bam bhole", video="v4"),
            rec(5, "Har Ghadi Badal Rahi Hai", "har ghadi badal rahi hai kal ho na ho", video="v5",
                album_id=7),
            rec(6, "Maine Jise Abhi Abhi Dekha Hai", "maine jise dekha", video="v5", album_id=7),
            rec(7, "Badrang Mein Satranga Hai Yeh Ishq Re", None, video="v7")]
    videos = {"v1": {"available": True, "views": 10, "title": "Gerua - Shah Rukh Khan | Kajol"},
              "v2": {"available": True, "views": 20,
                     "title": "Kesariya Jugni | Feat. Nooran Sisters | Saheb Biwi Aur Gangster 3"},
              "v3": {"available": True, "views": 30, "title": "JAWAN: Chaleya (Hindi) | SRK"},
              "v4": {"available": True, "views": 40, "title": "BamBholle - Full Video | Laxmii"},
              "v5": {"available": True, "views": 50,
                     "title": "Kal Ho Naa Ho (Title Track) - Full Video | Shah Rukh Khan"},
              "v7": {"available": True, "views": 70, "title": "ANIMAL: SATRANGA(Song) Ranbir"}}
    need = S.needs_lyrics_check(recs, videos, key)
    assert need == [1, 2, 3, 4, 5, 6, 7]
    lyrics = {r.id: r.lyrics_roman for r in recs if r.lyrics_roman}
    albums = {3: key("Jawan"), 5: key("Kal Ho Naa Ho"), 6: key("Kal Ho Naa Ho"),
              7: key("Animal")}
    check = S.check_links(recs, videos, lyrics, albums, key)
    assert check.wrong == {2, 6} and check.by_lyrics == {1, 3, 4, 5, 7}
    use = S.credit_videos(recs, S.group_songs(recs).song_of, videos, check.wrong)
    assert use.wrong_song == {"v2"}
    assert S.song_views(use, videos) == {1: 10, 3: 30, 4: 40, 5: 50, 7: 70}


def facts(title="Lag Ja Gale", lyrics="lag ja gale ki phir ye hasin rat", album="Woh Kaun Thi",
          people=("Lata Mangeshkar", "Madan Mohan"), unique=False):
    return S.SongFacts(key(title), f"{key(title)} {key(lyrics)}", key(album),
                       tuple(key(p) for p in people), unique)


def up(title, description="", views=5_000_000):
    return {"video_id": "x", "available": True, "views": views, "title": title,
            "description": description}


def test_found_uploads_fan_or_official_count_when_they_name_film_or_person():
    f = facts()
    assert S.match_upload(up("Lag Ja Gale - Woh Kaun Thi (1964)"), f, key) == (
        True, "names the film or album")
    assert S.match_upload(up("Lata Mangeshkar - Lag Jaa Gale | rare"), f, key) == (
        True, "names a singer or composer")
    assert S.match_upload(up("lag ja gale", "Music: Madan Mohan"), f, key)[0]
    assert S.match_upload(up("Lag Ja Gale | Bhoomi | Rahat Fateh Ali Khan"), f, key) == (
        False, "title shared with another song, and no film or person named")
    assert S.match_upload(up("Lag Ja Gale Ki Phir cover by Riya"),
                          facts("Lag Ja Gale Ki Phir", unique=True), key) == (True, "unique title")
    assert not S.match_upload(up("Lag Ja Gale cover by Riya"), facts(unique=True), key)[0]
    kis = facts("Kis Liye Aankho Me Aansu Lab Pe Hai Fariyad Kyu", "kis liye", "Aaiye",
                (), unique=True)
    assert not S.match_upload(up("FARIYAD"), kis, key)[0]
    maiya = facts("Maiya Soona Mandir Tera", "maiya soona mandir tera", "Adhuri Kahani",
                  ("Durga Khote",), unique=True)
    assert S.match_upload(up("Maiya Soona Mandir Tera, Movie : Adhuri Kahani 1939"), maiya,
                          key)[0]
    for wrong in ("Hasi Ban Gaye Full Lyrics | Hamari Adhuri Kahani",
                  "Maiya a sona teri kanhaiya maiya", "Meri Maa Ke Barabar Koi Nahi",
                  "सुना छठी मैया मोर बिनितिया हो", "Sunbu Ta Suna Ye Maiya - Devi Geet"):
        assert not S.match_upload(up(wrong), maiya, key)[0], wrong
    assert S.match_upload(up("Old is gold medley - Woh Kaun Thi"), f, key)[1] == "medley"
    assert S.match_upload(up("Naina Barse - Woh Kaun Thi"), f, key)[1] == "another song"
    assert S.match_upload({"video_id": "x", "available": False}, f, key)[1] == "no count"
