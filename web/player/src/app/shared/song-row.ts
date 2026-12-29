import { ChangeDetectionStrategy, Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ROLE, status } from '../core/labels';
import { SongCard } from '../core/types';
import { ViewService } from '../core/view';
import { Art } from './art';
import { NameView } from './name';

/** A song in a list: number, art box, title, singers and film, year. */
@Component({
  selector: 'v-song-row',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, Art, NameView],
  template: `
    <a class="row" [routerLink]="['/songs', song().id]">
      @if (n()) {<span class="row-n">{{ n() }}</span>}
      <v-art class="row-art" [id]="song().id" />
      <span class="row-main">
        <span class="row-title"><v-name [name]="song().title" /></span>
        <span class="row-sub">
          @for (s of song().singers.slice(0, 3); track s.id; let last = $last) {<v-name [name]="s.name" />@if (!last) {, }}
          @if (showFilm() && song().film; as f) { · <v-name [name]="f.name" />}
        </span>
        @if (song().snippet; as snip) {<span class="row-snippet">“{{ snip }}”</span>}
        @if (view.internal()) {
          <span class="internal-text small">{{ internalLine() }}</span>
        }
      </span>
      <span class="row-year">{{ song().year ?? '' }}</span>
    </a>`,
})
export class SongRow {
  protected readonly view = inject(ViewService);
  readonly song = input.required<SongCard>();
  readonly n = input<number | null>(null);
  readonly showFilm = input(true);

  protected readonly internalLine = computed(() => {
    const s = this.song();
    const parts = [status(s.internal?.status)];
    if (s.match) parts.push(`matched on ${s.match}${s.score ? ` (${s.score})` : ''}`);
    if (s.roles?.length) parts.push(s.roles.map((r) => ROLE[r] ?? r).join(', '));
    if (s.internal?.views != null) parts.push(`${s.internal.views.toLocaleString('en-IN')} views`);
    return parts.filter(Boolean).join(' · ');
  });
}
