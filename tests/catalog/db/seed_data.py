"""A small source database and lyrics folders that exercise every seed rule (design §5.6),
shared by the seed and curator-app tests."""

from pathlib import Path

from sqlalchemy import Engine

from verimu.catalog import stages
from verimu.catalog.adapters import pg_source
from verimu.catalog.seed.mapping import Mapping, load_mapping

ROOT = Path(__file__).resolve().parents[3]
MAPPING_PATH = ROOT / "config" / "source_mapping.yaml"

# The real table's columns (design §1), with songs chosen to exercise every seed rule.
SOURCE_SQL = """
CREATE TABLE public.songs (
    song_id varchar PRIMARY KEY, song_infolinks varchar[], song_title_en varchar,
    song_title_dn varchar, singers varchar[], music_directors varchar[], actors varchar[],
    lyricist varchar[], album varchar, release_year smallint, categories varchar[],
    audio_url varchar, video_url varchar, lyrics_text_file varchar, lyrics_image_file varchar,
    lyrics_text_en text, lyrics_text_dn text, created_at timestamptz, updated_at timestamptz
);
INSERT INTO public.songs (song_id, song_infolinks, song_title_en, song_title_dn, singers,
    music_directors, actors, lyricist, album, release_year, categories, lyrics_text_en,
    lyrics_text_dn) VALUES
 ('s1', '{https://www.hindigeetmala.net/song/lag_ja_gale.htm}', 'Lag Ja Gale', 'लग जा गले',
  '{Lata Mangeshkar}', '{Madan Mohan}', '{Sadhana}', '{Raja Mehdi Ali Khan}', 'Woh Kaun Thi',
  1964, '{Romantic Songs, Sad Songs}', E'\\uFEFFLag ja gale', 'लग जा गले'),
 ('s2', '{https://www.hindigeetmala.net/song/naina_barse.htm}', 'Naina  Barse', 'नैना बरसे',
  '{" Lata Mangeshkar "}', '{Madan Mohan}', NULL, '{Raja Mehdi Ali Khan}', 'Woh Kaun Thi',
  1964, NULL, 'Naina barse rimjhim', NULL),
 ('s3', '{https://www.hindilyrics4u.com/song/dum_maro_dum.htm}', 'Dum Maro Dum',
  'Dum Maro Dum', '{Asha Bhosle}', '{R. D. Burman}', NULL, '{Anand Bakshi}',
  'Hare Rama Hare Krishna', 1971, NULL, 'Dum maro dum', NULL),
 ('s4', '{https://www.hindigeetmala.net/song/kya_hua.htm}', 'Kya Hua Tera Wada',
  'क्या हुआ तेरा Wada', '{Mohammed Rafi, Sushma Shrestha}', '{R. D. Burman}', NULL,
  '{Majrooh Sultanpuri}', 'Hum Kisise Kum Naheen', 1977, NULL, NULL, NULL),
 ('s5', '{}', 'Duo Song', NULL, '{}', '{Simon & Diamond}', NULL, NULL, 'Bobby', 1973,
  NULL, NULL, NULL),
 ('s6', '{}', 'Another Bobby', '', '{}', NULL, NULL, NULL, 'Bobby', 1800, NULL, NULL, NULL);
"""


def lyrics_folders(tmp_path: Path) -> tuple[Path, Path]:
    roman, deva = tmp_path / "roman", tmp_path / "devanagari"
    roman.mkdir()
    deva.mkdir()
    (roman / "s1.txt").write_text("Lag ja gale\n")    # same as the DB, which has a BOM
    (roman / "s2.txt").write_text("Naina barse rim jhim\n")      # differs from the database
    (roman / "s4.txt").write_bytes(b"Kya hua\x00 tera wada\n")     # not in the DB; a NUL
    (roman / "zz.txt").write_text("No such song\n")              # orphan
    (deva / "s1.txt").write_text("﻿लग जा गले\r\n", encoding="utf-8")
    return roman, deva


def build_seeded(catalog: Engine, source_url: str, folder: Path, seed: bool = True) -> Mapping:
    """Ingest the test source and lyrics into `catalog`, freeze, and (by default) seed."""
    mapping = load_mapping(MAPPING_PATH)
    source = pg_source.make_source_engine(source_url)
    stages.ingest_pg(catalog, source, mapping.raw)
    source.dispose()
    roman, deva = lyrics_folders(folder)
    stages.ingest_lyrics(catalog, "roman", roman, None)
    stages.ingest_lyrics(catalog, "devanagari", deva, None)
    stages.freeze(catalog)
    if seed:
        stages.seed(catalog, mapping)
    return mapping
