import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

import {
  CategoryPage, DecadePage, FilmDetail, Home, PersonDetail, SearchResult, SongDetail,
} from './types';

export type SearchType = 'all' | 'songs' | 'artists' | 'films' | 'lyrics';

/** The player API (plan §6.3). `internal` asks for the internal fields; the server adds them
 * only when its setting allows (plan §7.1). */
@Injectable({ providedIn: 'root' })
export class Api {
  private readonly http = inject(HttpClient);

  home(internal: boolean): Observable<Home> {
    return this.get('/api/home', internal);
  }

  search(q: string, type: SearchType, internal: boolean): Observable<SearchResult> {
    return this.get('/api/search', internal, { q, type, limit: type === 'all' ? 8 : 50 });
  }

  song(id: number, internal: boolean): Observable<SongDetail> {
    return this.get(`/api/songs/${id}`, internal);
  }

  person(id: number, internal: boolean): Observable<PersonDetail> {
    return this.get(`/api/people/${id}`, internal);
  }

  film(id: number, internal: boolean): Observable<FilmDetail> {
    return this.get(`/api/films/${id}`, internal);
  }

  category(id: number, offset: number, internal: boolean): Observable<CategoryPage> {
    return this.get(`/api/categories/${id}`, internal, { limit: PAGE, offset });
  }

  decade(start: number, offset: number, internal: boolean): Observable<DecadePage> {
    return this.get(`/api/decades/${start}`, internal, { limit: PAGE, offset });
  }

  private get<T>(url: string, internal: boolean,
                 params: Record<string, string | number> = {}): Observable<T> {
    let p = new HttpParams({ fromObject: params });
    if (internal) p = p.set('internal', 'true');
    return this.http.get<T>(url, { params: p });
  }
}

export const PAGE = 50;
