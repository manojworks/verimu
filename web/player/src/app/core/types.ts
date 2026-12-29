// The player API's answers (src/verimu/player/queries.py; music player plan §6.3).
// Every name and title comes in both scripts; either may be null (plan §7.2).

export interface Name { en: string | null; dn: string | null; }
export interface Ref { id: number; name: Name; }

export interface SongInternal {
  status: string;
  views: number | null;
}

export interface SongCard {
  id: number;
  title: Name;
  year: number | null;
  film: Ref | null;
  singers: Ref[];
  internal?: SongInternal;
  match?: 'title' | 'credits';
  score?: number;
  snippet?: string | null;
  roles?: string[];
}

export interface Artist { id: number; name: Name; songs: number; roles: string[]; }
export interface FilmCard { id: number; name: Name; year: number | null; songs: number; }
export interface Category { id: number; name: string; kind: string; songs: number; }
export interface Decade { decade: number; songs: number; }

export interface Summary {
  catalog_songs: number; catalog_popular: number; catalog_long_tail: number;
  reviewed: number; reviewed_popular: number; reviewed_long_tail: number;
  run_id: number | null; updated_at: string;
}

export interface Home {
  popular: SongCard[];
  categories: Category[];
  decades: Decade[];
  artists: Artist[];
  internal?: { summary: Summary | null };
}

export type TopResult =
  | { kind: 'song'; item: SongCard }
  | { kind: 'artist'; item: Artist }
  | { kind: 'film'; item: FilmCard };

export interface Suggestion { kind: 'song' | 'artist' | 'film'; id: number; name: Name; }

export interface SearchResult {
  query: string;
  top: TopResult | null;
  songs: SongCard[];
  artists: Artist[];
  films: FilmCard[];
  lyrics: SongCard[];
  suggestions: Suggestion[];
}

export interface Attribute {
  origin: 'decision' | 'label' | 'source' | string;
  answer: string | null;
  evidence_kind: string | null;
  decided_at: string | null;
  value: unknown;
  matches: { name: string; catalog_id: number | null; step: string }[] | null;
}

export interface Change { attribute: string; before: unknown; after: unknown; }
export interface HistoryRow {
  attribute: string; reason: string; old: unknown; new: unknown; run_id: number; at: string;
}

export interface SongDetail extends SongCard {
  credits: Record<'singer' | 'music_director' | 'lyricist' | 'actor', Ref[]>;
  categories: { id: number; name: string; kind: string }[];
  lyrics: { roman: string | null; devanagari: string | null };
  more_from_film: SongCard[];
  internal?: SongInternal & {
    reviewed_at: string | null; published_at: string | null; publish_run: number | null;
    list_score: number | null;
    attributes: Record<string, Attribute>;
    curator_changes: Change[];
    lyrics: Record<string, { verdict: string; problem: string | null }>;
    history: HistoryRow[];
  };
}

export interface Linked { linked: boolean; }

export interface PersonDetail {
  id: number;
  name: Name;
  roles: string[];
  years: { from: number; to: number } | null;
  songs: SongCard[];
  films: FilmCard[];
  internal?: Linked & { catalog_person_id: number | null };
}

export interface FilmDetail {
  id: number;
  name: Name;
  album_type: string | null;
  year: number | null;
  songs: SongCard[];
  internal?: Linked & { catalog_album_id: number | null };
}

export interface SongPage { total: number; songs: SongCard[]; }
export interface CategoryPage extends SongPage { id: number; name: string; kind: string; }
export interface DecadePage extends SongPage { decade: number; }
