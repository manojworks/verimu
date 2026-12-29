import { ChangeDetectionStrategy, Component, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { Api } from '../core/api';
import { loadFrom } from '../core/load';
import { Suggestion } from '../core/types';
import { ViewService } from '../core/view';
import { NameView } from '../shared/name';
import { SongTile } from '../shared/song-tile';
import { Progress } from './summary';

/** "Song not found" (plan §7.1): says the song is not there yet, with suggestions and
 * popular songs. Also used for an unknown address or id. */
@Component({
  selector: 'v-nothing',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, NameView, SongTile, Progress],
  template: `
    <section class="nothing">
      <svg width="52" height="52" viewBox="0 0 24 24" fill="none" stroke="#F2A93B" stroke-width="1.6" aria-hidden="true"><circle cx="11" cy="11" r="7"></circle><path d="M20 20l-4-4M8.5 11h5"></path></svg>
      <h1>{{ heading() }}</h1>
      <p class="lead">New songs are added all the time. Check the spelling, or try the film or a singer's name.</p>
      @if (suggestions().length) {
        <div class="chips">
          <span class="muted">Did you mean</span>
          @for (s of suggestions(); track s.kind + s.id) {
            <a class="chip" [routerLink]="link(s)"><v-name [name]="s.name" /></a>
          }
        </div>
      }
    </section>
    @if (home().value; as d) {
      @if (view.internal()) { <v-progress [summary]="d.internal?.summary" /> }
      <section class="block" aria-labelledby="h-popular-nf">
        <h2 id="h-popular-nf">Popular now</h2>
        <div class="grid tiles">
          @for (s of d.popular.slice(0, 5); track s.id) { <v-song-tile [song]="s" /> }
        </div>
      </section>
    }`,
})
export class Nothing {
  private readonly api = inject(Api);
  protected readonly view = inject(ViewService);
  readonly heading = input.required<string>();
  readonly suggestions = input<Suggestion[]>([]);
  protected readonly home = loadFrom(() => this.view.internal(), (i) => this.api.home(i));

  protected link(s: Suggestion): unknown[] {
    return [s.kind === 'song' ? '/songs' : s.kind === 'artist' ? '/people' : '/films', s.id];
  }
}
