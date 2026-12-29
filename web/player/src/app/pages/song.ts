import {
  ChangeDetectionStrategy, Component, computed, effect, inject, input, signal,
} from '@angular/core';
import { Title } from '@angular/platform-browser';
import { RouterLink } from '@angular/router';

import { Api } from '../core/api';
import {
  ATTRIBUTE, Mark, ROLE, ROLE_ATTRIBUTE, ROLE_PLURAL, VERDICT, mark, show, status, why,
} from '../core/labels';
import { loadFrom } from '../core/load';
import { otherScript, pick } from '../core/script';
import { Ref, SongDetail } from '../core/types';
import { ViewService } from '../core/view';
import { NowShowing } from '../now';
import { Art } from '../shared/art';
import { NameView } from '../shared/name';
import { SongTile } from '../shared/song-tile';
import { Nothing } from './nothing';

interface CreditRow {
  label: string;
  people?: Ref[];
  film?: Ref;
  value?: string;
  mark: Mark;
  why: string;
}

type LyricsScript = 'roman' | 'devanagari';

/** The song page (plan §7.1): credits, categories, lyrics, more from the film. */
@Component({
  selector: 'v-song',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, Art, NameView, SongTile, Nothing],
  templateUrl: './song.html',
})
export class SongPage {
  private readonly api = inject(Api);
  protected readonly view = inject(ViewService);
  private readonly now = inject(NowShowing);
  private readonly title = inject(Title);
  readonly id = input.required<string>();

  protected readonly data = loadFrom(
    () => ({ id: Number(this.id()), internal: this.view.internal() }),
    (k) => this.api.song(k.id, k.internal));
  protected readonly song = computed(() => {
    const v = this.data().value;
    return v && v.id === Number(this.id()) ? v : undefined;
  });

  protected readonly heading = computed(() => pick(this.song()?.title, this.view.script()));
  protected readonly second = computed(() => otherScript(this.song()?.title, this.heading()));
  protected readonly showWhy = signal(false);
  protected readonly shared = signal('');
  protected readonly status = status;
  protected readonly VERDICT = VERDICT;
  protected readonly ATTRIBUTE = ATTRIBUTE;
  protected readonly show = show;

  protected readonly credits = computed<CreditRow[]>(() => {
    const s = this.song();
    if (!s) return [];
    const attrs = s.internal?.attributes ?? {};
    const rows: CreditRow[] = [];
    for (const role of ['singer', 'music_director', 'lyricist', 'actor'] as const) {
      const people = s.credits[role];
      if (!people.length) continue;
      const a = attrs[ROLE_ATTRIBUTE[role]];
      rows.push({ label: people.length > 1 ? ROLE_PLURAL[role] : ROLE[role], people,
                  mark: mark(a), why: why(a) });
    }
    if (s.film) rows.push({ label: 'Film', film: s.film, mark: mark(attrs['album']),
                            why: why(attrs['album']) });
    if (s.year) rows.push({ label: 'Released', value: String(s.year),
                            mark: mark(attrs['release_year']), why: why(attrs['release_year']) });
    return rows;
  });

  protected readonly categoriesMark = computed(() =>
    mark(this.song()?.internal?.attributes?.['categories']));

  // Lyrics: the preferred script when there; the switch only when both exist (plan §7.2).
  private readonly lyricsChoice = signal<LyricsScript | null>(null);
  protected readonly lyricsBoth = computed(() =>
    !!this.song()?.lyrics.roman && !!this.song()?.lyrics.devanagari);
  protected readonly lyricsScript = computed<LyricsScript | null>(() => {
    const l = this.song()?.lyrics;
    if (!l) return null;
    const want = this.lyricsChoice() ?? (this.view.script() === 'dn' ? 'devanagari' : 'roman');
    if (l[want]) return want;
    const other = want === 'roman' ? 'devanagari' : 'roman';
    return l[other] ? other : null;
  });
  protected readonly lyricsText = computed(() => {
    const s = this.lyricsScript();
    return s ? this.song()!.lyrics[s] : null;
  });

  constructor() {
    effect(() => {
      const s = this.song();
      if (!s) return;
      this.now.song.set({ id: s.id, title: s.title });
      this.title.setTitle(`${this.heading()?.text ?? 'Song'} · Verimu`);
    });
  }

  protected setLyrics(s: LyricsScript): void {
    this.lyricsChoice.set(s);
  }

  /** Share opens the phone's share sheet, or copies the link on a computer. */
  protected async share(s: SongDetail): Promise<void> {
    const url = location.origin + `/songs/${s.id}`;
    try {
      if (navigator.share) {
        await navigator.share({ title: this.heading()?.text, url });
        return;
      }
      await navigator.clipboard.writeText(url);
      this.shared.set('Link copied');
    } catch {
      this.shared.set('');
    }
  }

  protected date(d: string | null | undefined): string {
    return d ? new Date(d).toLocaleDateString('en-GB', { day: 'numeric', month: 'short',
                                                       year: 'numeric' }) : '';
  }
}
