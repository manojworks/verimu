import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { filter, map } from 'rxjs';

import { ViewService } from './core/view';
import { NowShowing } from './now';
import { Art } from './shared/art';
import { NameView } from './shared/name';
import { SearchBox } from './shared/search-box';

/**
 * The frame around every page (plan §7.1): header with the internal-view switch and the
 * Profile placeholder, the internal banner, the player bar ("Playback coming soon") on every
 * width, and the bottom tabs on phones. The player bar sits outside the routed pages, so
 * playback can later continue across pages (plan §8, 3).
 */
@Component({
  selector: 'v-root',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [RouterOutlet, RouterLink, RouterLinkActive, SearchBox, Art, NameView],
  templateUrl: './app.html',
})
export class App {
  protected readonly view = inject(ViewService);
  protected readonly now = inject(NowShowing);
  private readonly router = inject(Router);

  private readonly path = toSignal(this.router.events.pipe(
    filter((e) => e instanceof NavigationEnd),
    map((e) => (e as NavigationEnd).urlAfterRedirects.split(/[?#]/)[0])), { initialValue: '/' });
  protected readonly onHome = computed(() => this.path() === '/');
  protected readonly onSearch = computed(() => this.path().startsWith('/search'));
}
