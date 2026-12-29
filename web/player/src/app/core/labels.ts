// Words shown to people. Internal wording follows the curator app (design §11, §13).

export const ROLE: Record<string, string> = {
  singer: 'Singer', music_director: 'Music director', lyricist: 'Lyricist', actor: 'On screen',
};

export const ROLE_PLURAL: Record<string, string> = {
  singer: 'Singers', music_director: 'Music director', lyricist: 'Lyricist', actor: 'On screen',
};

export const ROLE_AS: Record<string, string> = {
  singer: 'As singer', music_director: 'As music director', lyricist: 'As lyricist',
  actor: 'On screen',
};

/** The published attribute behind each credit row (src/verimu/catalog/publish/build.py). */
export const ROLE_ATTRIBUTE: Record<string, string> = {
  singer: 'singers', music_director: 'music_director', lyricist: 'lyricist', actor: 'actors',
};

export const ATTRIBUTE: Record<string, string> = {
  title: 'Title', album: 'Film', release_year: 'Release year', singers: 'Singers',
  music_director: 'Music director', lyricist: 'Lyricist', actors: 'On screen',
  categories: 'Categories', lyrics_roman: 'Lyrics (English letters)',
  lyrics_devanagari: 'Lyrics (Devanagari)',
};

/** A song's published status. `text_golden` comes with slice 9 and shows as Verified. */
export function status(s: string | undefined): string {
  if (s === 'text_golden') return 'Verified';
  if (s === 'reviewed') return 'Reviewed';
  return s ? s.replace(/_/g, ' ') : '';
}

export interface Mark { text: string; verified: boolean; }

/** How a value is known: the internal view's mark under each value. */
export function mark(a: { origin: string; answer: string | null } | undefined): Mark {
  if (!a || a.origin === 'source') return { text: 'Not reviewed yet', verified: false };
  if (a.origin === 'decision') return { text: 'Curator decision', verified: true };
  switch (a.answer) {
    case 'confirm': return { text: 'Confirmed by the curator', verified: true };
    case 'correct': return { text: 'Corrected by the curator', verified: true };
    case 'absent': return { text: 'Curator: not on record', verified: true };
    case 'unknown': return { text: 'Curator: unknown', verified: true };
    default: return { text: 'Reviewed', verified: true };
  }
}

const EVIDENCE: Record<string, string> = {
  citation: 'a citation', assertion: "the curator's statement", absent: 'no record found',
};

/** The longer "how we know" line. */
export function why(a: { origin: string; answer: string | null; evidence_kind: string | null;
                         matches?: { step: string }[] | null } | undefined): string {
  if (!a || a.origin === 'source') return 'From the source data; not checked yet';
  const ev = a.evidence_kind ? EVIDENCE[a.evidence_kind] ?? a.evidence_kind : null;
  const parts = [mark(a).text + (ev ? `, on ${ev}` : '')];
  const steps = (a.matches ?? []).map((m) => STEP[m.step]).filter(Boolean);
  if (steps.length) parts.push([...new Set(steps)].join('; '));
  return parts.join(' · ');
}

/** How a published name was linked to the catalog (plan §5.2). */
export const STEP: Record<string, string> = {
  decision: 'linked by a reviewer (name link)',
  source: 'as credited in the source',
  credited: 'linked to the person already credited',
  by_name: 'matched by name (to be checked)',
  unlinked: 'known only by the name, not linked',
  unknown: 'a reviewer could not tell who it is; the name as typed',
};

export const VERDICT: Record<string, string> = {
  right: 'Checked: right song, complete',
  not_reviewed: 'Not checked yet',
  wrong: 'Marked wrong by the curator (hidden)',
};

export function show(v: unknown): string {
  if (v === null || v === undefined || v === '') return '—';
  if (typeof v === 'string' || typeof v === 'number') return String(v);
  if (Array.isArray(v)) {
    return v.map((x) => (typeof x === 'object' && x && 'name' in x
      ? String((x as { name: unknown }).name) : show(x))).join(', ') || '—';
  }
  if (typeof v === 'object') {
    const o = v as Record<string, unknown>;
    if ('en' in o || 'dn' in o) return [o['en'], o['dn']].filter(Boolean).join(' / ') || '—';
    if ('name' in o) return String(o['name']);
    if ('verdict' in o) return VERDICT[String(o['verdict'])] ?? String(o['verdict']);
  }
  return JSON.stringify(v);
}
