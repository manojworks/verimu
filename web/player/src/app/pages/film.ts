import { ChangeDetectionStrategy, Component, computed, effect, inject, input } from '@angular/core';
import { Title } from '@angular/platform-browser';

import { Api } from '../core/api';
import { loadFrom } from '../core/load';
import { otherScript, pick } from '../core/script';
import { ViewService } from '../core/view';
import { Art } from '../shared/art';
import { NameView } from '../shared/name';
import { SongRow } from '../shared/song-row';
import { Nothing } from './nothing';

/** The film page (plan §7.1): the film's published songs. */
@Component({
  selector: 'v-film',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [Art, NameView, SongRow, Nothing],
  template: `
    @if (film(); as f) {
      <section class="hero-detail">
        <v-art class="hero-art" [id]="f.id" />
        <div class="hero-text">
          <span class="kicker">{{ f.album_type === 'film' || !f.album_type ? 'Film' : 'Album' }}@if (f.year) { · {{ f.year }}}</span>
          <h1><v-name [name]="f.name" /></h1>
          @if (second(); as o) { <p class="second" [class.deva]="o.script === 'dn'">{{ o.text }}</p> }
          <p class="meta muted">{{ f.songs.length }} {{ f.songs.length === 1 ? 'song' : 'songs' }}</p>
          @if (view.internal() && f.internal; as i) {
            <div class="internal-panel tight">
              <span>{{ i.linked ? 'Linked to catalog album ' + i.catalog_album_id : 'Known only by the name, not linked to a catalog album' }}</span>
            </div>
          }
          <div class="actions">
            <button type="button" class="btn-primary pill-btn" disabled><svg width="16" height="16" viewBox="0 0 24 24" fill="#121316" aria-hidden="true"><path d="M7 4l13 8-13 8z"></path></svg>Play all · coming soon</button>
            <button type="button" class="round-btn" aria-label="Save to library (coming soon)" aria-disabled="true" title="Coming soon"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#E6E7EA" stroke-width="2" aria-hidden="true"><path d="M12 20s-7-4.5-7-10a4 4 0 0 1 7-2.5A4 4 0 0 1 19 10c0 5.5-7 10-7 10z"></path></svg></button>
          </div>
        </div>
      </section>
      <section class="block" aria-labelledby="h-songs">
        <h2 id="h-songs">Songs</h2>
        <div class="rows">
          @for (s of f.songs; track s.id; let i = $index) { <v-song-row [song]="s" [n]="i + 1" [showFilm]="false" /> }
        </div>
      </section>
    } @else if (data().status === 'notfound') {
      <v-nothing heading="We can't find that film." />
    } @else if (data().status === 'error') {
      <p class="error">This page can't be loaded just now. Please try again in a moment.</p>
    }`,
})
export class FilmPage {
  private readonly api = inject(Api);
  protected readonly view = inject(ViewService);
  private readonly title = inject(Title);
  readonly id = input.required<string>();

  protected readonly data = loadFrom(
    () => ({ id: Number(this.id()), internal: this.view.internal() }),
    (k) => this.api.film(k.id, k.internal));
  protected readonly film = computed(() => {
    const v = this.data().value;
    return v && v.id === Number(this.id()) ? v : undefined;
  });
  protected readonly shown = computed(() => pick(this.film()?.name, this.view.script()));
  protected readonly second = computed(() => otherScript(this.film()?.name, this.shown()));

  constructor() {
    effect(() => {
      const t = this.shown()?.text;
      if (t) this.title.setTitle(`${t} · Verimu`);
    });
  }
}
