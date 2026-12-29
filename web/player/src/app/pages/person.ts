import {
  ChangeDetectionStrategy, Component, computed, effect, inject, input, signal,
} from '@angular/core';
import { Title } from '@angular/platform-browser';
import { RouterLink } from '@angular/router';

import { Api } from '../core/api';
import { ROLE, ROLE_AS } from '../core/labels';
import { loadFrom } from '../core/load';
import { otherScript, pick } from '../core/script';
import { ViewService } from '../core/view';
import { Art, initials } from '../shared/art';
import { NameView } from '../shared/name';
import { SongRow } from '../shared/song-row';
import { Nothing } from './nothing';

/** The artist page (plan §7.1): popular songs, by role, and films. */
@Component({
  selector: 'v-person',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, Art, NameView, SongRow, Nothing],
  template: `
    @if (person(); as p) {
      <section class="hero-detail">
        <v-art class="hero-art round" [id]="p.id" shape="round"><span class="initials huge">{{ ini() }}</span></v-art>
        <div class="hero-text">
          <span class="kicker">Artist@if (p.roles.length) { · {{ roles() }}}</span>
          <h1><v-name [name]="p.name" /></h1>
          @if (second(); as o) { <p class="second" [class.deva]="o.script === 'dn'">{{ o.text }}</p> }
          <p class="meta muted">{{ p.songs.length }} {{ p.songs.length === 1 ? 'song' : 'songs' }} · {{ p.films.length }} {{ p.films.length === 1 ? 'film' : 'films' }}@if (p.years; as y) { · {{ y.from === y.to ? y.from : y.from + ' to ' + y.to }}}</p>
          @if (view.internal() && p.internal; as i) {
            <div class="internal-panel tight">
              <span>{{ i.linked ? 'Linked to catalog person ' + i.catalog_person_id : 'Known only by the name, not linked to a catalog person' }}</span>
              <span class="muted">Name not yet confirmed by the curator (person review comes in slice 10)</span>
            </div>
          }
          <div class="actions">
            <button type="button" class="btn-primary pill-btn" disabled><svg width="16" height="16" viewBox="0 0 24 24" fill="#121316" aria-hidden="true"><path d="M7 4l13 8-13 8z"></path></svg>Play all · coming soon</button>
            <button type="button" class="btn-outline pill-btn" aria-disabled="true" title="Coming soon">Follow</button>
          </div>
        </div>
      </section>

      <section class="block" aria-labelledby="h-songs">
        <div class="heading-row">
          <h2 id="h-songs">Popular songs</h2>
          @if (p.roles.length > 1) {
            <div class="chips" role="group" aria-label="Role">
              <button type="button" class="chip" [class.selected]="!role()" [attr.aria-pressed]="!role()" (click)="role.set(null)">All</button>
              @for (r of p.roles; track r) {
                <button type="button" class="chip" [class.selected]="role() === r" [attr.aria-pressed]="role() === r" (click)="role.set(r)">{{ ROLE_AS[r] }}</button>
              }
            </div>
          }
        </div>
        <div class="rows">
          @for (s of songs(); track s.id; let i = $index) { <v-song-row [song]="s" [n]="i + 1" /> }
        </div>
      </section>

      @if (p.films.length) {
        <section class="block" aria-labelledby="h-films">
          <h2 id="h-films">Films</h2>
          <div class="grid tiles">
            @for (f of p.films; track f.id) {
              <a class="tile" [routerLink]="['/films', f.id]">
                <v-art [id]="f.id" />
                <span class="tile-title"><v-name [name]="f.name" /></span>
                <span class="tile-sub">@if (f.year) {{{ f.year }} · }{{ f.songs }} {{ f.songs === 1 ? 'song' : 'songs' }}</span>
              </a>
            }
          </div>
        </section>
      }
    } @else if (data().status === 'notfound') {
      <v-nothing heading="We can't find that artist." />
    } @else if (data().status === 'error') {
      <p class="error">This page can't be loaded just now. Please try again in a moment.</p>
    }`,
})
export class PersonPage {
  private readonly api = inject(Api);
  protected readonly view = inject(ViewService);
  private readonly title = inject(Title);
  readonly id = input.required<string>();
  protected readonly ROLE_AS = ROLE_AS;
  protected readonly role = signal<string | null>(null);

  protected readonly data = loadFrom(
    () => ({ id: Number(this.id()), internal: this.view.internal() }),
    (k) => this.api.person(k.id, k.internal));
  protected readonly person = computed(() => {
    const v = this.data().value;
    return v && v.id === Number(this.id()) ? v : undefined;
  });
  protected readonly shown = computed(() => pick(this.person()?.name, this.view.script()));
  protected readonly second = computed(() => otherScript(this.person()?.name, this.shown()));
  protected readonly ini = computed(() => initials(this.shown()?.text ?? ''));
  protected readonly roles = computed(() =>
    (this.person()?.roles ?? []).map((r) => ROLE[r] ?? r).join(', '));
  protected readonly songs = computed(() => {
    const r = this.role();
    const all = this.person()?.songs ?? [];
    return r ? all.filter((s) => s.roles?.includes(r)) : all;
  });

  constructor() {
    effect(() => {
      const t = this.shown()?.text;
      if (t) this.title.setTitle(`${t} · Verimu`);
    });
  }
}
