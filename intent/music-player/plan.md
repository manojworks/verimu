# Music player: plan (draft for review)

Author: Manoj Saxena. Status: **reviewed** (product owner, 2026-12-26); P1 built 2026-12-26; UI design approved 2026-12-28 (§7.1); P2 built 2026-12-28 (§6.3); P3 built 2026-12-29 (§7.3). Date: 2026-12-25.

## 1. Goal
A web music app over the golden catalog, in the style of Apple Music. iOS and Android apps
come later (product owner, 2026-12-26). Users search in free text and
see a song with all its attributes. Playback comes later (Increment 2 audio).

Two purposes (product owner, 2026-12-25):
- internal testing and review of the reviewed values, and later of audio;
- a tested app, ready to go to production.

## 2. Decisions so far (product owner, 2026-12-25)
- **A stable schema** that does not depend on which songs are published.
- **Web app only** for now; iOS and Android later (product owner, 2026-12-26).
- **A relational schema, not a copy of the source table** (product owner, 2026-12-26): songs,
  films, people, credits, categories and lyrics in their own tables, so a person or a film can
  be opened and browsed. No web links. Audio comes later in its own table.
- **Lyrics in the database**, not in files (product owner, 2026-12-26). The lyrics folders are
  the source and read-only (CLAUDE.md rule 2); published lyrics may differ from them (a
  curator's pasted text); lyrics are searched; one copy, one transaction, one backup.
- **Only baseline songs count as reviewed.** A song is published once its baseline item is done.
  A song marked *Not a song* (spec FR-16) is never published.
- **Values are "good as we know it today".** A label may change in later stages. A sync carries
  every change to the published song, also after it is declared golden (§8, 1).
- **Change log and provenance tables** may be needed only for testing; a flag may turn them off in
  production (§8, 2).

## 3. Where it sits
- A new code base, `src/verimu/player/`, a sibling of the catalog. It reads only the published
  schema, never the catalog tables (CLAUDE.md, code layout).
- The published schema, `published`, lives in the catalog database. The sync is a catalog stage,
  so it can read labels and decisions in one transaction.
- A new database role, `verimu_reader`, has SELECT on `published` only. The player connects with
  it, so it cannot change the catalog.
- On the catalog server, on the home network, for now (10.0.0.179). Going public is a later
  decision (§8, 5).
- No curator time is needed.

## 4. Slices
| Slice | What | Depends on |
|---|---|---|
| P1 | Published schema and the sync stage (**done**, 2026-12-26) | slice 13 (Not a song) |
| P2 | Read API: search and song detail (**done**, 2026-12-28) | P1 |
| P3 | Web front-end: search box, results, song page (**done**, 2026-12-29) | P2 |
| P4 (later) | Playback | Increment 2 audio linking |

Each slice is one commit with its code, tests and docs, and is agreed before it starts.

## 5. P1: published schema and sync

### 5.1 Tables (migration 0011)
Schema `published`. Example throughout: *Lag Ja Gale* (*Woh Kaun Thi*, 1964), sung by Lata
Mangeshkar, music by Madan Mohan, words by Raja Mehdi Ali Khan, on screen Sadhana; Love Songs
and Sad Songs.

**`song`**: one row per published song.

| Column | Type | Notes |
|---|---|---|
| `id` | bigint, primary key | the catalog recording id, so testers can trace every song |
| `title_en`, `title_dn` | text | title in each script (either may be empty, not both) |
| `film_id` | bigint → `film.id` | null when absent |
| `release_year` | smallint | null when absent or unknown |
| `status` | text | `reviewed`; `golden` once the grader exists (slice 9) |
| `reviewed_at` | timestamptz | when the baseline item was done |
| `published_at` | timestamptz | when this song last changed |
| `publish_run` | bigint | the sync run that last changed it |

Example: `348 | Lag Ja Gale | लग जा गले | 77 | 1964 | reviewed | …`

**`film`**: one row per film or album; many songs point to one film.

| Column | Type | Notes |
|---|---|---|
| `id` | bigint, primary key | the published film id (stable) |
| `catalog_album_id` | bigint, unique, nullable | the catalog album, when linked (§5.2) |
| `name_key` | text | comparison key of the name; identifies an unlinked film |
| `name_en`, `name_dn` | text | |
| `album_type` | text | film or non-film album, from the catalog when linked |
| `linked` | boolean | false for a film known only from a curator's typed text |

**`person`**: one row per person, in any role.

| Column | Type | Notes |
|---|---|---|
| `id` | bigint, primary key | the published person id (stable) |
| `catalog_person_id` | bigint, unique, nullable | the catalog person, when linked (§5.2) |
| `name_key` | text | comparison key of the name; identifies an unlinked person |
| `name_en`, `name_dn` | text | |
| `linked` | boolean | false for a person known only from a curator's typed text |

**`song_credit`**: singers, music directors, lyricists and actors.

| Column | Type | Notes |
|---|---|---|
| `song_id` | bigint → `song.id` | |
| `role` | text | `singer`, `music_director`, `lyricist`, `actor` |
| `position` | smallint | order within the role, from 1 |
| `person_id` | bigint → `person.id` | |

Primary key (`song_id`, `role`, `position`). Example: `348 | singer | 1 | 12` (Lata
Mangeshkar). A duet has positions 1 and 2. One person may hold several roles on a song.

**`category`**: the category list (FR-25), plus names curators typed.

| Column | Type | Notes |
|---|---|---|
| `id` | bigint, primary key | |
| `name` | text, unique | e.g. Love Songs |
| `kind` | text | `category`, `kept_tag` (Remix Songs and the like) or `typed` (not on the list) |
| `position` | smallint | order in the list; typed names last |

**`song_category`**: (`song_id` → `song.id`, `category_id` → `category.id`), primary key both.

**`song_lyrics`**: one row per song and script.

| Column | Type | Notes |
|---|---|---|
| `song_id` | bigint → `song.id` | |
| `script` | text | `roman` or `devanagari` |
| `text` | text | null when the curator found it wrong and pasted nothing |
| `verdict` | text | `right`, `wrong` or `not_reviewed` |
| `problem` | text | for `wrong`: wrong song, incomplete, garbled |

Primary key (`song_id`, `script`). Kept apart from `song` so lists and search results never
load lyrics.

**`song_search`**: one row per song: `song_id` → `song.id`, primary key; `keys` (text), the
comparison keys (design §6) of the titles, film, people and categories, in both scripts (the
trigram index comes in P2); `lyrics` (tsvector, `simple` configuration), for search by a lyric
line; `views` and `list_score`, from the latest segment run, to break ties (§8, 4).

**`song_attribute`**: where each value came from (§8, 2). One row per song and attribute (the
nine P-01 attributes; lyrics per script).

| Column | Notes |
|---|---|
| `song_id` → `song.id`, `attribute` | primary key |
| `origin` | `decision` (a curator decision in the catalog), `label` (the baseline answer), `source` (the catalog value, not reviewed) |
| `answer` | confirm, correct, absent or unknown |
| `evidence_kind` | citation or assertion |
| `decided_at` | |
| `value` | the published value as JSON (names with their catalog ids; lyrics as verdict and SHA-256), compared by the sync and copied into the change log |
| `matches` | for credits and film from a label: how each name was linked (§5.2) |

**`song_change`**: the change log, append-only (§8, 2). `id`; `song_id` (no foreign key, so a
removed song keeps its rows); `attribute` (one of the ten, or `status`, `popularity`, `search`, `song`); `old_value`,
`new_value` (JSON); `reason` (`new_song`, `changed` or `removed`; the new `song_attribute`
origin says whether a label or a decision changed it); `run_id`.

**Keys.**

| Table | Primary key | Foreign keys |
|---|---|---|
| song | id | film_id → film |
| film | id | |
| person | id | |
| song_credit | (song_id, role, position) | song_id → song, person_id → person |
| category | id | |
| song_category | (song_id, category_id) | song_id → song, category_id → category |
| song_lyrics | (song_id, script) | song_id → song |
| song_search | song_id | song_id → song |
| song_attribute | (song_id, attribute) | song_id → song |
| song_change | id | none |

Later, `song_audio` (`song_id` → `song`) adds playback without changing these tables.

**Reading a song back.** The song page reads `song` 348, its `film`, its `song_credit` rows
joined to `person`, its `song_category` rows joined to `category`, and its `song_lyrics`. "All
songs by Lata Mangeshkar" is the credit rows with her person id; "all songs in *Woh Kaun Thi*"
is the songs with film 77.

**Rules for the schema.**
- The published tables but `song_change` are a **projection**, rebuilt from history, not
  history. The sync may update and delete their rows. CLAUDE.md rule 1 covers the catalog's
  history tables, which the sync never changes. They are the first tables the app role may
  update and delete; the migration says so and the schema guard test checks the grants.
- `song_change` is history: append-only trigger, no UPDATE or DELETE grant.
- `verimu_reader` gets SELECT on the published tables only.
- Published film and person ids never change once given, so web addresses stay valid.

### 5.2 Which value is published
For each attribute of a published song, the first that applies:
1. **A curator decision** on the catalog value (from *Flag or correct*, or later from M1.5,
   when labels are applied as decisions). Origin `decision`.
2. **The baseline label**, if the answer is confirm, correct or absent. Origin `label`.
3. **The current catalog value**, if the answer is unknown. Origin `source`, shown as not
   reviewed.

How each label becomes rows:
- **Title**: the label's text goes to `title_en` or `title_dn` by its script. The other script
  comes from the catalog, origin `source`.
- **Year**: the label's year.
- **Film and credits**: the label holds names as text (labels never create catalog people or
  films, spec FR-60). Each name is linked as below.
- **Categories**: the label's tags under the list's names (FR-25). A typed name not on the list
  becomes a `category` row of kind `typed`.
- **Lyrics**, per script:
  - *right*: the catalog text, if its SHA-256 still matches the label; if the text has changed
    since, the verdict falls back to `not_reviewed`;
  - *wrong* with pasted text: the curator's pasted text, verdict `wrong` with the problem, shown
    as the curator's text;
  - *wrong* without text: no text, verdict `wrong`, so the app can say the lyrics are not
    available;
  - *unknown*: the catalog text, verdict `not_reviewed`.
- **Absent**: no film, no year, no credit rows for the role, or no categories. Origin `label`.

**Linking typed names to people and films.** For each name in a credit label, in order:
1. **The person already credited.** If the name's comparison key (design §6) equals the key of
   a person the catalog credits in that role on this song, it is that catalog person. A spelling
   fix such as "Lata Mangeshker" to "Lata Mangeshkar" lands here.
2. **One known person.** Otherwise, if exactly one catalog person has that key (name or alias),
   it is that person, recorded as *matched by name* in `song_attribute.matches` and in the sync
   report, so testers can check it.
3. **Not linked.** Otherwise (no person, or more than one), a published-only person keyed on
   the name's key, `linked = false`. Two songs with the same typed name share one such person.
   The catalog is not changed.

A linked person's name is the catalog person's current name. A later decision that links an
unlinked name (M1.5) sets `catalog_person_id` on the same published person, so its id stays.
Films follow the same three steps against the catalog's albums.

Step 2 is kept (product owner, 2026-12-26): it links only when exactly one person matches, and
every such link is reported for testers to check.

**What the app reads** (product owner, 2026-12-26).
- The app shows the published name for all three steps: the catalog person's current name
  (steps 1 and 2) or the curator's typed name (step 3). Users see no difference; testers may see
  a *not linked* marker.
- Queries join published tables only. `catalog_person_id` and `catalog_album_id` are references
  for tracing and for M1.5, never joined at read time; `verimu_reader` cannot read the catalog.

  ```sql
  SELECT c.role, c.position, p.id, p.name_en
  FROM published.song_credit c
  JOIN published.person p ON p.id = c.person_id
  WHERE c.song_id = 348
  ORDER BY c.role, c.position;
  ```
- The catalog is not changed. Until M1.5 reconciles people, the catalog song keeps the source's
  credits as proposed values, and the published song shows the curator's answer (origin
  `label`): the two differ on purpose. When M1.5 turns the label into a decision, the origin
  becomes `decision`, a step-3 person gets its `catalog_person_id` on the same published id, and
  the user sees no change unless the name itself is corrected.

### 5.3 The sync stage
`verimu catalog publish`:
- Computes every published song from the current decisions, labels and catalog values.
- Inserts new songs, updates changed ones, and deletes songs that are no longer published
  (for example, a song later marked *Not a song*). Each change writes a `song_change` row.
  People, films and categories are never deleted, so their ids stay valid.
- Records a `pipeline_run` with counts: published, added, changed, removed.
- Is idempotent: a rerun with nothing changed writes nothing and records no run (as
  `categories`, design §6.1).
- Runs nightly on a systemd timer (as the backups) and on demand.
- A song's `status` becomes `golden` when the grader (slice 9) grades it golden. Until slice 9 it
  is always `reviewed`.

### 5.4 Tests (P1)
- Precedence: decision over label over catalog value, per attribute.
- Linking: a respelt credited name links to the credited person; a unique name links by name and
  is reported; an unknown or ambiguous name gives one unlinked person, shared across songs;
  linking later keeps the published id.
- Each label kind becomes the right column, including absent, unknown and both lyrics verdicts.
- A lyrics *right* label whose text has changed falls back to `source`.
- A song becomes published when its baseline item is done; a *Not a song* record never is; a song
  later marked *Not a song* is removed, with a change row.
- A new category list version changes `categories` and writes change rows.
- Rerun writes nothing. Run recorded.
- Grants: `verimu_reader` reads `published` only; `song_change` is append-only.

### 5.5 P1 build details (agreed by the product owner, 2026-12-26; built)
**Migration 0011** (`published` schema):
- The tables of §5.1, with their keys and foreign keys. `person` and `film`: unique
  `catalog_person_id` / `catalog_album_id`, and a unique `name_key` among unlinked rows, so a
  person or film keeps one published id across syncs.
- Grants: `verimu_app` gets SELECT, INSERT, UPDATE and DELETE on the projection tables, in the
  `published` schema only; SELECT and INSERT on `song_change`, with the append-only trigger.
  The catalog schema keeps "no DELETE anywhere". `verimu_reader` and the search indexes come in
  P2, when something reads them.
- Not reversed, like every catalog migration (the schema is new; dropping it would lose only
  the change log).

**Code** (`src/verimu/catalog/publish/`):
- `build.py`, no database: from one song's catalog values, decisions and labels, the rows it
  should have (§5.2), with each attribute's origin and each name's link step. Unit-tested.
- `sync.py`: reads the reviewed songs (baseline item done; not *Not a song*), builds them,
  compares with what is published, and writes only the differences in one transaction:
  inserts, updates, deletes, and a `song_change` row per change when the change log is on.
- Each sync also brings `category` to the category list (FR-25), and copies one popularity
  figure per song into `song_search` (latest segment run: views and list score; §8, 4).
- Stage `stages.publish`, CLI `verimu catalog publish`. Records a `pipeline_run` only when
  something changed; the report gives songs published, added, changed and removed, and the
  names linked by step 2 or left unlinked.
- Setting `VERIMU_PUBLISH_CHANGE_LOG` (default on).

**Systemd**: `verimu-publish.service` and `verimu-publish.timer`, nightly at 02:00, before the
backup at 02:30.

**Tests** (§5.4, against a real PostgreSQL; `test_schema_guards.py` classifies the new tables
and checks the grants), plus:
- a song becomes published when its baseline item is done, and not before;
- the change log is not written when the flag is off, and the published rows are the same.

**Docs**: plan §5 marked done for P1; design.md §15 (Export) gains a short "Published schema"
note pointing here; plan-m1.md §0 gains a row; RUNBOOK gains the publish steps.

**Server steps (product owner)**:
1. Pull; `vc db upgrade` (migration 0011).
2. `vc publish` (expected: the baseline songs done so far, about 13 or more); a second
   `vc publish` says nothing changed.
3. Install the timer: copy the two units to `/etc/systemd/system`, then
   `sudo systemctl daemon-reload && sudo systemctl enable --now verimu-publish.timer`.
No restart of the curator app is needed.

## 6. P2: read API
A FastAPI service, `verimu-player`, its own systemd unit and port (proposed 8770), connected as
`verimu_reader`. JSON only.

- `GET /api/search?q=…&limit=…`: songs matching the free text.
- `GET /api/songs/{song_id}`: one song with every attribute (its origin shown to testers, §8, 2).
- `GET /api/people/{id}`, `GET /api/films/{id}`: a person's or a film's published songs.

### 6.1 Search
- One box, like a Google search. It matches titles, film, people and lyrics, in either script.
- The query is turned into the catalog's comparison key (design §6), so "Kishor Kumar" finds
  किशोर कुमार and "Kishore Kumar", and "Lag Ja Gale" finds लग जा गले.
- PostgreSQL only: trigram similarity (`pg_trgm`, a trusted extension the database owner can
  create) on `search_key`, and full-text search on the lyrics. 70,000 songs at most is small.
- Ranking: title matches first, then people and film, then lyrics; ties by similarity, then by
  popularity, then title (§8, 4).
- Results list: title (both scripts), film, year, singers.

### 6.2 Tests (P2)
- Search in Roman, Devanagari and common misspellings, against a fixture published table.
- Detail returns every column. The service cannot write (role test).
- Unknown song id gives 404. Empty query gives no results, not an error.

### 6.3 P2 build details (agreed by the product owner, 2026-12-28; built)
- **Package** `src/verimu/player/`: `queries.py` (what each screen reads), `app.py` (FastAPI),
  `config.py`, `cli.py`. Command `verimu player serve`; service `verimu-player`, port 8770.
- **Role** `verimu_reader` (`deploy/sql/reader_role.sql`, once per cluster, by a superuser):
  SELECT on `published` only. Its connections are also read-only.
- **Endpoints**, one per screen of the approved design (§7.1):
  - `/api/config`: whether the internal view is available;
  - `/api/home`: popular songs (by views), categories with song counts, decades, artists;
  - `/api/search?q=&type=all|songs|artists|films|lyrics&limit=`: a top result, songs (with
    `match`: title or credits), artists, films, lyrics (with a snippet); *did you mean*
    suggestions when nothing matches;
  - `/api/songs/{id}`, `/api/people/{id}`, `/api/films/{id}`;
  - `/api/categories`, `/api/categories/{id}`, `/api/decades`, `/api/decades/{1960}`, paged.
- **Search** (§6.1): the query becomes a comparison key, so script and spelling do not
  matter. Trigram word similarity of at least 0.6 (PostgreSQL's default); title matches rank
  first. Lyrics use full-text search, with no folding.
- **Both scripts** in every name and title: `{"en": ..., "dn": ...}` (§7.2).
- **Internal view** (§7.1): `?internal=true` adds an `internal` block (status, views, every
  attribute's origin and evidence, the curator's changes, lyrics verdicts, the change log, link
  state, the summary counts) only when `VERIMU_PLAYER_INTERNAL` is on. Off by default.
- **Migration 0012:** `pg_trgm` (in `published`) and search indexes; `song_search.title_keys`;
  `song_attribute.source_value`, the value the catalog alone would publish, kept only when the
  curator corrected the attribute; `published.summary` (product owner, 2026-12-28), one row of
  catalog and reviewed counts with popular and long-tail side by side (CLAUDE.md rule 9),
  written by the sync. The player cannot read the catalog, so the counts come through here.
  The internal *in the catalog, not yet reviewed* lookup on *Song not found* is dropped: it
  would need every catalog title in `published` (product owner, 2026-12-28).
- The first publish after migration 0012 changes every song once (new keys and source values).

## 7. P3: web front-end
- A single search box at the top; results as you type; a song page with title in both scripts,
  film, year, credits (each person a link to a search), categories, and lyrics with a script
  toggle.
- A web app for laptop and phone browsers. iOS and Android apps come later (product owner,
  2026-12-26).
- Person and film pages: every published song of a person, or in a film.
- Built with Angular (§8, 3) and served by `verimu-player` as static files, so one service,
  one port.
- No logins while it is on the home network.
- Tests: the pages render and call the API (browser test on a fixture).

### 7.1 UI design (approved by the product owner, 2026-12-28)
The mockup: https://claude.ai/artifact/KncxLAUx2MGkUF253atLrz (private to the product owner).
Later changes are expected to move blocks around, not change the design.

- **Designed for the end user**, someone who will one day pay for the service, not for curators.
- **Screens:** home, search results, song, artist, film, song not found; and phone layouts of
  home and song.
  - Home: search, *Popular now* (by YouTube views), browse by mood (the category list),
    by decade, artists.
  - Search results: tabs for all, songs, artists, films and lyrics, with a top result.
  - Song: credits, categories, lyrics, more from the same film.
  - Song not found: says the song is not there yet, with suggestions.
- **Two modes** (product owner, 2026-12-28):
  - *end user*, the default and the only mode in production;
  - *internal*, the same screens plus curator details: verified marks, how each value is
    known, the curator's changes, how a name was linked, and progress counts. A banner and blue
    labels mark everything internal.
  - One player setting, off in production, allows internal mode. When it is off the API does not
    return the internal fields at all, so they never reach a customer's device. This extends
    §8, 2.
- **Placeholders** (product owner, 2026-12-28): Profile (a link at the top), Library, Save,
  Follow and Play are shown but do nothing yet. Picture boxes stand in for album art, which is
  not expected soon.
- **Phones:** the web pages work at phone width (menus stack, touch targets at least 44 px).
  The phone layouts (bottom tabs: Home, Search, Library, Profile; a mini player bar) are the
  layout the iOS and Android apps will use later.
- **Script** (product owner, 2026-12-28): the product manager finds the mix of Roman and
  Devanagari inconsistent. End users will get a language preference that decides whether all
  text is shown in Roman or in Devanagari.

### 7.2 Script (product owner, 2026-12-28)
- A value is shown in the preferred script when it exists in it; otherwise in the other
  script. Never blank, and never machine-made text.
- Lyrics in one script only: shown, with a quiet line ("Lyrics available in English letters
  only") and the script switch greyed out. No lyrics: "Lyrics not available yet".
- Search ignores the preference: both scripts find the song.
- The internal view marks each fallback (for example, "no Devanagari name yet").
- **English letters are the default.** On 2026-12-28 every published title, name and film had
  a Roman form, but no person or film had a Devanagari one (34 of 39 titles in both scripts;
  26 songs with lyrics in both, 6 Roman only, 7 none).
- **Devanagari names wait for M2** (transliteration proposals, verified before they are
  published). No automatic spelling for display: Hindi names are ambiguous in Roman letters,
  and a wrong spelling costs trust. How the Devanagari choice appears until then (marked
  *coming soon*, or in the internal view only) is settled with the P3 plan.

### 7.3 P3 build details (agreed by the product owner, 2026-12-29; built)
- **Pages**, one address each, so any page can be bookmarked or shared: `/` home, `/search?q=&type=`,
  `/songs/:id`, `/people/:id`, `/films/:id`, `/moods/:id`, `/decades/:year`; anything else shows
  *not found*. Mood and decade lists were not drawn in the mockup; they reuse the song list of
  the results page (product owner, 2026-12-29).
- **Results as you type**, a quarter of a second after the last key.
- **Player bar on every width** (product owner, 2026-12-29): *Playback coming soon*, with the
  last song opened. Web and phone share the same UX; phones also get bottom tabs (Home, Search,
  Library, Profile). Below 700 px the phone layout is used; touch targets are at least 44 px.
- **Placeholders** as in §7.1: Profile, Library, Save, Follow and Play do nothing yet; plain colour
  boxes stand in for album art. Share works: the phone's share sheet, or the link copied.
- **The internal switch** (product owner, 2026-12-29): in the header on every page, only when
  `VERIMU_PLAYER_INTERNAL` allows it. One tap switches the page in place; the browser remembers
  it; `?view=internal` or `?view=user` in a link sets it. Web and phone the same.
- **Script** (§7.2; product owner, 2026-12-29): English letters for end users until M2. The
  Devanagari choice is offered only in the internal view (in its banner), to test fallbacks,
  which are marked there. The lyrics keep their own switch for everyone.
- **Tools** (product owner, 2026-12-29): Angular 22 (standalone components, signals, router,
  HTTP client), Node 24 on the build machine only. Plain CSS with shared design tokens, no
  Tailwind and no component library. Fonts (Inter, Space Grotesk, Noto Sans Devanagari) are
  served with the app, Latin and Devanagari sets only. Capacitor could later wrap the same app;
  React Native or native apps would reuse the API only.
- **Build and serving** (product owner, 2026-12-29): source in `web/player/`, built on the Mac
  (`npm run build`) into `src/verimu/player/web/` and committed; `verimu-player` serves it on
  the same port, with hashed files cached for a year and the page itself never cached. CI
  rebuilds and fails if the committed build is stale. The server needs no Node: pull and
  restart `verimu-player`.
- **Tests:** browser tests (`tests/player/browser`, Playwright and Chromium) at desktop and phone
  sizes, against the real API and PostgreSQL, as production (internal not allowed) and as for
  testers. They cover each screen and its links, search in both scripts and with misspellings,
  the script rule and lyrics notes, the placeholders and player bar, that no internal field
  reaches the browser in production, the switch and its memory, and phone layout and touch
  sizes.
- **Open after P3** (product owner, 2026-12-29): the floating player bar covers page content
  while scrolling; to be fixed with the other findings of a full UX review.

## 8. Questions from the plan review
All decided by the product owner on 2026-12-26:
1. **After golden: keep syncing.** *Golden* is a status. A golden value may still be corrected by
   a curator decision (FR-47) or reopened by an audit, and the app shows the correction.
2. **Flags.** `song_change` is written only when `VERIMU_PUBLISH_CHANGE_LOG` is on (on for
   testing; may be off in production); the sync is otherwise the same. `song_attribute` is
   always kept, because the sync needs it (for example, lyrics marked wrong); an API setting
   hides provenance from users in production while testers still see it.
3. **Front-end: Angular** (product owner, 2026-12-26), because the maintainer knows it.
   Playback does not favour React: the browser's audio element plays the sound in both, and the
   audio libraries (Howler.js, hls.js, the Media Session API) work from an Angular service. The
   player bar is a component in the app shell, outside the routed pages, with a service that
   owns the audio, so it keeps playing across pages. Mobile is decided later, on its own merits
   (Capacitor around the Angular app, React Native, or native); background audio needs a native
   module on every route. The server only serves the built files; Node is needed on the build
   machine only.
4. **Popularity breaks ties in search ranking**, after match quality. It only orders results;
   it is never a value or evidence (CLAUDE.md rule 7). The sync copies one popularity figure per
   song into `song_search`.
5. **Home network only, no logins, for this iteration.** Going public (hosting, HTTPS, logins
   or rate limits, the Release gate NFR-06) is decided later; the schema and API do not change.
   Set the server's DHCP reservation before testers bookmark the app.
6. **Order:** P1 now; then slice 9 (grading); then P2 and P3; then slices 10 to 12.
   Changed (product owner, 2026-12-28): P2 and P3 come next, before slice 9, for the executive demo.

## 9. Operations (product owner's steps)
- Once: create the `verimu_reader` role (`deploy/sql/roles.sql`, with `sudo`) and put its URL in
  `/etc/verimu/verimu.env` (`VERIMU_PLAYER_DB_URL`).
- Per slice: pull, `vc db upgrade` (P1), restart the services.
- P2: install and start `verimu-player` (`sudo systemctl enable --now verimu-player`).
- P3: pull, then `sudo systemctl restart verimu-player`. The pages are at http://10.0.0.179:8770/.
