import { ChangeDetectionStrategy, Component, computed, inject, input } from '@angular/core';

import { pick } from '../core/script';
import { Name } from '../core/types';
import { ViewService } from '../core/view';

/** A name or title in the preferred script (plan §7.2). In the internal view a fallback is
 * marked, for example "no Devanagari name yet". */
@Component({
  selector: 'v-name',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `@if (shown(); as s) {<span [class.deva]="s.script === 'dn'">{{ s.text }}</span>@if (s.fallback && view.internal()) {<span class="fallback internal-text" [title]="missing()">{{ ' ' }}·&nbsp;{{ missing() }}</span>}} @else {<span class="muted">{{ blank() }}</span>}`,
})
export class NameView {
  protected readonly view = inject(ViewService);
  readonly name = input.required<Name | null | undefined>();
  readonly blank = input('Unknown');
  protected readonly shown = computed(() => pick(this.name(), this.view.script()));
  protected readonly missing = computed(() =>
    this.view.script() === 'dn' ? 'no Devanagari yet' : 'no English letters yet');
}
