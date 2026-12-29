import { NgTemplateOutlet } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';
import { of } from 'rxjs';

import { Api, SearchType } from '../core/api';
import { ROLE } from '../core/labels';
import { loadFrom } from '../core/load';
import { text } from '../core/script';
import { SearchResult } from '../core/types';
import { ViewService } from '../core/view';
import { Art, initials } from '../shared/art';
import { ArtistTile } from '../shared/artist-tile';
import { NameView } from '../shared/name';
import { SearchBox } from '../shared/search-box';
import { SongRow } from '../shared/song-row';
import { Nothing } from './nothing';

const TABS: { type: SearchType; label: string }[] = [
  { type: 'all', label: 'All' }, { type: 'songs', label: 'Songs' },
  { type: 'artists', label: 'Artists' }, { type: 'films', label: 'Films' },
  { type: 'lyrics', label: 'Lyrics' },
];

/** Search results (plan §7.1): tabs, a top result, songs, artists, films and lyrics. */
@Component({
  selector: 'v-search',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [NgTemplateOutlet, RouterLink, SearchBox, SongRow, ArtistTile, NameView, Art, Nothing],
  templateUrl: './search.html',
})
export class SearchPage {
  private readonly api = inject(Api);
  protected readonly view = inject(ViewService);
  readonly q = input<string | undefined>();
  readonly type = input<string | undefined>();

  protected readonly tabs = TABS;
  protected readonly ROLE = ROLE;
  protected readonly query = computed(() => (this.q() ?? '').trim());
  protected readonly kind = computed<SearchType>(() =>
    TABS.some((t) => t.type === this.type()) ? (this.type() as SearchType) : 'all');

  protected readonly result = loadFrom(
    () => ({ q: this.query(), type: this.kind(), internal: this.view.internal() }),
    (k) => (k.q ? this.api.search(k.q, k.type, k.internal) : of(null as SearchResult | null)));

  protected readonly empty = computed(() => {
    const r = this.result().value;
    return !!r && !r.songs.length && !r.artists.length && !r.films.length && !r.lyrics.length;
  });

  protected initials(r: SearchResult): string {
    const t = r.top;
    if (!t) return '';
    return initials(text(t.kind === 'song' ? t.item.title : t.item.name, this.view.script()));
  }
}
