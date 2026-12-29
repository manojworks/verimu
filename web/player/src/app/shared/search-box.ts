import {
  AfterViewInit, ChangeDetectionStrategy, Component, DestroyRef, ElementRef, Injectable,
  OnInit, inject, input, signal, viewChild,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { NavigationEnd, Router } from '@angular/router';
import { Subject, debounceTime, filter } from 'rxjs';

/** Keeps the typing focus when the first letters move the user from a page to /search. */
@Injectable({ providedIn: 'root' })
export class SearchFocus {
  next = false;
}

export const DEBOUNCE_MS = 250;

/** One search box (plan §6.1): results appear as you type, after a short pause. */
@Component({
  selector: 'v-search-box',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <form class="search" [class.big]="size() === 'big'" role="search" (submit)="submit($event)">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#A0A3AB" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="7"></circle><path d="M20 20l-4-4"></path></svg>
      <label class="sr-only" [attr.for]="inputId()">Search songs, artists, films and lyrics</label>
      <input #box [id]="inputId()" type="search" enterkeyhint="search" autocomplete="off"
             [value]="q()" (input)="typed(box.value)"
             [placeholder]="placeholder" />
      @if (size() === 'big') {<button class="btn-primary" type="submit">Search</button>}
    </form>`,
})
export class SearchBox implements OnInit, AfterViewInit {
  private readonly router = inject(Router);
  private readonly focus = inject(SearchFocus);
  private readonly box = viewChild.required<ElementRef<HTMLInputElement>>('box');
  readonly size = input<'big' | 'small'>('small');
  readonly inputId = input('q');
  readonly autofocus = input(false);
  protected readonly q = signal('');
  protected placeholder = 'Songs, artists, films';
  private readonly typing = new Subject<string>();

  constructor() {
    const destroy = inject(DestroyRef);
    this.q.set(this.urlQuery());
    this.router.events.pipe(filter((e) => e instanceof NavigationEnd), takeUntilDestroyed())
      .subscribe(() => {
        if (document.activeElement !== this.box().nativeElement) this.q.set(this.urlQuery());
      });
    this.typing.pipe(debounceTime(DEBOUNCE_MS), takeUntilDestroyed(destroy))
      .subscribe((v) => this.go(v));
  }

  ngOnInit(): void {
    const wide = globalThis.matchMedia?.('(min-width: 700px)').matches ?? true;
    this.placeholder = this.size() === 'big' && wide
      ? 'Songs, artists, films or lyrics, in English or हिंदी'
      : this.size() === 'big' ? 'Songs, artists, films or lyrics' : 'Songs, artists, films';
  }

  ngAfterViewInit(): void {
    const el = this.box().nativeElement;
    if ((this.focus.next || this.autofocus()) && el.offsetParent !== null) {
      this.focus.next = false;
      el.focus();
      el.setSelectionRange(el.value.length, el.value.length);
    }
  }

  protected typed(v: string): void {
    this.typing.next(v);
  }

  protected submit(e: Event): void {
    e.preventDefault();
    this.go(this.box().nativeElement.value);
  }

  private go(v: string): void {
    const tree = this.router.parseUrl(this.router.url);
    const onSearch = tree.root.children['primary']?.segments[0]?.path === 'search';
    if (!onSearch) this.focus.next = true;
    const type = onSearch ? tree.queryParams['type'] : undefined;
    this.router.navigate(['/search'], {
      queryParams: { q: v.trim() || null, type: type ?? null },
      queryParamsHandling: 'merge',
      replaceUrl: onSearch,
    });
  }

  private urlQuery(): string {
    const tree = this.router.parseUrl(this.router.url);
    return tree.root.children['primary']?.segments[0]?.path === 'search'
      ? tree.queryParams['q'] ?? '' : '';
  }
}
