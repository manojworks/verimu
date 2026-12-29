import { HttpClient } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';

export type Script = 'en' | 'dn';

const VIEW_KEY = 'verimu.view';
const SCRIPT_KEY = 'verimu.script';

/**
 * The two modes (music player plan §7.1) and the script preference (§7.2).
 *
 * - The internal view exists only when the server allows it (`/api/config`); otherwise the
 *   switch is not shown and the API never returns internal fields.
 * - Testers switch with one tap; the browser remembers it. `?view=internal` or `?view=user`
 *   in a link sets it too.
 * - English letters for everyone until M2. The Devanagari choice is offered only in the
 *   internal view, to test the fallbacks (product owner, 2026-12-29).
 */
@Injectable({ providedIn: 'root' })
export class ViewService {
  private readonly http = inject(HttpClient);

  readonly available = signal(false);
  private readonly chosen = signal(read(VIEW_KEY) === 'internal');
  readonly internal = computed(() => this.available() && this.chosen());

  private readonly scriptChoice = signal<Script>(read(SCRIPT_KEY) === 'dn' ? 'dn' : 'en');
  readonly script = computed<Script>(() => (this.internal() ? this.scriptChoice() : 'en'));

  constructor() {
    const v = new URLSearchParams(globalThis.location?.search ?? '').get('view');
    if (v === 'internal' || v === 'user') this.setInternal(v === 'internal');
  }

  /** Run once before the first page shows (app.config.ts). */
  async load(): Promise<void> {
    try {
      const c = await firstValueFrom(
        this.http.get<{ internal_available: boolean }>('/api/config'));
      this.available.set(c.internal_available);
    } catch {
      this.available.set(false);
    }
  }

  setInternal(on: boolean): void {
    this.chosen.set(on);
    write(VIEW_KEY, on ? 'internal' : 'user');
  }

  toggle(): void {
    this.setInternal(!this.chosen());
  }

  setScript(s: Script): void {
    this.scriptChoice.set(s);
    write(SCRIPT_KEY, s);
  }
}

function read(key: string): string | null {
  try { return globalThis.localStorage?.getItem(key) ?? null; } catch { return null; }
}

function write(key: string, value: string): void {
  try { globalThis.localStorage?.setItem(key, value); } catch { /* private mode */ }
}
