import { ChangeDetectionStrategy, Component, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { status } from '../core/labels';
import { SongCard } from '../core/types';
import { ViewService } from '../core/view';
import { Art } from './art';
import { NameView } from './name';

/** A song in a grid: art box, title, singer and film. */
@Component({
  selector: 'v-song-tile',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, Art, NameView],
  template: `
    <a class="tile" [routerLink]="['/songs', song().id]">
      <v-art [id]="song().id" />
      <span class="tile-title"><v-name [name]="song().title" /></span>
      <span class="tile-sub">
        @for (s of song().singers.slice(0, 2); track s.id; let last = $last) {<v-name [name]="s.name" />@if (!last) {, }}
        @if (showFilm() && song().film; as f) { · <v-name [name]="f.name" />}
      </span>
      @if (view.internal() && song().internal; as i) {
        <span class="internal-text small">{{ status(i.status) }}@if (i.views !== null) { · {{ i.views.toLocaleString('en-IN') }} views}</span>
      }
    </a>`,
})
export class SongTile {
  protected readonly view = inject(ViewService);
  protected readonly status = status;
  readonly song = input.required<SongCard>();
  readonly showFilm = input(true);
}
