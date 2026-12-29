import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Api } from '../core/api';
import { loadFrom } from '../core/load';
import { ViewService } from '../core/view';
import { TINTS } from '../shared/art';
import { ArtistTile } from '../shared/artist-tile';
import { SearchBox } from '../shared/search-box';
import { SongTile } from '../shared/song-tile';
import { Progress } from './summary';

const MOODS_SHOWN = 8;

/** Home (plan §7.1): search, popular now, moods, decades, artists. */
@Component({
  selector: 'v-home',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, SearchBox, SongTile, ArtistTile, Progress],
  template: `
    <section class="hero">
      <p class="muted">{{ greeting }}</p>
      <h1>What would you like to hear?</h1>
      <v-search-box size="big" inputId="q-home" />
    </section>

    @if (data().value; as d) {
      @if (view.internal()) { <v-progress [summary]="d.internal?.summary" /> }

      @if (d.popular.length) {
        <section class="block" aria-labelledby="h-popular">
          <h2 id="h-popular">Popular now</h2>
          <div class="grid tiles scroll-phone">
            @for (s of d.popular; track s.id) { <v-song-tile [song]="s" /> }
          </div>
        </section>
      }

      @if (d.categories.length) {
        <section class="block" id="moods" aria-labelledby="h-moods">
          <h2 id="h-moods">Browse by mood</h2>
          <div class="grid moods">
            @for (c of moods(); track c.id; let i = $index) {
              <a class="mood" [routerLink]="['/moods', c.id]" [style.background]="tint(i)">{{ c.name }}</a>
            }
          </div>
          @if (d.categories.length > shown) {
            <button type="button" class="link-like" (click)="allMoods.set(!allMoods())">
              {{ allMoods() ? 'Fewer moods' : 'All ' + d.categories.length + ' moods' }}</button>
          }
        </section>
      }

      @if (d.decades.length) {
        <section class="block" aria-labelledby="h-decades">
          <h2 id="h-decades">By decade</h2>
          <div class="chips">
            @for (x of d.decades; track x.decade) {
              <a class="chip big" [routerLink]="['/decades', x.decade]">{{ x.decade }}s</a>
            }
          </div>
        </section>
      }

      @if (d.artists.length) {
        <section class="block" aria-labelledby="h-artists">
          <h2 id="h-artists">Artists</h2>
          <div class="artists scroll-phone">
            @for (a of d.artists; track a.id) { <v-artist-tile [artist]="a" /> }
          </div>
        </section>
      }
    } @else if (data().status === 'error') {
      <p class="error">The catalog can't be reached just now. Please try again in a moment.</p>
    }
  `,
})
export class HomePage {
  private readonly api = inject(Api);
  protected readonly view = inject(ViewService);
  protected readonly data = loadFrom(() => this.view.internal(), (i) => this.api.home(i));
  protected readonly allMoods = signal(false);
  protected readonly shown = MOODS_SHOWN;
  protected readonly moods = computed(() => {
    const all = this.data().value?.categories ?? [];
    return this.allMoods() ? all : all.slice(0, MOODS_SHOWN);
  });
  protected readonly greeting = greet(new Date().getHours());
  protected readonly tint = (i: number) => TINTS[(i + 4) % TINTS.length];
}

export function greet(hour: number): string {
  return hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
}
