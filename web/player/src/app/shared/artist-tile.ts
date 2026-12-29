import { ChangeDetectionStrategy, Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';

import { ROLE } from '../core/labels';
import { text } from '../core/script';
import { Artist } from '../core/types';
import { ViewService } from '../core/view';
import { Art, initials } from './art';
import { NameView } from './name';

@Component({
  selector: 'v-artist-tile',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterLink, Art, NameView],
  template: `
    <a class="artist" [routerLink]="['/people', artist().id]">
      <v-art [id]="artist().id" shape="round"><span class="initials">{{ ini() }}</span></v-art>
      <span class="artist-name"><v-name [name]="artist().name" /></span>
      <span class="artist-role">{{ role() }}</span>
    </a>`,
})
export class ArtistTile {
  private readonly view = inject(ViewService);
  readonly artist = input.required<Artist>();
  protected readonly ini = computed(() => initials(text(this.artist().name, this.view.script())));
  protected readonly role = computed(() => ROLE[this.artist().roles[0]] ?? 'Artist');
}
