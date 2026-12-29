import {
  ChangeDetectionStrategy, Component, computed, effect, inject, input, output, signal,
} from '@angular/core';
import { Title } from '@angular/platform-browser';
import { Observable } from 'rxjs';

import { Api } from '../core/api';
import { loadFrom } from '../core/load';
import { SongCard, SongPage } from '../core/types';
import { ViewService } from '../core/view';
import { SongRow } from '../shared/song-row';
import { Nothing } from './nothing';

/** A browse list: a mood or a decade (product owner, 2026-12-29). The song list of the
 * results page, a page of 50 at a time. */
@Component({
  selector: 'v-song-list',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [SongRow],
  template: `
    <section class="list-head">
      <span class="kicker">{{ kicker() }}</span>
      <h1>{{ heading() }}</h1>
      <p class="meta muted">{{ total() }} {{ total() === 1 ? 'song' : 'songs' }}</p>
    </section>
    <div class="rows block">
      @for (s of songs(); track s.id; let i = $index) { <v-song-row [song]="s" [n]="i + 1" /> }
    </div>
    @if (songs().length < total()) {
      <button type="button" class="btn-outline pill-btn more" [disabled]="loading()" (click)="more.emit()">Show more</button>
    }`,
})
export class SongList {
  readonly kicker = input.required<string>();
  readonly heading = input.required<string>();
  readonly songs = input.required<SongCard[]>();
  readonly total = input.required<number>();
  readonly loading = input(false);
  readonly more = output<void>();
}

/** Pages of songs, reloaded when the key or the view changes; "Show more" appends. */
abstract class Paged<P extends SongPage> {
  protected readonly view = inject(ViewService);
  protected readonly api = inject(Api);
  private readonly title = inject(Title);
  protected readonly pages = signal(1);
  protected abstract key(): number;
  protected abstract fetch(key: number, offset: number, internal: boolean): Observable<P>;
  protected abstract name(p: P): string;

  protected readonly first = loadFrom(
    () => ({ key: this.key(), internal: this.view.internal() }),
    (k) => { this.pages.set(1); this.extra.set([]); return this.fetch(k.key, 0, k.internal); });
  protected readonly extra = signal<SongCard[]>([]);
  protected readonly loading = signal(false);
  protected readonly songs = computed(() => [...(this.first().value?.songs ?? []), ...this.extra()]);

  constructor() {
    effect(() => {
      const v = this.first().value;
      if (v) this.title.setTitle(`${this.name(v)} · Verimu`);
    });
  }

  protected loadMore(): void {
    if (this.loading()) return;
    this.loading.set(true);
    this.fetch(this.key(), this.songs().length, this.view.internal()).subscribe({
      next: (p) => { this.extra.update((e) => [...e, ...p.songs]); this.loading.set(false); },
      error: () => this.loading.set(false),
    });
  }
}

const TEMPLATE = `
  @if (first().value; as p) {
    <v-song-list [kicker]="kickerText" [heading]="name(p)" [songs]="songs()" [total]="p.total"
                 [loading]="loading()" (more)="loadMore()" />
  } @else if (first().status === 'notfound') {
    <v-nothing heading="We can't find that list." />
  } @else if (first().status === 'error') {
    <p class="error">This list can't be loaded just now. Please try again in a moment.</p>
  }`;

@Component({
  selector: 'v-mood',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [SongList, Nothing],
  template: TEMPLATE,
})
export class MoodPage extends Paged<SongPage & { name: string }> {
  readonly id = input.required<string>();
  protected readonly kickerText = 'Mood';
  protected key(): number { return Number(this.id()); }
  protected fetch(id: number, offset: number, internal: boolean) {
    return this.api.category(id, offset, internal);
  }
  protected name(p: { name: string }): string { return p.name; }
}

@Component({
  selector: 'v-decade',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [SongList, Nothing],
  template: TEMPLATE,
})
export class DecadePage extends Paged<SongPage & { decade: number }> {
  readonly start = input.required<string>();
  protected readonly kickerText = 'Decade';
  protected key(): number { return Number(this.start()); }
  protected fetch(start: number, offset: number, internal: boolean) {
    return this.api.decade(start, offset, internal);
  }
  protected name(p: { decade: number }): string { return `${p.decade}s`; }
}
