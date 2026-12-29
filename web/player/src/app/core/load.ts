import { Signal, computed, signal } from '@angular/core';
import { takeUntilDestroyed, toObservable } from '@angular/core/rxjs-interop';
import { Observable, catchError, map, of, startWith, switchMap } from 'rxjs';

export interface Loaded<T> {
  value: T | undefined;
  status: 'loading' | 'ok' | 'notfound' | 'error';
}

/**
 * Fetch again whenever `key` changes (the page's id, the internal view switch). The last
 * value stays on screen while the next one loads, so switching views does not flash.
 * Call in a component's field initialiser.
 */
export function loadFrom<K, T>(key: () => K, fetch: (k: K) => Observable<T>): Signal<Loaded<T>> {
  const out = signal<Loaded<T>>({ value: undefined, status: 'loading' });
  toObservable(computed(key)).pipe(
    switchMap((k) => fetch(k).pipe(
      map((value): Loaded<T> => ({ value, status: 'ok' })),
      catchError((e): Observable<Loaded<T>> =>
        of({ value: undefined, status: e?.status === 404 ? 'notfound' : 'error' })),
      startWith<Loaded<T>>({ value: out().value, status: 'loading' }),
    )),
    takeUntilDestroyed(),
  ).subscribe((v) => out.set(v));
  return out.asReadonly();
}
