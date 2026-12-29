import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

import { Summary } from '../core/types';

/** Progress counts for the internal view (published.summary). Popular and long-tail are
 * always shown beside the whole (CLAUDE.md rule 9). */
@Component({
  selector: 'v-progress',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (summary(); as s) {
      <section class="internal-panel progress" aria-label="Progress">
        <div><span class="big-num internal-num">{{ n(s.reviewed) }}</span><span>songs reviewed</span></div>
        <div><span class="big-num">{{ n(s.reviewed_popular) }} · {{ n(s.reviewed_long_tail) }}</span><span>popular · long-tail reviewed</span></div>
        <div><span class="big-num">{{ n(s.catalog_songs) }}</span><span>songs in the catalog ({{ n(s.catalog_popular) }} popular · {{ n(s.catalog_long_tail) }} long-tail)</span></div>
        <div><span class="big-num">{{ day() }}</span><span>last nightly update@if (s.run_id) {, run {{ s.run_id }}}</span></div>
      </section>
    }`,
})
export class Progress {
  readonly summary = input<Summary | null | undefined>();
  protected readonly n = (x: number) => x.toLocaleString('en-IN');
  protected readonly day = computed(() => {
    const u = this.summary()?.updated_at;
    return u ? new Date(u).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) : '';
  });
}
