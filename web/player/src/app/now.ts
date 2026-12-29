import { Injectable, signal } from '@angular/core';

import { Name } from './core/types';

/** The last song opened, shown in the player bar until playback exists (plan §7.1). */
@Injectable({ providedIn: 'root' })
export class NowShowing {
  readonly song = signal<{ id: number; title: Name } | null>(null);
}
