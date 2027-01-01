"""A fixture catalog for slice 6 (design §14.1, §14.2): 250 originals from the 1930s to the
1980s plus 10 with no year, remixes, compilation re-releases, near-identical titles, view
counts, and four list files with deliberate faults. Every expected count in the tests can
be worked out by hand from the sets below.
"""

import csv
import random
from pathlib import Path

A = ["pyar", "dil", "chand", "sitar", "bahar", "jadu", "khushi", "mehfil", "nazar", "sawan",
     "badal", "jhumka", "kangan", "gulab", "titli", "sharab", "kinara", "mausam", "pardes",
     "jawani"]
B = ["sagar", "pahad", "basti", "nadiya", "gagan", "dharti", "angan", "jungle", "mela",
     "shahar", "gaon", "duniya", "mandir"]
FA = ["aadmi", "barsat", "chori", "dulhan", "ekta", "farishta", "ghunghat", "hamrahi",
      "insaaf", "jeevan", "kismat", "lalkar"]
FB = ["mahal", "nagar", "kahani", "safar", "sangam", "sapera"]
LYRIC_WORDS = (A + B + FA + FB + ["tum", "hum", "mera", "tera", "aaj", "kal", "raat", "din",
               "geet", "mann", "jiya", "sajan"])

ORIGINALS = range(250)
"""i < 240 have years (40 per decade, 1930s-1980s); 240-249 have none."""
REMIXES = (3, 45, 90, 130)
REMIX_ALBUM, REMIX_YEAR = "Remix Dhamaka", 2005
REISSUES = {10: 1995, 50: 1998, 95: 2001}
REISSUE_ALBUM = "Sunehre Geet"
NEAR_PAIR = {200: "Yeh Hasin Raat", 201: "Yeh Hasi Raat"}
DEVANAGARI = {180: ("Dil Ki Rah", "दिल की राह")}


def decade(i: int) -> int | None:
    return 1930 + 10 * (i // 40) if i < 240 else None


def year(i: int) -> int | None:
    d = decade(i)
    return None if d is None else d + (i // 4) % 10


def title(i: int) -> str:
    if i in NEAR_PAIR:
        return NEAR_PAIR[i]
    if i in DEVANAGARI:
        return DEVANAGARI[i][0]
    return f"{A[i % 20].title()} {B[i // 20].title()}"


def film(i: int) -> str:
    f = i // 4
    return f"{FA[f % 12].title()} {FB[f // 12].title()}"


def lyrics(i: int) -> str:
    rng = random.Random(i)
    return " ".join(rng.choice(LYRIC_WORDS) for _ in range(16))


# --- Views (design §14.1): popular at 1,000,000 or more, summed per song ---------------------

def original_views(i: int) -> int | None:
    if i % 9 == 0:
        return 2_000_000
    return 30_000 if i % 2 == 0 else None


REMIX_VIEWS = {3: 100_000, 45: 100_000, 90: 100_000, 130: 980_000}
POPULAR_BY_VIEWS = {i for i in ORIGINALS if i % 9 == 0} | {130}   # 130: 30,000 + 980,000


def videos() -> dict[str, tuple[int, str]]:
    out = {}
    for i in ORIGINALS:
        if original_views(i) is not None:
            out[f"V{i:010d}"] = (original_views(i), f"{title(i)} - {film(i)}")
    for i, v in REMIX_VIEWS.items():
        out[f"R{i:010d}"] = (v, f"{title(i)} remix")
    return out


def fake_fetch(ids):
    vids = videos()
    return [{"id": i, "snippet": {"title": vids[i][1], "channelTitle": "c"},
             "statistics": {"viewCount": str(vids[i][0])}} for i in ids if i in vids]


# --- Source database --------------------------------------------------------------------

def _q(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, list):
        return "ARRAY[" + ", ".join(_q(x) for x in v) + "]::varchar[]"
    return "'" + str(v).replace("'", "''") + "'"


def rows() -> list[dict]:
    out = []
    for i in ORIGINALS:
        out.append({"song_id": f"o{i:03d}", "song_title_en": title(i),
                    "song_title_dn": DEVANAGARI.get(i, (None, None))[1],
                    "singers": ["Lata Mangeshkar" if i % 2 else "Mohammed Rafi"],
                    "music_directors": [f"Composer {i // 4}"], "album": film(i),
                    "release_year": year(i), "categories": None,
                    "video_url": (f"https://www.youtube.com/embed/V{i:010d}"
                                  if original_views(i) is not None else None),
                    "lyrics": lyrics(i)})
    for i in REMIXES:
        out.append({"song_id": f"r{i:03d}", "song_title_en": title(i), "song_title_dn": None,
                    "singers": ["DJ Remix"], "music_directors": ["DJ Mix"],
                    "album": REMIX_ALBUM, "release_year": REMIX_YEAR,
                    "categories": ["Remix Songs"],
                    "video_url": f"https://www.youtube.com/embed/R{i:010d}",
                    "lyrics": lyrics(i)})
    for n, (i, y) in enumerate(sorted(REISSUES.items())):
        out.append({"song_id": f"c{i:03d}", "song_title_en": title(i), "song_title_dn": None,
                    "singers": ["Lata Mangeshkar"], "music_directors": [f"Composer {n}x"],
                    "album": REISSUE_ALBUM, "release_year": y, "categories": None,
                    "video_url": None, "lyrics": lyrics(i)})
    return out


COLUMNS = ["song_id", "song_title_en", "song_title_dn", "singers", "music_directors", "album",
           "release_year", "categories", "video_url"]


def source_sql() -> str:
    values = ",\n".join("(" + ", ".join(_q(r[c]) for c in COLUMNS) + ")" for r in rows())
    return f"""
CREATE TABLE public.songs (
    song_id varchar PRIMARY KEY, song_infolinks varchar[], song_title_en varchar,
    song_title_dn varchar, singers varchar[], music_directors varchar[], actors varchar[],
    lyricist varchar[], album varchar, release_year smallint, categories varchar[],
    audio_url varchar, video_url varchar, lyrics_text_file varchar, lyrics_image_file varchar,
    lyrics_text_en text, lyrics_text_dn text, created_at timestamptz, updated_at timestamptz
);
INSERT INTO public.songs ({", ".join(COLUMNS)}) VALUES
{values};
"""


def lyrics_folders(root: Path) -> tuple[Path, Path]:
    roman, deva = root / "roman", root / "devanagari"
    roman.mkdir()
    deva.mkdir()
    for r in rows():
        (roman / f"{r['song_id']}.txt").write_text(r["lyrics"] + "\n", encoding="utf-8")
    return roman, deva


# --- List files (design §14.1 steps 2-5) ---------------------------------------------------

BBG = (0, 5, 10, 15, 20, 25, 45, 60, 80)
CHHAYA = (5, 10, 45, 60, 100, 120, 130, 160)
PFKS = (0, 5, 25, 30)
BINACA = (10, 100, 130)
WEAK_FILM = 140
"""A Chhaya Geet entry whose film is misspelt: below P-05, so the exact rule leaves it weak;
the list rules match it at P-15 (slice 8b)."""

HEADER = ["list", "entry_no", "title", "film", "year", "singers", "music_director", "rank",
          "episode_date", "source_url"]


def _entry(list_name, n, i, **over):
    row = {"list": list_name, "entry_no": n, "title": title(i), "film": film(i),
           "year": year(i) or "", "singers": "", "music_director": "", "rank": "",
           "episode_date": "", "source_url": ""}
    row.update(over)
    return row


def list_entries() -> list[dict]:
    out = []
    for n, i in enumerate(BBG, 1):
        out.append(_entry("Bhoole Bisre Geet", n, i, episode_date="1975-03-0" + str(n % 9 + 1)))
    out.append(_entry("Bhoole Bisre Geet", 98, 1, title=""))                   # bad: no title
    for n, i in enumerate(CHHAYA, 1):
        out.append(_entry("Chhaya Geet", n, i, singers="Lata Mangeshkar; Mohammed Rafi"))
    out.append(_entry("Chhaya Geet", 50, 130, film=REMIX_ALBUM, year=REMIX_YEAR))  # remix
    f = film(WEAK_FILM)
    out.append(_entry("Chhaya Geet", 51, WEAK_FILM, film=f[:-1] + "aa"))      # weak
    for n, i in enumerate(PFKS, 1):
        out.append(_entry("Purani Filmon Ka Sangeet", n, i))
    out.append(_entry("Purani Filmon Ka Sangeet", 20, 0, title="Koi Aur Geet",
                      film="Anjaan Kahani", year=1948))                         # unmatched
    out.append(_entry("Purani Filmon Ka Sangeet", 21, 2, year="19x5"))          # bad: year
    for n, i in enumerate(BINACA, 1):
        out.append(_entry("Binaca Geetmala", n, i, rank=n,
                          music_director="Composer A; Composer B"))
    out.append(_entry("Binaca Geetmala", 10, 180, title=DEVANAGARI[180][1], rank=10))
    out.append(_entry("Binaca Geetmala", 11, 200, title="Yeh Raat", rank=11))  # ambiguous
    return out


def write_lists(path: Path, entries: list[dict] | None = None) -> Path:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, HEADER)
        w.writeheader()
        w.writerows(entries if entries is not None else list_entries())
    return path


# Expected outcomes, worked out by hand from the sets above.
def _outcomes(entries: int, exact: int, by_list: int = 0, ambiguous: int = 0, weak: int = 0,
              unmatched: int = 0, bad: int = 0) -> dict[str, int]:
    return {"entries": entries, "matched": exact + by_list, "matched_exact": exact,
            "matched_list": by_list, "matched_credits": 0, "matched_family": 0,
            "matched_spelling": 0, "matched_spelling_credits": 0, "matched_spelling_family": 0,
            "ambiguous": ambiguous, "weak": weak, "unmatched": unmatched, "bad": bad}


EXPECTED_ENTRIES = {
    "list_bhoole_bisre_geet": _outcomes(10, 9, bad=1),
    # The misspelt film (WEAK_FILM) is below P-05 but within P-15: the list rules match it
    # (slice 8b, product owner 2026-12-24).
    "list_chhaya_geet": _outcomes(10, 9, by_list=1),
    "list_purani_filmon_ka_sangeet": _outcomes(6, 4, unmatched=1, bad=1),
    "list_binaca_geetmala": _outcomes(5, 4, ambiguous=1),
}
LIST_SCORE = {0: 2, 5: 3, 10: 3, 15: 1, 20: 1, 25: 2, 30: 1, 45: 2, 60: 2, 80: 1, 100: 2,
              120: 1, 130: 2, 140: 1, 160: 1, 180: 1}
POPULAR_BY_LISTS = {i for i, n in LIST_SCORE.items() if n >= 2}
WATCH_LIST = {i for i, n in LIST_SCORE.items() if n == 1}
POPULAR = POPULAR_BY_VIEWS | POPULAR_BY_LISTS
