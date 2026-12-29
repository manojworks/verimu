import { Routes } from '@angular/router';

/** One address per screen (plan §7.3), so any page can be bookmarked or shared. */
export const routes: Routes = [
  { path: '', title: 'Verimu', loadComponent: () => import('./pages/home').then((m) => m.HomePage) },
  { path: 'search', title: 'Search · Verimu', loadComponent: () => import('./pages/search').then((m) => m.SearchPage) },
  { path: 'songs/:id', loadComponent: () => import('./pages/song').then((m) => m.SongPage) },
  { path: 'people/:id', loadComponent: () => import('./pages/person').then((m) => m.PersonPage) },
  { path: 'films/:id', loadComponent: () => import('./pages/film').then((m) => m.FilmPage) },
  { path: 'moods/:id', loadComponent: () => import('./pages/list').then((m) => m.MoodPage) },
  { path: 'decades/:start', loadComponent: () => import('./pages/list').then((m) => m.DecadePage) },
  { path: '**', title: 'Not found · Verimu', loadComponent: () => import('./pages/not-found').then((m) => m.NotFoundPage) },
];
