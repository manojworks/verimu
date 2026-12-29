import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

/** Colours of the placeholder boxes that stand in for album art (product owner,
 * 2026-12-28), picked from the id so a song keeps its colour. */
export const TINTS = ['#F2A93B', '#6CB6FF', '#C4B5FD', '#86E0B5', '#F9A8D4', '#93C5FD',
  '#FCD34D', '#FDBA74', '#FCA5A5', '#A5F3FC'];

export function tint(id: number): string {
  return TINTS[Math.abs(id) % TINTS.length];
}

@Component({
  selector: 'v-art',
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { 'aria-hidden': 'true', '[class]': "'art ' + shape()", '[style.background]': 'bg()' },
  template: `<ng-content />`,
})
export class Art {
  readonly id = input.required<number>();
  readonly shape = input<'square' | 'round'>('square');
  protected readonly bg = computed(() => tint(this.id()));
}

export function initials(s: string): string {
  const words = s.replace(/[^\p{L}\s]/gu, ' ').split(/\s+/).filter(Boolean);
  return (words.length > 1 ? words[0][0] + words[words.length - 1][0] : (words[0] ?? '?')
    .slice(0, 2)).toUpperCase();
}
