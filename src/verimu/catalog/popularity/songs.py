"""Songs for popularity (design §14.1, D-1 version 3).

A song is the set of recordings with the same title and the same lyrics. Composer, singers
and year are not considered. Recordings without lyrics are never grouped. The grouping is
used only to compute popularity: it merges nothing and creates no review items.

Everything here is a pure function of plain records, so it can be tested without a database;
`load` (in trial.py) builds the records from the catalog.
"""

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from rapidfuzz import fuzz

LYRICS_SAME = 85
"""Token-set similarity (0-100) of lyrics keys at or above which two same-title recordings
are the same song (product owner, 2026-12-14)."""
LYRICS_BORDERLINE = 70
"""Pairs from here up to LYRICS_SAME are listed by the trial so the threshold can be checked."""

TITLE_SAME = 90
"""Token-sort similarity (0-100) of title keys at or above which two different spellings
count as the same title (product owner, 2026-12-15). Lyrics must still match."""

JUNK_TITLE_KEYS = frozenset({"list of songs"})
"""Title keys that are scraping faults, not titles: such recordings are never grouped."""

COMPILATION_MIN_YEARS = 3
COMPILATION_MIN_COMPOSER_SETS = 3
"""An album whose recordings span this many release years or composer sets is treated as a
compilation, so its recordings are not chosen as a song's original (design §1)."""

_MEDLEY = re.compile(r"\b(medley|mash[\s-]?up|jukebox|non[\s-]?stop|back\s*to\s*back)\b"
                     r"|ज्यूकबॉक्स|जूकबॉक्स|ज्यूक बॉक्स|मेडली|मैशअप|नॉन[\s-]?स्टॉप",
                     re.IGNORECASE)


@dataclass(frozen=True)
class Rec:
    id: int
    title_key: str | None
    year: int | None = None
    album_id: int | None = None
    composers: frozenset[int] = frozenset()
    remix: bool = False
    lyrics_roman: str | None = None
    """Comparison key of the Roman lyrics."""
    lyrics_devanagari: str | None = None
    """Comparison key of the Devanagari lyrics."""
    video: str | None = None
    """Video id of the linked video."""

    @property
    def has_lyrics(self) -> bool:
        return bool(self.lyrics_roman or self.lyrics_devanagari)


def lyrics_similarity(a: Rec, b: Rec) -> float | None:
    """Similarity of two recordings' lyrics within one script (Roman first), or None if
    they have no lyrics in a common script."""
    if a.lyrics_roman and b.lyrics_roman:
        return fuzz.token_set_ratio(a.lyrics_roman, b.lyrics_roman)
    if a.lyrics_devanagari and b.lyrics_devanagari:
        return fuzz.token_set_ratio(a.lyrics_devanagari, b.lyrics_devanagari)
    return None


@dataclass(frozen=True)
class Pair:
    a: int
    b: int
    score: float


@dataclass
class Grouping:
    song_of: dict[int, int]
    """Recording id -> song id (the smallest recording id in the song)."""
    pairs_compared: int = 0
    borderline: list[Pair] = field(default_factory=list)
    shared_title_recordings: int = 0
    shared_title_without_lyrics: int = 0
    junk_title_recordings: int = 0
    near_title_pairs: int = 0
    joined_by_near_title: int = 0

    def members(self) -> dict[int, list[int]]:
        out: dict[int, list[int]] = defaultdict(list)
        for rec, song in self.song_of.items():
            out[song].append(rec)
        return out


def near_title_pairs(keys: Iterable[str], cutoff: int = TITLE_SAME) -> list[tuple[str, str]]:
    """Pairs of different title keys that score at least `cutoff` on token-sort similarity
    (spelling variants such as "hasin" and "hasi").

    Each title is compared only with titles that share one of its two rarest words (three
    letters or more): two titles this similar share most words, so this misses almost
    nothing while avoiding a comparison of every title with every other."""
    keys = sorted(set(keys))
    words = [[w for w in set(k.split()) if len(w) >= 3] for k in keys]
    postings: dict[str, list[int]] = defaultdict(list)
    for i, ws in enumerate(words):
        for w in ws:
            postings[w].append(i)
    pairs = []
    for i, ws in enumerate(words):
        rare = sorted(ws, key=lambda w: (len(postings[w]), w))[:2]
        candidates = {j for w in rare for j in postings[w] if j > i}
        for j in sorted(candidates):
            if fuzz.token_sort_ratio(keys[i], keys[j], score_cutoff=cutoff):
                pairs.append((keys[i], keys[j]))
    return pairs


def group_songs(recs: Iterable[Rec]) -> Grouping:
    """Group recordings into songs: same (or nearly the same) title and the same lyrics."""
    recs = list(recs)
    parent = {r.id: r.id for r in recs}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    by_title: dict[str, list[Rec]] = defaultdict(list)
    g = Grouping(song_of={})
    for r in recs:
        if not r.title_key:
            continue
        if r.title_key in JUNK_TITLE_KEYS:
            g.junk_title_recordings += 1
            continue
        by_title[r.title_key].append(r)
    for same_title in by_title.values():
        if len(same_title) > 1:
            g.shared_title_recordings += len(same_title)
            g.shared_title_without_lyrics += sum(1 for r in same_title if not r.has_lyrics)

    with_lyrics = {k: sorted((r for r in rs if r.has_lyrics), key=lambda r: r.id)
                   for k, rs in by_title.items()}
    with_lyrics = {k: rs for k, rs in with_lyrics.items() if rs}
    candidates: list[tuple[Rec, Rec, bool]] = []
    for rs in with_lyrics.values():
        candidates += [(a, b, False) for i, a in enumerate(rs) for b in rs[i + 1:]]
    near = near_title_pairs(with_lyrics)
    g.near_title_pairs = len(near)
    for ka, kb in near:
        candidates += [(a, b, True) for a in with_lyrics[ka] for b in with_lyrics[kb]]

    for a, b, near_title in candidates:
        score = lyrics_similarity(a, b)
        if score is None:
            continue
        g.pairs_compared += 1
        if score >= LYRICS_SAME:
            ra, rb = find(a.id), find(b.id)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
                g.joined_by_near_title += near_title
        elif score >= LYRICS_BORDERLINE:
            g.borderline.append(Pair(min(a.id, b.id), max(a.id, b.id), score))
    g.song_of = {r.id: find(r.id) for r in recs}
    return g


def compilation_albums(recs: Iterable[Rec]) -> set[int]:
    years: dict[int, set[int]] = defaultdict(set)
    composers: dict[int, set[frozenset[int]]] = defaultdict(set)
    for r in recs:
        if r.album_id is None:
            continue
        if r.year is not None:
            years[r.album_id].add(r.year)
        if r.composers:
            composers[r.album_id].add(r.composers)
    return ({a for a, ys in years.items() if len(ys) >= COMPILATION_MIN_YEARS}
            | {a for a, cs in composers.items() if len(cs) >= COMPILATION_MIN_COMPOSER_SETS})


def originals(recs: Iterable[Rec], grouping: Grouping, compilations: set[int]) -> dict[int, int]:
    """Song id -> its original recording: the earliest by release year that is neither a
    remix nor on a compilation; if every recording is one of those, the earliest overall.
    Unknown years sort last; ties go to the smaller id."""
    by_id = {r.id: r for r in recs}

    def order(r: Rec) -> tuple[int, int, int]:
        derived = r.remix or (r.album_id in compilations)
        return (int(derived), r.year if r.year is not None else 10_000, r.id)

    return {song: min((by_id[m] for m in members), key=order).id
            for song, members in grouping.members().items()}


TITLE_WORD_MATCH = 80
"""A title word is found in a video title if a video word scores this much (rapidfuzz ratio)."""


def title_matches(title_key: str | None, video_title_key: str) -> bool:
    """Whether a video's title looks like it is about the song: the song title's first word,
    or at least half of its words (three letters or more, the first four), appear in it.
    Video titles often name only the opening words, so the rest may be missing."""
    words = [w for w in (title_key or "").split() if len(w) >= 3][:4]
    if not words:
        return True
    video_words = video_title_key.split()

    def found(w: str) -> bool:
        return any(fuzz.ratio(w, x) >= TITLE_WORD_MATCH for x in video_words)

    return found(words[0]) or 2 * sum(map(found, words)) >= len(words)


GENERIC_VIDEO_WORDS = (
    "full song songs video videos official lyrical lyrics lyric audio hindi title track "
    "version movie film from with feat featuring presents present best superhit super hit "
    "hits romantic sad love remix cover unplugged live original remastered quality bollywood "
    "latest new old classic jukebox")
"""Words in video titles that say nothing about which song it is. They are compared as
comparison keys, so they are folded the same way as the titles."""
_generic_keys: frozenset[str] | None = None


def _generic(key_of) -> frozenset[str]:
    global _generic_keys
    if _generic_keys is None:
        _generic_keys = frozenset(key_of(w) for w in GENERIC_VIDEO_WORDS.split())
    return _generic_keys


_SEGMENT = re.compile(r"[|:\-\u2013\u2014()\[\]\"'/,]+")


def _found_in(word: str, words: set[str], pairs: set[str]) -> bool:
    if word in words or word in pairs:
        return True
    return any(fuzz.ratio(word, x, score_cutoff=TITLE_WORD_MATCH) for x in words | pairs
               if abs(len(x) - len(word)) <= 2)


def video_names_lyrics(video_title: str, lyrics_key: str | None, album_key: str | None,
                       key_of) -> bool:
    """Whether the video's own name for the song appears in the song's lyrics. Video titles
    often use a hook word instead of the opening line ("Gerua" for "Rang De Tu Mohe Gerua").
    The name is the first part of the video title (split at | : - and brackets) that is not
    the film or album name and not generic words; it matches if one of its words of four
    letters or more appears in the lyrics, also as two lyric words written together. A part
    that is the film's name matches if all its words appear in the lyrics (a title track)."""
    if not lyrics_key:
        return False
    lyric_words = set(lyrics_key.split())
    tokens = lyrics_key.split()
    joined = {a + b for a, b in zip(tokens, tokens[1:], strict=False)}
    album_words = set((album_key or "").split())
    generic = _generic(key_of)
    for segment in _SEGMENT.split(video_title):
        seg_key = key_of(segment)
        if not seg_key:
            continue
        words = [w for w in seg_key.split() if w not in generic]
        if not words:
            continue
        if all(w in album_words for w in words):
            # The film's name: a title track names the film in its lyrics.
            named = [w for w in words if len(w) >= 3]
            if named and all(_found_in(w, lyric_words, joined) for w in named):
                return True
            continue
        return any(_found_in(w, lyric_words, joined) for w in words if len(w) >= 4)
    return False


def is_medley(title: str | None) -> bool:
    return bool(title and _MEDLEY.search(title))


@dataclass
class VideoUse:
    credited: dict[int, set[str]]
    """Song id -> videos whose views count for it."""
    medley: set[str] = field(default_factory=set)
    unavailable: set[str] = field(default_factory=set)
    shared_between_songs: set[str] = field(default_factory=set)
    no_count: set[str] = field(default_factory=set)
    """Available videos whose view count is hidden."""
    wrong_song: set[str] = field(default_factory=set)
    """Videos every link to which names a different song."""


@dataclass
class LinkCheck:
    wrong: set[int] = field(default_factory=set)
    """Recordings whose linked video names a different song: the link is not credited."""
    by_lyrics: set[int] = field(default_factory=set)
    """Recordings whose video title does not match the title but names a lyric."""


def check_links(recs: Iterable[Rec], videos: dict[str, dict], lyrics_of: dict[int, str],
                album_key_of: dict[int, str], key_of) -> LinkCheck:
    """Which linked videos are about their recording's song (D-1 version 4): the video
    title matches the song title, or the video's name for the song appears in its lyrics.
    `lyrics_of` needs entries only for recordings whose title does not match."""
    out = LinkCheck()
    for r in recs:
        payload = videos.get(r.video) if r.video else None
        if not payload or not payload.get("available"):
            continue
        title = payload.get("title") or ""
        if title_matches(r.title_key, key_of(title)):
            continue
        # The title is the song's opening line, so it counts as lyrics too (some have none).
        text = f"{r.title_key or ''} {lyrics_of.get(r.id, '')}".strip()
        if video_names_lyrics(title, text, album_key_of.get(r.id), key_of):
            out.by_lyrics.add(r.id)
        else:
            out.wrong.add(r.id)
    return out


def needs_lyrics_check(recs: Iterable[Rec], videos: dict[str, dict], key_of) -> list[int]:
    """Recordings whose linked video's title does not match their title."""
    return [r.id for r in recs if r.video and videos.get(r.video, {}).get("available")
            and not title_matches(r.title_key, key_of(videos[r.video].get("title") or ""))]


def credit_videos(recs: Iterable[Rec], song_of: dict[int, int], videos: dict[str, dict],
                  wrong_links: set[int] = frozenset()) -> VideoUse:
    """Decide which linked videos count for which song (design §14.1):
    links to a different song are dropped; medleys never count; a video linked to several
    recordings counts once if they are all the same song, and for none if they differ."""
    songs_of_video: dict[str, set[int]] = defaultdict(set)
    use_wrong: set[str] = set()
    for r in recs:
        if r.video and r.id in wrong_links:
            use_wrong.add(r.video)
        elif r.video:
            songs_of_video[r.video].add(song_of[r.id])
    use = VideoUse(credited=defaultdict(set), wrong_song=use_wrong - set(songs_of_video))
    for v, songs in songs_of_video.items():
        payload = videos.get(v)
        if payload is None or not payload.get("available"):
            use.unavailable.add(v)
        elif payload.get("views") is None:
            use.no_count.add(v)
        elif is_medley(payload.get("title")):
            use.medley.add(v)
        elif len(songs) > 1:
            use.shared_between_songs.add(v)
        else:
            use.credited[next(iter(songs))].add(v)
    return use


def song_views(use: VideoUse, videos: dict[str, dict]) -> dict[int, int]:
    """Song id -> total views of its credited videos (songs with none are absent)."""
    return {song: sum(videos[v]["views"] for v in vs) for song, vs in use.credited.items() if vs}


def names_in(name_key: str | None, text_key: str) -> bool:
    """Whether a name (film, singer, composer) appears in a video's title and description:
    all its words of three letters or more, each spelled closely enough."""
    words = [w for w in (name_key or "").split() if len(w) >= 3]
    if not words:
        return False
    tokens = text_key.split()
    have = set(tokens)
    joined = {a + b for a, b in zip(tokens, tokens[1:], strict=False)}
    return all(_found_in(w, have, joined) for w in words)


@dataclass(frozen=True)
class SongFacts:
    """What a found upload is matched against (D-1 version 5)."""
    title_key: str | None
    text: str
    """Title and lyrics keys together: the song's words."""
    album_key: str | None
    person_keys: tuple[str, ...]
    """Singers' and composers' name keys."""
    unique_title: bool
    """No other song in the catalog has this title."""


FOUND_TITLE_MATCH = 90
"""A found upload's title must contain the song title this closely (rapidfuzz partial
ratio): search results include many other songs, so the looser checks for the source's own
links are not used for them."""
UNIQUE_TITLE_MIN_WORDS = 3


def title_in(title_key: str | None, video_title_key: str) -> bool:
    """Whether the song title appears, nearly letter for letter, in the video title."""
    if not title_key or len(title_key) < 4:
        return False
    if len(video_title_key) < len(title_key):
        # partial_ratio would look for the shorter video title inside the song title.
        return fuzz.ratio(title_key, video_title_key, score_cutoff=FOUND_TITLE_MATCH) > 0
    return fuzz.partial_ratio(title_key, video_title_key,
                              score_cutoff=FOUND_TITLE_MATCH) > 0


def match_upload(video: dict, song: SongFacts, key_of) -> tuple[bool, str]:
    """Whether an upload found by search is this song (D-1 version 5), and why (or why not).
    Fan and official uploads count alike. The video must be about the song (title or a lyric)
    and name its film, a singer or a composer, unless no other song has the title. The title
    must appear in the video title nearly exactly (search results are mostly other songs)."""
    if not video.get("available") or video.get("views") is None:
        return False, "no count"
    title = video.get("title") or ""
    if is_medley(title):
        return False, "medley"
    title_key = key_of(title)
    if not title_in(song.title_key, title_key):
        return False, "another song"
    text = f"{title_key} {key_of(video.get('description') or '')}"
    if song.album_key and names_in(song.album_key, text):
        return True, "names the film or album"
    if any(names_in(p, text) for p in song.person_keys):
        return True, "names a singer or composer"
    if song.unique_title and len([w for w in (song.title_key or "").split()
                                  if len(w) >= 3]) >= UNIQUE_TITLE_MIN_WORDS:
        return True, "unique title"
    return False, "title shared with another song, and no film or person named"
