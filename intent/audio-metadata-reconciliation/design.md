# Design: Increment 1, golden catalog
Author: Manoj Saxena. Status: draft. Date: 2026-12-07.
Implements: [spec.md](spec.md) (accepted). Intent: [intent.md](intent.md).

This document says **how** Increment 1 will be built: components, storage, data model, algorithms, tools, delivery order and tests. The spec says what the system must do. Requirement IDs (FR, NFR, AC, P) refer to the spec. Where this design adds a rule the spec does not cover, it is listed as a decision for the product owner (§20).

## 1. Starting point and assumptions

### Known facts
- **Metadata.** **69,940 songs** in one table, `public.songs`, in the PostgreSQL 16 database `manjodb` on a separate server, read through a read-only account. The table has one row per song, keyed by `song_id`, with titles in both scripts, film/album, release year (1931–2024), credits as text lists (singers, music directors, lyricists, actors), categories, and lyrics in both scripts. A first profile (2026-12-10) found:
  - fields are mostly filled: 89 % of songs have all six core fields; Devanagari titles 85 %; Roman lyrics 82 %, Devanagari lyrics 68 %. Filled is not the same as correct, which the baseline measures;
  - about 2 % of rows look like duplicates by comparison key (title with album, or title with singers);
  - about 7,200 rows sit on compilation-like albums (spanning several years or composers), which are likely re-releases of film songs listed elsewhere; 1,673 are tagged as remixes;
  - a third of the songs are from the 2000s and 2010s.
- **Scope.** The whole collection is processed, and curator work concentrates on a **focus set** of about 10,000 recordings (spec FR-04 to FR-06; §14.2).
- **Lyrics files.** Two folders of plain text files, one in Roman script and one in Devanagari (Hindi). Each file is named by the primary key of its song's row in the source table. Not every song has lyrics.
- **Audio.** Audio files sit in raw storage on another server and are **not linked** to any metadata. Some have embedded tags, and some are named after the song title.
- **People.** One curator, with a budget of 4 person-hours per week (spec §3, FR-48).
- **Permissions.** All are assumed granted until the Release gate (spec §1, NFR-06).

### Assumptions to confirm
Each assumption below is a working default. Changing one changes the design only in the sections listed.

| ID | Assumption | Affects |
|---|---|---|
| A-1 | Python 3.12 for the pipeline and reporting. The curator app is a browser-based web app served from the catalog server and reached from the local network (A-3); the curator needs only a web browser. See §11. | all |
| A-2 | A **new** PostgreSQL 19 database (16 until 2026-12-20, see D-2) (the *catalog DB*) holds everything we create. The source database and the audio store are only ever read, using read-only credentials. Curator corrections are stored in the catalog DB, never in the sources (§5.5). | §4, §5 |
| A-3 | One standalone Linux machine (the *catalog server*), with no GPU, on the same network as the source database and audio servers, runs the catalog database, the pipeline jobs and models, the curator web app, and report and export generation. It also holds the snapshot copies of the source data and the audio files (A-6). The original sources stay on their own servers and are only read. Curators reach the app from the local area network; it is not exposed to the internet. | §4, §11, §16 |
| A-4 | Open-source models run locally, with pinned versions. The catalog server has no GPU, so vocal separation and ASR run on an **audio worker**: a Mac Mini (M4 Pro, 24 GB memory, 16-core GPU) on the same LAN, using runtimes that use the Apple GPU (§9.6). | §3, §9 |
| A-5 | The audio collection is at most about 3,000 files in mixed formats (MP3, M4A, WAV, FLAC). This could increase in future. | §4, §9 |
| A-6 | The audio files are copied into a content-addressed store on the catalog server, so that a file changed or removed at the source cannot break reproducibility. | §4 |

### Scale
At 70,000 songs, every dataset except audio still fits comfortably in one PostgreSQL instance and in memory. This design therefore avoids distributed tools, job schedulers and message queues. Pipeline stages are ordinary command-line jobs started by hand or by cron.

## 2. Consequences of the starting data

These points shape the rest of the design.

1. **Audio linking is part of Increment 1.** No audio file is linked to a song, so the system must propose links before the audio-based lyrics check (FR-32) can run. Each link is an *audio link* field value with evidence and a status, handled like a recording merge (§9.2, decision D-5).
2. **Circularity guard.** If an audio file was linked to a song *because* its transcript matched the song's lyrics, that transcript cannot then be used to verify the same lyrics. The audio-based lyrics check counts only when the link stands without transcript evidence: tags, filename or a curator decision (§9.4).
3. **Lyrics files link deterministically.** A lyrics file links to its song through the primary key in its filename; no matching is needed. These files almost certainly share an origin with the source database, so they join the **unknown-lineage** independence group (FR-02). Agreement between a file and the database never counts as *agree*. Disagreement between them is recorded as a conflict on the lyrics field.
4. **Independent agreement must come from outside.** The source database, the lyrics files and the audio tags are all in the unknown-lineage group. So *agree* (FR-30) needs MusicBrainz or Wikidata, and those two are not automatically independent of each other (§7.3). For long-tail songs with no external coverage, every core field is single-source and needs human verification (FR-31). The spec already accepts this (spec §13, Q1).
5. **The popularity signal blocks the baseline sample.** The baseline sample (FR-60) must be split between popular and long-tail songs, so the signal (P-08, spec open question 2) must be chosen before the sample is drawn. The frozen snapshot can be taken before then (decision D-1).
6. **Curator time is the bottleneck.** Delivery is ordered so the curator can start useful work as early as possible (§18).
7. **The pipeline covers everything; people cover the focus set.** Every stage runs on all 70,000 recordings, and duplicate detection always looks across the whole collection. Review items, the baseline and audits are limited to the focus set (§14.2), which is drawn once the popularity segments exist.

## 3. Architecture

```
            READ-ONLY SOURCES                               CATALOG SERVER (one Linux host)
 ┌──────────────────────────────┐        ┌──────────────────────────────────────────────────────┐
 │ Source PostgreSQL (metadata, │        │  Source adapters ──► Raw snapshot store (catalog DB) │
 │ lyrics columns)              │───────►│        │                 + content-addressed files   │
 │ Lyrics folders (Roman, Deva) │───────►│        ▼                                             │
 │ Audio store (raw files)      │───────►│  Pipeline stages (CLI jobs, one run = one run_id)    │
 │ MusicBrainz API              │───────►│   normalize → resolve → reconcile → audio link →     │
 │ Wikidata SPARQL              │───────►│   lyrics checks → score → route → grade              │
 └──────────────────────────────┘        │        │                                             │
                                         │        ▼                                             │
                                         │  Catalog DB (append-only history + current views)    │
                                         │     ▲            │              │                    │
                                         │     │            ▼              ▼                    │
                                         │  Curator web app   Audit engine   Report & export    │
                                         └─────▲────────────────────────────────────────────────┘
                                               │ LAN
                                            Curator
```

The vocal separation and ASR steps of the audio stage run on a separate **audio worker** (a Mac Mini on the LAN), which reads audio from the catalog server and writes its results back to the catalog DB (§9.6).

**Components**

| Component | Responsibility | Section |
|---|---|---|
| Source adapters | Read each source and write an immutable snapshot | §4 |
| Catalog DB | Entities, append-only field-value history, review, audit, grades, runs | §5 |
| Normalizer | Script detection, comparison keys, transliteration proposals | §6 |
| Resolver | External-record linking, duplicate detection, merges | §7 |
| Reconciler | Per-field agree/conflict/single-source/missing classification and routing | §8 |
| Audio linker and lyrics checker | Audio inventory, linking, ASR (on the audio worker), lyrics checks | §9 |
| Scorer | Field confidence and calibration | §10 |
| Curator web app | Review queue, item screen, evidence capture, time logging, accounts, song page and search | §11 |
| Audit engine | Cohorts, risk-weighted blind sampling, threshold handling | §12 |
| Grader | golden or not golden, with stored reasons and the priority score | §13 |
| Reporter | Quality report from SQL views | §14 |
| Exporter | Versioned catalog export | §15 |

**Code layout.** One repository and one Python distribution, `verimu`. Each code base that does a distinct job is its own package under `src/verimu/`. The golden catalog is the package **`verimu.catalog`**. Later code bases, such as Increment 2 matching, sit beside it as sibling packages (for example `verimu.matching`).

```
src/verimu/
  cli.py           top-level command; mounts each package's commands as a group
  catalog/
    config.py, db.py
    cli.py         the "catalog" command group: one command per pipeline stage
    model/         table definitions, migrations (the catalog DB belongs to this package)
    history/       the only writer of field values: propose, decide, supersede; pipeline runs
    registry/      source registry, parameter sets
    adapters/      pg_source, lyrics_files, popularity_lists, survey, audio_inventory,
                   musicbrainz, wikidata
    seed/          seed values from the source snapshots (§5.6)
    normalize/     script, devanagari, roman, keys, transliterate
    popularity/    list matching, segments (§14.1)
    baseline/      draw, labels (§14)
    resolve/       blocking, features, scoring, merges
    reconcile/     classify, route
    audio/         link, separate, asr, lyrics_check
    score/         confidence, calibration
    review/        queue, decisions, time logging, search, web app (routes, templates)
    audit/         cohorts, sampling
    grade/
    report/
    export/
tests/catalog/
```

**Package rules**
- Commands are grouped by package, for example `verimu catalog seed` and `verimu catalog serve`.
- Configuration and database helpers start inside `catalog/`. A shared package is created only when a second package actually needs something.
- Other packages read the catalog only through its versioned export (§15) or its public views. They never import catalog internals and never write to the catalog DB.

**Main libraries (versions pinned at implementation):**
- SQLAlchemy and Alembic: schema and migrations.
- psycopg: PostgreSQL access.
- Typer: command-line interface.
- FastAPI, Jinja2 and HTMX: the server-rendered curator app.
- rapidfuzz: string similarity.
- indic-transliteration: rule-based Devanagari ↔ Roman.
- mutagen: audio tags.
- Chromaprint (`fpcalc`): audio fingerprints.
- Demucs: vocal separation, run with PyTorch on the Apple GPU (MPS) on the audio worker.
- A Whisper-family ASR model with Hindi support, run with **mlx-whisper** (Apple's MLX framework) on the audio worker's GPU. whisper.cpp with Metal is the alternative; the benchmark in §9.6 picks one. faster-whisper is not used, because it cannot use the Apple GPU.
- scikit-learn: isotonic calibration.
- pytest and Hypothesis: tests.

## 4. Source adapters and snapshots
Covers FR-01, FR-02, FR-03 and FR-60.

**Snapshots**
- A **snapshot** is one immutable copy of one source at one time: `source_snapshot(id, source_id, taken_at, adapter_version, record_count, content_hash)`.
- Every source record is stored as `source_record(id, snapshot_id, source_record_key, payload jsonb, content_hash)`.
- The triple *(source name, snapshot, source_record_key)* is the spec's **snapshot reference**.

**Adapters**

| Adapter | What it reads | Snapshot content | Source record key |
|---|---|---|---|
| `pg_source` | The song metadata tables (and their lyrics columns) over a read-only role, in one REPEATABLE READ transaction so the snapshot is consistent | Every row, as JSON, ordered by primary key | Table name and primary key |
| `lyrics_files` | Roman folder and Devanagari folder | File text (UTF-8 checked; invalid bytes recorded, not dropped) | Folder and primary key from the filename |
| `audio_inventory` | Audio store | Path, SHA-256, size, format, duration, embedded tags, Chromaprint fingerprint. The audio itself is copied to `audio/<sha256>` (A-6). | SHA-256 |
| `musicbrainz` | MusicBrainz web service, queried per candidate and kept to 1 request/second | Each JSON response, with request URL and time | MusicBrainz ID (recording, release group, artist) |
| `wikidata` | Wikidata SPARQL endpoint | Query results, including statement references | Q-ID and property |
| `popularity_lists` | A spreadsheet template the product owner fills in, one row per list entry, as UTF-8 CSV: list, entry number, title, film, year; optional singers, music director, rank, episode date, source URL (§14.1) | Each list's entries, one snapshot per list | List ID and entry number |

**Source survey and mapping (G-7).** The source database's schema is not documented. Before the first ingest, `verimu catalog survey pg` reads it with the read-only role and reports tables, columns, types, primary keys, row counts, null rates, encoding problems and which columns hold lyrics. It writes a draft `config/source_mapping.yaml`, which maps source columns to catalog fields. The mapping is reviewed by hand before the seed (§5.6) runs, and its version is recorded on every seeded value.

The external sources are queried, not mirrored. About 70,000 songs at a few requests each takes roughly two to three days of rate-limited calls, done once per snapshot and fully cached. Focus-set recordings are queried first, so reconciliation of the focus set can start before the rest finishes. A MusicBrainz data dump is the fallback if query volume grows.

**Closed snapshots.** When an adapter finishes, it writes the record count and content hash and closes the snapshot. A database trigger blocks any further insert into a closed snapshot, so every snapshot is immutable.

**Frozen baseline.** `verimu catalog snapshot freeze` records the first complete snapshot of `pg_source` and of each lyrics folder in the append-only table `snapshot_freeze`. It refuses if a frozen baseline already exists or if any of these snapshots is not closed. FR-60 and FR-61 measure "before" against this snapshot.

**Freeze before the first decision (G-9).** FR-60 requires the frozen snapshot to exist before the first cleanup decision. A trigger on `decision` rejects every decision while no frozen baseline exists.

**Source registry (FR-02)**
- The registry is the table `source(id, name, tier, independence_group, usage_notes)`. Every change appends a row to `source_history` with the decision, its evidence and the curator.
- Initial registry:

| Source | Tier | Independence group |
|---|---|---|
| Source PostgreSQL | 3 | unknown-lineage |
| Lyrics files (Roman) | 3 | unknown-lineage |
| Lyrics files (Devanagari) | 3 | unknown-lineage |
| Audio tags and filenames | 3 | unknown-lineage |
| MusicBrainz | 2 | musicbrainz |
| Wikidata | 2 | wikidata, decided per statement (§7.3) |
| Curator | n/a | human decisions are not sources for *agree*; they set *verified* directly |
| Curated popularity lists (§14.1) | n/a | **popularity only**: never field-value candidates, never count toward *agree* |

## 5. Catalog data model
Covers FR-10 to FR-15, NFR-01 and NFR-02.

### 5.1 Entities
- `recording(id)`, `work(id)`, `album(id)`, `person(id)` and `audio_asset(sha256, …)` carry only identity, plus the run or decision that created them.
- Album type, person kind and a group's member persons (the `members` field, a list of person IDs) are field values like any other attribute. Member links therefore follow the person-merge review rules (FR-23).
- Every attribute, including names, titles, years, credits and the audio link, is a field value (§5.2). This means one mechanism provides history, provenance and status for everything.

**Credits are field values.** For example, *singers* is one field value whose value is an ordered list of person IDs, plus `order_status`: `credited` or `unspecified` (spec §5, field definitions). Status and review apply to the list as a whole. A `credit` view expands current credit values for queries and export.

### 5.2 Field values (append-only)

Table `field_value`:

| Column | Meaning |
|---|---|
| `id` | |
| `entity_type`, `entity_id`, `field` | which attribute of which entity |
| `script` | for text: devanagari, roman or mixed |
| `value` (jsonb) | |
| `status` | proposed, provisionally_accepted, verified, disputed or unknown |
| `confidence` | |
| `method`, `method_version` | how the value was derived |
| `run_id` | the pipeline run that created it (null for human decisions) |
| `decision_id` | the human decision that created it (null for pipeline values) |
| `supersedes_id` | the previous version of the same attribute |
| `created_at` | |

Related tables:
- `field_value_source(field_value_id, source_record_id, role)` records which source records support or contradict the value.
- `field_value_check(field_value_id, check, result, evidence jsonb)` records lyrics and audio checks (pass, fail or not checkable).

**History tables and working tables (G-6)**
- **History tables** are append-only: `parameter_set`, `source_history`, `source_snapshot` (once closed), `source_record`, `snapshot_freeze`, the entity tables (`recording`, `work`, `album`, `person`), `field_value`, `field_value_source`, `field_value_check`, `decision`, `merge_event`, `grade`, `baseline_sample`, `baseline_member`, `baseline_label`, `popularity_match`, `view_check` and `popularity`.
- A change to parameters is a new `parameter_set`; earlier sets never change, so every run stays reproducible.
- **Working tables** may change: `source` (the registry's current state; every change is also appended to `source_history`), `pipeline_run` (its status when it finishes), `review_item` (its `state` moves from open to done or superseded), and `curator`. Their changes need no history, because every outcome that matters is recorded in a history table: a review item is closed by a `decision` row.

**How append-only is enforced**
- Migrations run as an owner role. The application's database role has no UPDATE or DELETE rights on history tables. A trigger rejects them anyway, as a second guard.
- A change inserts a new row with `supersedes_id` pointing to the old one.
- The **current** value of an attribute is the row that nothing supersedes, exposed as the view `field_value_current`.

**Absent values (product owner, 2026-12-23).** A curator's *mark absent* decision inserts a `field_value` with `status = verified`, `value = {"absent": true}`, `method = curator_absent` and the decision's id. It is the current value like any other, and a later pipeline value never supersedes it (FR-47): a contradicting source value raises a review item. The pipeline never writes an absent value.

**Title.** Title is stored as two attributes, `title_devanagari` and `title_roman`. The grader treats the title as met if either one meets the required status (spec §5). Lyrics are treated the same way: one script suffices (product owner, 2026-12-23). Values produced by transliteration carry `method = transliteration`, stay *proposed* until a curator verifies them, and are ignored by the grader.

### 5.3 Merges and undo
- `merge_event(id, entity_type, kind, survivor_id, merged_ids, confidence, evidence, run_id or decision_id, created_at)` records a merge. `kind` is merge, unmerge or split.
- `entity_redirect` is derived from merge events: each merged ID points to its survivor.
- Undo (FR-13) is a new `unmerge` event. Redirects are recomputed, and the next reconciliation regroups the source records. No row is deleted.
- Undoing a pipeline run (NFR-02) is a `revert` run. For every attribute the reverted run changed, it inserts a new version equal to the version before that run, unless a human decision has since superseded it. Human decisions are never reverted by a run.

### 5.4 Review, audit, grading and runs

| Table | Key columns |
|---|---|
| `review_item` | `id, kind (conflict, single_source, person_merge, record_merge, audio_link, lyrics_check, baseline, audit, cohort_recheck, link_external, curator_raised), band (1–5), target, created_by_run, state (open, done, superseded)` |
| `decision` | `id, review_item_id, curator_id, action (accept, enter, reject, unknown, confirm_merge, split_merge), evidence_kind (citation or assertion), citation, justification, seconds_spent, seconds_capped, single_reviewer, created_at` |
| `cohort` | `id, field, source_combo, decade, segment` |
| `audit_round` | `id, started_at, seed, parameter_set_id, state` |
| `audit_sample` | `audit_round_id, field_value_id or merge_event_id, weight, review_item_id, outcome` |
| `grade` | `recording_id, grade, reasons jsonb, run_id or decision_id, created_at` (append-only) |
| `parameter_set` | `id, values jsonb (P-01 to P-11, curator budget, scorer weights), created_at, note` |
| `pipeline_run` | `id, stage, code_sha, parameter_set_id, snapshot_ids, model_versions jsonb, started_at, finished_at, status` |
| `curator` | `id, name, password_hash, role (curator or adjudicator), active` |
| `export` | `id, run_id, last_decision_id, schema_version, created_at, manifest` |
| `baseline_sample` | `id, seed, drawn_at, parameter_set_id, kind (initial or fresh)` |
| `baseline_member` | `sample_id, recording_id, source_record_id, segment, decade, review_item_id` |
| `baseline_label` | `sample_id, recording_id, field, value, decision_id, created_at` (append-only; G-5). One decision per field carries that field's evidence. |
| `popularity_match` | `list_entry_record_id, recording_id, score, run_id or decision_id` |
| `popularity` | `run_id, recording_id, song_id, is_original, decade, views, list_score, lists, popular_by_views, popular_by_lists, segment` (append-only; one row per recording per segment run; migration 0008, §14.1 step 5). The run's `snapshot_ids` name the frozen, view, search and list snapshots used. |
| `popularity_watch_list` (view) | Songs with list score 1 in the latest segment run, with each matching list entry as the list gives it (§14.1 step 5). |
| `focus_set` | `id, version, rules jsonb, seed, parameter_set_id, reason, run_id, created_at` (append-only; one row per version, §14.2) |
| `focus_member` | `focus_set_id, recording_id, reason (popular or drawn)` (append-only) |

### 5.5 Where corrections are stored
The source database, the lyrics folders and the audio store are read-only inputs (A-2). **The catalog DB is the system of record** for everything Increment 1 produces, including every curator correction.

**A curator correction or addition** is stored in the catalog DB only:
1. A `decision` row records the action, the curator, the evidence and the time spent.
2. A new `field_value` row holds the corrected or added value. It has status *verified*, a `decision_id`, and a `supersedes_id` pointing to the previous version, if there was one.
3. The previous version stays in the history. The current-values view, the song page and the export show the new value, and the record is re-graded (§13).

**A missing attribute.** Supplying a value for a field that is *unknown* or empty works the same way: the decision creates the field's first verified version. The value does not need to exist in any source first.

**Later source snapshots.** The original value remains in the source and comes back as a candidate in later snapshots. The pipeline never overwrites a human decision with it (FR-47, §8 step 5). A later source change that contradicts the decision creates a conflict review item; the decision stays in force until the curator decides again.

**Outputs.** Corrections leave the system only through the versioned export (§15), which Increment 2 builds on. Nothing is written back to the source database in Increment 1 (decision D-7).

### 5.6 Seed values (G-1, G-3)
The song page, search and curator-raised items (§11.6) are delivered in M1, but the reconciler (§8) that normally creates catalog values arrives in M2. A **seed** stage fills the gap.

`verimu catalog seed` reads the frozen `pg_source` and lyrics snapshots through the reviewed mapping (§4) and:
- creates one recording per source song row, and one album per distinct album or film value;
- creates **one person per distinct raw spelling** of a name, after NFC normalization and whitespace trimming. Nothing is merged, because person merges must always be reviewed (FR-23); M3 proposes the merges;
- writes each mapped column as a *proposed* field value with `method = source_seed`, the mapping version as `method_version`, and a `field_value_source` row pointing to its source record;
- takes lyrics from the lyrics files, which are the master copy. The database lyrics columns hold the same text from the same origin, so they are a cross-check only, never a second candidate or corroboration. Every song where the two differ gets a review item;
- proposes a Devanagari title only if it contains Devanagari. A title in mixed script is proposed and also gets a review item. A title in Roman only, or with no letters, is bad data: it is skipped and listed in the seed report;
- never splits a list item. Each item in a singer, music director, lyricist or performer list is one person, and joined names such as "Simon & Diamond" are duos or bands;
- seeds the source's categories (song mood or kind) as subjective tags only, never as a core field or as evidence;
- records the page each song was scraped from (`song_infolinks`) as the origin of its seeded values. The origin shows where a value came from but does not verify it;
- stores comparison keys (§6) for titles, albums and person names, so search can use them.

These rules come from the mapping review of 2026-12-13 and are configured in `config/source_mapping.yaml`.

**How the seed is built (slice 4)**
- **Origins:** `entity_origin(entity_type, natural_key, entity_id, run_id)` records which entity was created for which natural key. The keys are:
  - recording: the source record key;
  - person: the cleaned raw spelling;
  - album: the cleaned name plus the release year, so two films that share a name stay apart until M3 merges them under review.

  A rerun reuses these entities, and an attribute that already has a value (for example a curator's) never gets a seed value.
- **Keys:** `comparison_key(field_value_id, key_version, key)` holds the §6 keys of title, album-name and person-name values. Both tables are append-only.
- **Problems become checks, not review items:** a mixed-script title, a lyrics cross-check failure, or invalid UTF-8 or NUL bytes in a lyrics file is recorded as a failed `field_value_check`. Putting a problem in the queue requires the focus set (spec FR-40), so the routing stage (§14.2, M2) turns these checks into review items for focus recordings only.
- **Lyrics comparison:** before comparing the files with the database columns, a leading byte-order mark, line-ending differences and surrounding whitespace are ignored, because they are storage artifacts.
- **Trial on the real data (2026-12-13, local throwaway database, since deleted):**
  - created 69,940 recordings, 13,689 persons, 11,410 albums and 718,760 proposed values, in about 2.5 minutes;
  - a rerun created nothing;
  - the lyrics copies agree, except for 11 songs that have Roman lyrics in the database but no file;
  - 4 Roman lyrics files contain NUL bytes, and 2 of those have no other content.

**Rules**
- Seed values are always *proposed*. The seed never classifies, routes or grades anything.
- The seed is idempotent: rerunning it on the same snapshots creates nothing new.
- From M2, the reconciler supersedes seed values in the normal way. A seed value that a curator has already corrected is a human decision, so the reconciler never overwrites it (§8 step 5).

## 6. Normalization and transliteration
Covers FR-14, FR-20 and FR-21.

The comparison key is used only for matching and is never shown as a value (FR-20).

**Delivery (G-2).** Steps 1 to 5 are delivered in M1, because search (§11.6), the seed (§5.6) and popularity-list matching (§14.1) need comparison keys. Step 6, transliteration proposals, stays in M2.

1. **Script detection.** Characters are classified by Unicode block: Devanagari U+0900–U+097F, Basic Latin and Latin-1, and other. A value with characters from both scripts is labelled *mixed*.
2. **Devanagari normalization:**
   - NFC normalization;
   - nukta forms folded to base letters for the comparison key only (क़→क, ज़→ज, फ़→फ);
   - chandrabindu folded to anusvara;
   - anusvara and nasal half-consonants folded together, except a doubled nasal (मोहम्मद);
   - zero-width joiners and danda punctuation removed;
   - ज्ञ written as gy (ज्ञान = gyan), and Devanagari digits as ASCII digits;
   - **schwa deletion**: the inherent vowel is dropped word-finally and in the context vowel–consonant–[a]–consonant–vowel, so मंगेशकर gives *mangeshkar*, not *mangeshakara*. It is kept after a conjunct (मित्र), in one-syllable words, after a nasalized syllable (ज़िंदगी = *zindagi*) and on a consonant that carries an anusvara or visarga.
3. **Roman and Hinglish normalization:**
   - lowercase, with diacritics stripped;
   - punctuation and particles (e.g. "-e-", "'") normalized;
   - phonetic folding rules applied to each word in a fixed order:
     1. x→ks, q→k, w→v, z→j, ph→f;
     2. vowel spellings: ee→i, oo→u, au/ou→o, ei→e, ae/final aye→ai;
     3. aspirate h after a consonant dropped (kh, gh, ch, sh, …);
     4. doubled letters reduced (aa→a, mm→m);
     5. iy before a vowel→i (kiya = kia), a silent final h after a vowel dropped (toh = to), y after a vowel and not before one→i (jay = jai);
     6. m before a consonant→n (ambar = अंबर);
     7. in words of two or more syllables: e→a in a word-final closed syllable (Jaikishen = Jaikishan, Mangeshker = Mangeshkar), then a silent final e after a consonant dropped (Kishore = Kishor), then a final a dropped (final schwa variants).
4. **Cross-script key.** Devanagari text is transliterated to Roman with a rule-based scheme (indic-transliteration, ITRANS), after schwa deletion and with the anusvara written as *n*, and then passed through the same Roman folding. Text in either script therefore produces one comparable key. Keys are stored with their key version (`keys-1`); changing any rule changes the version.

   Keys are deliberately coarse: they find candidates, and a curator or the scorer decides. Abbreviations (Mohd for Mohammed) and initials (R. D.) are not folded; they are handled as person aliases from curator decisions (FR-47).
5. **Similarity.** Comparisons use rapidfuzz token-set ratio on the keys. The raw-form distance is kept as a feature, because large spelling distance between agreeing variants is an audit risk factor (FR-44).
6. **Transliteration proposals (FR-21).** For names and titles that have only one script, the pipeline proposes the other script form. Confidence comes from round-trip agreement: Devanagari → Roman → Devanagari returns the same key. A learned Roman → Devanagari transliterator (for example the AI4Bharat IndicXlit model) can be added later behind the same interface, with its version recorded.
7. **Original spellings kept (FR-14).** Every source spelling remains in `source_record`. Every distinct spelling of a person's name becomes a proposed alias of that person, tagged with its script and source.

**Test data.** A curated list of known variants (`tests/catalog/fixtures/known_variants.txt`), built up from curator decisions, is a permanent regression test. For example: किशोर कुमार / Kishore Kumar / Kishor Kumar; लता मंगेशकर / Lata Mangeshkar / Lata Mangeshker; Shankar–Jaikishan / Shankar Jaikishen.

### 6.1 Category list (spec FR-25)
One list of category names, approved by the product owner on 2026-12-25 (slice 14).

- **The list.** `config/categories.yaml`, versioned. Each category names the source tags merged into it; `prefixes` catches families such as every "Raga - …" tag. A second group, `tags`, is kept as it is: Remix Songs, Title Song, the Filmfare tags, All Time Great, Live Performance, Unreleased, Instrumental, Pop and Rock. They are not moods, but curators see them and may correct them (product owner, 2026-12-25).
- **Version 1 (15 categories).** Love Songs; Sad Songs; Playful Songs; Happy Songs; Devotional Songs; Sentimental Songs (a separate category: the curator decides, product owner 2026-12-25); Dance and Party Songs; Ghazals and Qawwalis; Classical (Raag Based); Folk Songs; Patriotic and Motivational Songs; Philosophical Songs; Occasion Songs; Children's Songs and Lullabies; Other Moods. The file lists the source tags under each.
- **Matching.** Case, extra spaces and a trailing "song" or "songs" do not matter, so "Sad Song", "sad songs" and "Sad" are one name. A tag on neither list is kept as typed.
- **Order.** Categories in list order, then kept tags, then unknown tags.
- **The stage.** `verimu catalog categories` renames each recording's current categories value. A changed value gets a new `proposed` value (method `category_list`, method version = list version) that supersedes it, with the old value's sources and the `subjective` check. Values set by a decision are never changed (FR-47). Rerunning with the same list writes nothing and records no run. The report lists tags not on the list, from the source and typed by curators, so the list can grow.
- **The remix rule.** The focus set finds remixes by a category containing "remix" (§14.2). "Remix Songs" is a kept tag, so the rule sees the same recordings after renaming.
- **A new list version.** Edit the file, bump `version`, rerun the stage, and restart the curator app (it reads the list at start).

## 7. Matching and entity resolution
Covers FR-22, FR-23 and FR-24.

### 7.1 Candidate generation (blocking)
Candidates are pairs that share a key prefix: title key, plus album key or year ± 1. For persons, candidates share a name key or are close in phonetic edit distance. At 70,000 songs this still gives a manageable candidate set. Blocking always runs across the whole collection (spec FR-04).

### 7.2 Scoring
Each candidate pair gets a feature vector:
- title similarity;
- album similarity;
- year difference;
- credit overlap (Jaccard on person keys);
- lyrics similarity (first lines, on keys);
- audio fingerprint match, where both records have linked audio;
- duration difference.

Version 1 of the score is a **transparent weighted formula**. Its weights are stored in `parameter_set` and documented in the report appendix. Once curator merge decisions accumulate (target: at least 200 labelled pairs), a logistic regression trained on them replaces it, calibrated as in §10. The model version is recorded on every merge proposal.

**Routing (FR-23)**
- **Person** merges always become `person_merge` review items in band 2.
- **Recording and album** merges with score at or above P-05 are applied as provisional `merge_event`s and enter the audit population (FR-44).
- All other merges become `record_merge` review items in band 5.

**Versions, not duplicates (FR-24).** If two recordings share a work (high title and lyrics similarity) but differ in singer set, or in duration by more than 15 %, the pair is labelled a *possible version*. It is never auto-merged; it is sent to review with the label shown.

### 7.3 Linking to MusicBrainz and Wikidata
External records contribute values only after the catalog record is linked to them.

1. **Search.** For each recording, search MusicBrainz by title (both script keys) plus artist and release-group names. Search Wikidata for the album (film items), and for persons by name and occupation.
2. **Score** each candidate link with the same features. A link at or above P-05 is *active*. A link below P-05 becomes a `link_external` review item in band 5.

   A wrong link would create false agreement, so only active or curator-confirmed links contribute values. For the same reason, links follow the same rules as merges and enter the audit population.
3. **Album-level evidence.** Wikidata rarely has individual Hindi songs, but it often has the film: its publication date (P577), composer (P86) and sometimes lyricist. These contribute album-level candidates to the recording's *release year* and *music director* fields.
   - A film with more than one music director contributes no music director candidate to its songs.
   - Film release year contributes to release year only for album type *film soundtrack* (spec §5: release year is the first commercial release of the film).
4. **Independence per value.** A Wikidata statement whose reference says *imported from* MusicBrainz, or cites a MusicBrainz ID as its only reference, is placed in the **musicbrainz** independence group, not wikidata. Statements with no reference are kept in the wikidata group but given tier 3. Two values count as independent only if their groups differ after this check.

## 8. Reconciliation engine
Covers FR-30 and FR-31.

For each current recording, after merges, and for each field, the engine runs these steps:

1. **Gather candidates.** Collect candidate values from all linked source records, and note each one's independence group (§4, §7.3).
2. **Compare.** Compare candidates on their comparison keys:
   - **text fields:** key similarity at or above the field's match threshold (stored in `parameter_set`; initially 0.92 for titles and 0.95 for names);
   - **year:** exact match;
   - **credit lists:** equal as *sets* of resolved person IDs. Order is compared separately and sets `order_status`.
3. **Classify:**
   - **agree:** at least P-02 distinct independence groups support one value and no group supports another;
   - **conflict:** two or more groups support different values;
   - **single-source:** all candidates come from one group (including the unknown-lineage group, however many sources it has);
   - **missing:** there are no candidates.
4. **Route** as spec FR-31 says:
   - **agree** with confidence at or above P-04 → provisionally accepted;
   - **conflict** → disputed, and a band 1 item if the field is core;
   - **single-source** → proposed, never provisionally accepted. It becomes a band 5 review item if its confidence is below P-04, or if it is a core field of any record (long-tail by normal routing, popular by the band-5 rule in spec FR-31). A non-core value at or above P-04 stays proposed with no review item;
   - **missing core field** → unknown, and listed in the coverage view.
5. **Respect human decisions (FR-47).** If the current value was set by a human decision, the engine never supersedes it. If new source data disagrees with that decision, the engine creates a `conflict` review item linked to the decision and leaves the value alone.

**Rule code.** The rules are one module with a version string. That version is recorded as `method_version` on every value they produce.

## 9. Audio linking and lyrics checks
Covers FR-32, FR-33, FR-36 and the *audio link* field.

### 9.1 Audio preparation
For each new audio SHA-256, the pipeline runs these steps once. Results are cached by *(sha256, tool version)*, so reruns never infer again (NFR-03):
1. Decode to 16 kHz mono WAV, kept in a temporary location.
2. Compute a Chromaprint fingerprint. Identical or near-identical fingerprints group duplicate audio files, which is evidence for FR-22.
3. Run **vocal separation** (Demucs) to remove most of the background music. Sung Hindi film audio over full orchestration is hard for ASR without it.
4. Run **ASR** on the vocal stem with a Whisper-family model run with mlx-whisper on the audio worker (§9.6), language fixed to Hindi. The Devanagari transcript is stored with per-segment confidence, model version and runtime version.

Steps 3 and 4 run on the audio worker. Steps 1, 2 and 5 can run on either machine.
5. Compute the transcript's comparison key (§6).

### 9.2 Linking audio to recordings
1. **Tag and filename evidence.** Read title, album, artist and year from the tags. Parse the filename and folder path for title and album, splitting on common separators and removing track numbers and site tags. These become candidates from the *audio tags and filenames* source, which is in the unknown-lineage group.
2. **Candidate recordings.** Block on title key and score with title, album and artist similarity. This gives `tag_score`.
3. **Transcript evidence.** For each candidate recording that has lyrics, compare the transcript key with the lyrics key in both scripts. Use a windowed token-overlap score, because ASR on songs drops and repeats lines. This gives `transcript_score`.
4. **Link confidence.** Combine `tag_score` and `transcript_score` (weights in `parameter_set`). Record which evidence the link rests on.
5. **Routing** follows the recording-merge rule (D-5):
   - confidence at or above P-05 → the *audio link* value is provisionally accepted and enters the audit population;
   - otherwise → an `audio_link` review item in band 5, with an inline player on the item screen.

Audio that matches nothing is listed in the coverage report as *unlinked audio*. Increment 1 does not try to create recordings from it, because enrichment is out of scope.

### 9.3 Lyrics-to-recording check (FR-32, FR-33)
For each lyrics field present (Roman, Devanagari):
- **Audio check.** If the recording has an *eligible* audio link (§9.4), compare the transcript with the lyrics. Pass if the windowed overlap is at or above the threshold. Fail if it is below a lower threshold. In between, the result is *not checkable*.
- **Text check (otherwise).** Check that the title words appear in the lyrics (the opening line or refrain usually contains them), and compare with other lyrics sources for the same recording in either script.
- **Outcome.** Store the result and its evidence in `field_value_check`. A *fail* sets the lyrics value to disputed and creates a `lyrics_check` review item; it becomes part of the song's band-1 song review when the song is in the focus set, otherwise band 5.

### 9.4 Circularity guard
An audio link is **eligible** for the lyrics check only if one of these holds:
- a curator decision confirmed it; or
- its confidence *without* `transcript_score` is still at or above P-05.

Otherwise the lyrics check uses the text method. The evidence records which path was used.

### 9.5 Roman ↔ Devanagari consistency (FR-36)
When both lyrics fields exist, transliterate the Devanagari to a Roman key and compare it with the Roman key line by line, with alignment. A mismatch sets both fields to disputed with the evidence attached. It most often means one of the two files belongs to another song.

Lyrics from the source database and from the files are compared the same way. A disagreement is a conflict between two sources in the same group, so it is recorded as a conflict and sent to review. It is never treated as agreement.

### 9.6 Audio worker
The catalog server has no GPU (D-3). Vocal separation and ASR therefore run on a Mac Mini (M4 Pro, 24 GB memory, 16-core GPU) on the same LAN. The catalog server stays the system of record.

**How it works**
1. The worker asks the catalog DB for audio SHA-256s that have no cached result for the current tool versions.
2. It reads each file from the content-addressed store on the catalog server (A-6).
3. It runs Demucs (PyTorch on the Apple GPU) and ASR (mlx-whisper), and writes the transcript, segment confidences, model versions and runtime version to the catalog DB.
4. Separated vocal stems are temporary and are not kept.

**Access.** The worker connects with its own database role. That role can read the audio queue and insert audio results, and can do nothing else.

**Interruptions.** The Mac may sleep or be busy with other work. Every file's result is committed on its own and cached by *(sha256, tool versions)*, so a stopped job resumes where it left off, and no file is processed twice (NFR-03).

**One runtime per collection.** Different Whisper runtimes give slightly different transcripts. One runtime and model version is used for the whole collection and recorded in `model_versions`. Changing either is a new tool version, which reprocesses everything.

**Throughput.** About 3,000 files (A-5) at around 4 minutes each is about 200 hours of audio. On the Mac's GPU, vocal separation and ASR are each expected to take roughly 10 to 20 hours in total; on the catalog server's CPU they would take several days each. These are estimates. A **benchmark** of 20 representative songs replaces them, and also gives an early check of transcript quality on sung Hindi (§20).

## 10. Confidence scoring and calibration
Covers FR-34, FR-35 and FR-63.

**Version 1: a rule-based score.** Each field value gets a raw score from a documented formula with weights in `parameter_set`. The inputs are:
- the number of independent groups agreeing;
- the best tier among them;
- the variant distance (penalty);
- the lyrics and audio check result;
- the cohort's past audit error rate (penalty, once known).

The formula and its weights appear in the report appendix, so a confidence value can always be explained.

**Calibration.** Labels come from audit outcomes and from the after-cleanup reference sample. Once a field group has at least 100 labels, an isotonic regression maps raw scores to calibrated confidences, and the scorer version changes. Until then, values carry the raw score and the report marks those bands *uncalibrated*.

**Human decisions (FR-35)** carry confidence 1.0 for grading. Their status is verified, and they keep their single-reviewer and assertion flags.

**Calibration report (FR-63).** For each confidence band (0.5–0.7, 0.7–0.9, 0.9–0.97, ≥ 0.97), the report shows the claimed mean, the observed accuracy, the number of labels and a Wilson 95 % interval, split by segment.

## 11. Review service and curator app
Covers FR-40 to FR-43, FR-48, NFR-04 and NFR-05.

### 11.1 Queue
All open items sit in `review_item` with a band (FR-48) assigned when the item is created:

| Band | Contents |
|---|---|
| 1 | Song review (spec FR-41; slice 10b, §11.2): one item per focus song that is not golden, covering all its open text attributes, conflicts included (product owner, 2026-12-23). Curator-raised core items come first |
| 2 | People: person checks (slice 10a, below) and person merges, including group member links |
| 3 | Baseline sample (FR-60) |
| 4 | Audit samples |
| 5 | Everything else: upload checks, name links (§11.7), record merges below P-05, external links, audio links |

**Next item.** One SQL query picks the next item, ordered by band. Within band 1, songs are ordered by their latest priority score (§13), highest first, with about P-13 of picks taken from long-tail songs: after every four popular picks, the highest-scoring long-tail song comes next. Ties go to the lower recording id. **Band 2, person checks (product owner, 2027-01-01):** people credited on songs that wait only for people come first (`target.waiting` > 0), so those songs become text golden soonest; then people by how many focus songs that are not golden credit them (`records_affected`). Within other bands: records affected, descending; long-tail before popular; age (product owner, 2026-12-23). **Band 3, the baseline (product owner, 2026-12-26):** popular and long-tail stay balanced. The next record comes from the segment with fewer records done so far (popular on a tie), so an uneven start is caught up; within a segment the order is fixed and random, from the sample's stored seed and the recording id (MD5 of `seed:recording`), so partial results spread over decades and the source's order. Until 2026-12-26 the general rule served all 200 long-tail records first, in recording-id order: the first 29 done were all long-tail. Before 2026-12-23, band 1 held per-field conflicts and was ordered core field first, then records affected. The curator can also filter by field, decade, person, album and item kind.

**No baseline share on Next (product owner, 2027-01-01).** The general *Next item* stays in band order, so once bands 1 and 2 have items they come before the baseline. The baseline's share of the week may change; the curator keeps the baseline going with its Start button. P-14 is not enforced by the queue.

**Pick next (product owner, 2027-01-02).** A second button, *Pick next*, runs two lanes in parallel: baseline records (band 3) and person checks (band 2).
- Each pick comes from the lane with **less curator time this week** (Monday to Sunday, all curators, from the decisions' logged seconds). A tie goes to the baseline. So each lane gets about half the time, as P-14 asks, whatever an item takes.
- Within a lane the usual order holds: the baseline's long-tail and popular rule; person checks for songs that wait only for people first, then by focus songs.
- Next and Skip stay in Pick next (`/next?mix=pick`). When one lane has nothing open, Pick next serves the other; when both are empty, the button is not shown.
- The home page shows this week's time and the open items of each lane, and which lane comes next. The general *Next item* and the Start buttons are unchanged.
- Why these two lanes: in the survey of 2027-01-02, no focus song was golden, and almost every one waited on both its attributes and its people. A person check clears one person on every focus song that credits them: the 100 most-credited people clear every credit of 954 songs, the top 500 of 4,081. 137 checks make 37 baseline songs golden.

**Working on one kind (product owner, 2026-12-17).** After a decision or a skip, Next stays with the kind of item the curator was working on, within any other filters they chose, so a curator doing upload checks gets the next upload check. When none of that kind are left, the home page says so. The home page lists each kind with its open count and a Start button, and every item shows how many of its kind are left.

**Focus filter (spec FR-06).** A pipeline stage creates a review item only if the item affects at least one recording in the current focus set: the recording itself for field items, either side for a merge, and any crediting recording for a person merge. Curator-raised items (§11.6) are allowed on any recording. Items for recordings outside the focus set are not created and later revived; when the focus set grows, the next pipeline run creates the items for the new members.

**Projection (FR-48, FR-66).** For each band, the median `seconds_spent` of past decisions of the same kind (or a seed estimate before there is data) is multiplied by the open count. That total is divided by the weekly budget to give projected weeks. Cohorts with provisionally accepted values that have no audit yet are listed.

### 11.2 Item screen

**Song screen (product owner, 2026-12-23).** A band-1 item opens one song with every text attribute on one page, settled ones collapsed. Each open attribute offers accept, enter, reject, mark unknown and *mark absent* (not for the title). One citation can be applied to several attributes at once, as on the baseline screen (slice 6b). The screen shows why the song is not golden (the grader's reasons), its priority score and the score's three parts, and flags disputed attributes. Time is logged per song and split evenly across the decisions made.

One screen per item, with no other tools needed (NFR-05):
- the candidate values side by side, in their original scripts (with the operating system's Devanagari fonts, §11.4a);
- each candidate's source, tier and snapshot reference, and a link to the source record JSON;
- the pipeline's classification, confidence and the scorer's main reasons;
- related records (same album, same people);
- check results, and the inline audio player for audio items.

**Blind items.** Audit items hide the pipeline's chosen value and confidence (FR-44). Baseline items are not blind (below).

**Baseline items (G-5).** There is one baseline item per sampled record, not one per field, so the curator researches a song once.
- The screen shows an **identity anchor** from the frozen snapshot: the title, the film or album, and the first line of the lyrics. This tells the curator which song it is.
- **All text attributes are shown (product owner, 2026-12-17; nine attributes from 2026-12-24).** The anchor fields are highlighted at the top; the snapshot's release year, singers, music director, lyricist, actors, categories and lyrics are shown below them. Lyrics are checked in each script the source has: the right song and complete. The curator confirms, corrects, marks absent or marks unknown each attribute from their own research (slice 8a):
  - **Title** shows the Roman form, else the Devanagari (spec FR-15). A title label records its script. A *Google* button right after the title searches Google for it, words joined by `+` (product owner, 2026-12-24).
  - **Lyrics in both scripts (product owner, 2026-12-24).** Lyrics take two rows, *Lyrics (Roman)* and *Lyrics (Devanagari)*, each with the same choices and its own label (`lyrics_roman`, `lyrics_devanagari`), so both texts are validated in one visit and never revisited. A script the source lacks shows *none in the source*.
  - **Absent** (not for the title) is stored as `{"absent": true}` with action `enter`, and needs evidence; a justification is enough (FR-43).
  - **Lyrics** are shown folded, with the first two lines. A confirmation stores the script and a SHA-256 of the text shown (`{"verdict": "right", ...}`). A correction names the problem (wrong song, incomplete, garbled or wrong words) and may carry the right text, whose script is detected.
  - **Categories** are tick boxes from the category list (§6.1; product owner, 2026-12-25): the categories, then the kept tags under *Other tags*, then any shown tag the list lacks. The shown categories start ticked. To correct, the curator changes the ticks, one or more, types any category the list lacks, and chooses Correct. Typed names go under the list's names. Before 2026-12-25 they were typed, one per line; the labels saved then are compared through the list. The attribute's own box takes the curator's judgement, stored as a curator assertion. Only a category that clearly does not fit is an error; a missing category is an error only if the curator is sure one applies (product owner, 2026-12-24).
  - **How your answers are used (product owner, 2026-12-24).** A folded hint above the form tells the curator what each choice means, that Confirm, Correct and Absent need a source, that saving changes nothing in the catalog (labels are applied later; *Flag or correct* on the song page fixes it now), and that saved answers are final.
  - **Not a song (spec FR-16; product owner, 2026-12-25).** A *Not a song* button closes a record that is no song at all with one decision and the shared evidence. It writes the label `record_kind` = `{"not_a_song": true}` and the curator decision `record_kind` = `not_a_song` on the catalog. It is the one baseline answer that changes the catalog, since it decides about the record, not a value. A real song with bad data (for example the 370 records titled "List of songs", whose source pages are real songs) is corrected instead.
  - Showing the source values risks labels leaning toward them, which would make the baseline error rate read low. The report discloses that labels were made with the source values in view. If agreement with the source looks too high, the product owner revisits hiding the four fields.
- Each field gets its own evidence (citation or curator assertion) and is stored as a `baseline_label`. One *same citation for all fields* box fills every field's evidence; any field can override it. *Unknown* needs no evidence. The item's logged time is split evenly across its decisions (AC-12).
- **Labels are text and never create entities (product owner, 2026-12-18).** Each field is typed text, prefilled from the source; names go one per line. A label never creates a person or album and never changes a catalog value by itself (spec FR-60). **Label reuse (product owner, 2026-12-24; built in slice 16, `slice-16-plan.md`, agreed 2026-12-31).** `verimu catalog baseline apply` runs nightly, first in `verimu-publish.service`, with no curator time. It turns each label into a catalog value:
  - **The decision is the label's own.** The value's `decision_id` is the label's decision (curator, evidence, logged time), so no time is counted twice and the value is traced to its label. Method `baseline_apply`, version 1. When the value equals the current one it keeps that value's source links (AC-06).
  - **Confirm, correct and absent** are written as verified. **Unknown** is written as unknown, as *mark unknown* does. **Lyrics marked wrong with no right text** are written as unknown, as a *reject* does. A lyrics confirmation applies only while the text has the confirmed SHA-256. Pasted lyrics go to their own script's field.
  - **Names** resolve to the person or album the source credited when the comparison keys agree, or to the entry a reviewer's name link chose (§11.7, including a new one). *Matched by name* is not enough. An attribute is applied only when all its names resolve, so a waiting attribute is applied on the first night after its link is decided; *can't tell* is never applied. A spelling correction to a name does not change the person's name; names are checked in the person check (slice 10a, below).
  - **Never overwritten** (rule 5, FR-47): an attribute that already has a curator decision is not applied, and each label is applied once, even if a later decision supersedes the value. A rerun writes nothing.
  - The songs touched are regraded in the same transaction (§13). The publish reads an applied value as its label, so the music player does not change.
  - Dry run on the server, 2026-12-31: 90 songs; 860 answers to apply, 800 as verified and 60 as unknown; 40 attributes wait for a name link; nothing else held back.
  After-cleanup error rates use only a fresh sample (spec FR-61). Suggesting existing people and albums while typing is not built yet (slice 6b); it can be added without changing the labels. New people, albums and other entities come only through the entity-creation workflow (E-2, §22).

**Actions** (FR-43): accept, enter, reject, mark unknown, confirm merge, split merge. The evidence form requires one of:
- **citation**: free text plus an optional URL;
- **curator assertion**: a required written justification. The item is then tagged *pending second review* while there is one curator.

**New people and albums.** When the curator enters a credit or film/album value, the entry field searches existing persons or albums by comparison key (§6), in either script. If none matches, the curator can create a new one in the same decision:
- **Person:** canonical name in at least one script, and kind (*individual* or *group*, with member links for a group). Optionally the other script form and aliases.
- **Album:** name in at least one script, and type (film soundtrack, non-film album or single).

The new entity's identity row and its name field values are written with the same `decision_id`, so they carry the same evidence and history as the credit itself. A person created this way counts as **confirmed** for grading (§13), because a curator has verified its name. The pipeline's duplicate detection (§7) still runs on new entities. If a new person turns out to duplicate an existing one, the merge goes to review like any person merge (FR-23).

**Person check (slice 10a; product owner, 2026-12-30 and 2027-01-01; `slice-10-plan.md`).** A person is confirmed once, by a decision about the person (§13). Items are kind `person_check`, band 2, one per unconfirmed person credited on a focus song that is not golden. `verimu catalog people queue` creates them nightly, after the grader and the publish. It refreshes the counts that order open items and closes, as *superseded*, items whose person was confirmed some other way or is no longer on such a song. A rerun writes nothing.
- **The screen** shows the person's name with a *Google* button, their kind, credits by role, songs in the catalog and the focus set, years, and example songs with their state (*waits only for people* first). It lists the curator's earlier citations on credits of this person (baseline answers applied, or item decisions), each with *Use this citation*, which fills the evidence; the curator still chooses and saves. Similar names in the catalog are shown for reference only; merging is person merges (M3).
- **The name is right** is *accept*: the current name becomes verified with the decision and keeps its source links. **Correct the spelling** is *enter*: a new verified name, with its comparison key, supersedes the old one; every song that credits the person shows it. Both need evidence and decide the kind (one person or a group) too; a kind is written only when it differs from the current verified one. **Can't tell** needs no evidence and writes no value: the person stays unconfirmed, and the nightly queue does not ask again.
- Every song that credits the person, in the focus set or not, is regraded in the same transaction. The screen says how many songs become text golden on save.
- **Check this person** on the person page opens the open check, or a curator-raised one, for any unconfirmed person.
- The single name is checked, in its own script. A second-script name waits for M2 (product owner).

**Song review (slice 10b; spec FR-41; product owner, 2026-12-23, 2026-12-30 and 2027-01-01; `slice-10-plan.md`).** One item per focus song that is not golden and has an attribute to ask. Items are kind `song_review`, band 1. `verimu catalog songs queue` creates them nightly, after the people queue. It refreshes what open items ask (`target.asks`) and their segment, and closes, as *superseded*, items whose song became golden, left the focus set or has nothing to ask. A rerun writes nothing.
- **What is asked.** An attribute that is not settled, unless a curator already decided it (verified, absent or unknown): it is not asked again. Title and lyrics have a form per script: the attribute is asked while a form has a value no curator decided, or while no form is decided. So a song whose only open attributes the curator marked unknown gets no item; the home page counts such songs.
- **Not while in the baseline.** A song with an open baseline item gets no song review. Its baseline answers come first and are applied to the catalog (slice 16), so nothing is asked twice.
- **The screen** is laid out like the baseline screen, but works on catalog values: every answer is a curator decision and takes effect on save. It shows why the song is not golden, each attribute's value with its status and sources, and each credited person's state (*confirmed*, or *to check →*, which opens that person's check and comes back). Settled attributes and curator unknowns are shown greyed and not asked.
- **Answers.** *Confirm* is *accept*: the current value becomes verified and keeps its source links. *Correct* is *enter*. *Absent* is as on the item screen (not the title). *Unknown* needs no evidence and applies to every form no curator decided. Title: *Correct* takes either script or both; a form typed unchanged is confirmed. Lyrics: each script with text gets its own row when both have one; *Wrong* needs the problem, which is kept with the decision's justification; with no right text pasted, the text becomes unknown (action *reject*), and pasted text is stored in the field of its script.
- **Credits and the film** are resolved to catalog entries: a name with the key of someone already credited is that person; else one exact match or one entry with the same key; else the curator chooses from the candidates or creates a new person or album with the decision. No typed names are left to link later.
- **Every asked row needs an answer.** One decision per row, with the shared evidence or the row's own; nothing is written if any row is refused. The logged time is split evenly over the decisions (AC-12). The song is regraded once, at the end, in the same transaction (§13).
- **Order** (§11.1): by the song's current `song_priority` score, highest first; after every four popular songs done (P-13 = 20 %), the highest-scoring long-tail song; ties to the lower recording id. The home page's list shows band 1 by score.

**Batch actions** (NFR-05). Only "apply this alias decision to all N credits" is offered. It writes one decision per affected value, with the time spread across them.

**Keyboard shortcuts.** One key per action, plus next item.

### 11.3 Time logging
`seconds_spent` runs from when the item is opened to when the decision is submitted. Gaps of more than 10 minutes without input are excluded, and the decision is marked `seconds_capped`. Weekly totals feed FR-66 and AC-12.

### 11.4 Accounts and access
**Simple LAN login (product owner decision, 2026-12-13).** All curators and reviewers work on the local network, so M1 uses a deliberately simple login. The formal login is recorded as enhancement E-1 (§22).

- **One account per person.** A name and a password, so that every decision is attributed to a named reviewer (NFR-04). There are no shared accounts.
- **Accounts are managed from the command line on the server:**
  - `verimu catalog curator add <name>` prompts for a password;
  - `verimu catalog curator password <name>` resets it;
  - `verimu catalog curator disable <name>` deactivates an account.
  
  There is no sign-up page and no e-mail reset.
- **Password storage.** Only a salted hash is stored, using scrypt from the Python standard library.
- **Session.** A successful login sets a signed session cookie (HttpOnly, SameSite=Lax). Its signing key is in the server's `.env`.
  - The session lasts 12 hours, and a *Log out* button ends it.
  - Disabling an account takes effect at the next request.
  - No session table is needed.
- **Forgery guard.** Every form post must come from the app's own pages: the SameSite cookie plus an Origin-header check. This is invisible to curators.
- **Network.** The app listens only on the LAN address of the catalog server, over plain HTTP, and is not reachable from the internet. Passwords therefore cross the LAN unencrypted. On a private network this is accepted for M1. HTTPS is part of E-1.
- **What it leaves out on purpose:**
  - password rules;
  - lockout after failed attempts;
  - two-factor login and single sign-on;
  - a login audit trail.
- **Roles.** Roles are *curator* and *adjudicator*. The adjudicator role exists but is not assigned while there is one curator.
- **Attribution.** Every decision stores `curator_id` (NFR-04).

### 11.4a Delivered in M1 (slice 5, 2026-12-13)
- **Delivered:**
  - login;
  - the queue, with its order and filters, the next and skip actions, and the band counts;
  - the field item screen, with the current value, its sources and raw source values, checks, and related songs;
  - the four field actions: accept, enter, reject and mark unknown. *Mark unknown* needs no evidence (FR-43), and the others need a citation or an assertion;
  - creating a person or album within a decision;
  - keyboard shortcuts;
  - time logging, through a `review_timer` working table and a heartbeat every minute while the curator is active;
  - the weekly hours against the budget, shown in the header;
  - search in either script;
  - the song, person and album pages, field history and source-record view;
  - Flag or correct, and the curator account commands.
- **Moved to slice 6:** the baseline item layout (identity anchor, all fields shown, `baseline_label`), because it needs the baseline draw. Delivered in slice 6b.
- **Later milestones:**
  - merge actions (confirm, split), in M3 with merges;
  - group member links and person aliases, in M3;
  - the batch alias action, which needs aliases;
  - grades on the song page, which come with the grader.
- **Fonts:** Devanagari uses the operating system's fonts (Noto Sans Devanagari, Kohinoor Devanagari or Mangal), so nothing is downloaded on the LAN.
- **Checked on the real data** (local throwaway copy, 69,940 songs): search answers in under 0.15 s in either script; song and item pages take under 0.2 s; a person with thousands of songs takes about 0.35 s.

### 11.5 One-curator mode
A configuration flag `second_review_enabled = false` (spec §3, FR-46) has these effects:
- every decision gets `single_reviewer = true`;
- no second-review items are created;
- the report shows agreement rates as *not yet available*, with the count of decisions waiting.

When the flag is turned on, the audit engine draws the P-09 sample from all past single-reviewer decisions, plus every decision resting on a curator assertion.

### 11.6 Song page and curator-raised items
The queue covers what the pipeline finds. The song page covers what the curator notices for themselves.

**Search.** The curator can search by title, person or album in either script. Queries are matched on comparison keys (§6), so a search for "Kishor Kumar" also finds किशोर कुमार and "Kishore Kumar".

**Song page.** For one recording, the page shows:
- every field, with its current value, status, confidence and sources;
- the record's grade and the reasons for it;
- for each field, a link to its full history (NFR-01).

**Is it a song? (spec FR-16).** The song page lists `record_kind` with the other fields ("A song (not reviewed)" when there is no value). *Flag or correct* on it marks a record *not a song*, or restores it, as an ordinary decision with evidence. A record that is not a song carries a notice at the top of its page.

**Categories (spec FR-25).** Correcting categories on the item screen uses the same tick boxes as the baseline screen (§11.2), with the current categories ticked and a box for a new one.

**Flag or correct.** Each field has a **Flag or correct** button. It creates a `review_item` of kind `curator_raised`:
- band 1 if the field is a core field, otherwise band 5;
- the curator can resolve it at once on the normal item screen (§11.2), or leave it in the queue.

There is **no direct edit path**. A correction goes through the same actions, evidence rules (citation or curator assertion), time logging and history as every other decision, so FR-43, FR-47 and NFR-01 hold.

**Effect on audits.** If the corrected value was provisionally accepted, the correction is an error found *outside* the audit sample.
- It is recorded against the value's cohort as a *reported error*.
- It is not added to the sampled error rate, because errors found by browsing would bias that rate.
- Each new reported error triggers an extra audit round for that cohort (§12).

### 11.7 Name links (slice 15; product owner, 2026-12-29)
A baseline label holds names as text (FR-60). The publish links each typed name to the person or film the source credited when the comparison keys agree. Otherwise it links by name when exactly one catalog entry has that key (*matched by name*), or leaves it *not linked* (none, or several). Both need a human: two people can share a name, and the catalog has spelling duplicates (*Sukhwinder Singh* and *Sukhwinder Sing*). On 2026-12-29 the server had 36 such names in 63 published songs: 23 matched by name, 3 shared by two catalog people, 8 new to the catalog, 2 albums.

- **Items.** `verimu catalog names queue` creates one `name_link` item per song, field (singers, music director, lyricist, on screen, film) and typed name that has none yet, in **band 5**, so it never comes before song or baseline work. It runs after each nightly publish; a rerun creates nothing (rule 10). Reviewed songs are baseline songs, so the focus filter holds (FR-06).
- **Who.** A reviewer the product owner assigns works through them at their own pace, from the home page's *Name links* Start button. Their time is logged on their own account as **extra capacity**, outside the curator's 4 hours a week (product owner, 2026-12-29).
- **Screen.** The song (title, film, year, credits); the **song attribute** being linked, named plainly ("Song attribute: Actor (on screen)"), with every name entered for it and the one in question highlighted; the question in a sentence ("The curator entered “Jagdeep” as an actor of this song. Which catalog person is this actor?"). When the same name is entered in another attribute of the song (one person can be singer and lyricist), a notice says that is a separate item (product owner, 2026-12-30). Each candidate shows **Credited as**: every attribute that credits it, with its songs, the one being linked in bold first ("**Singer 128** · Lyricist 2"), since two people with one name may have different roles (product owner, 2026-12-30); the catalog candidates: the same comparison key first, then similar spellings (§11.2), each with its number of songs, years and three example songs; a Google search for the name, title and film.
- **Choices.** *Same as* a candidate (action accept), *a different person or album, new to the catalog* (action enter; created through the entity-creation step, §11.2, with kind or album type, and counted as confirmed), or *can't tell* (action unknown). The first two need evidence; *can't tell* does not.
- **Outcome.** A `name_link` row (append-only; a change supersedes it) holds the song, field, typed name and its key, the outcome and the person or album, with the decision. The catalog's credit values are not changed. The publish uses the link before any automatic step: the chosen entry (step `decision`), or the name as typed (step `unknown`). A decided name is no longer reported as *matched by name* or *not linked*.
- **Not here.** Two catalog entries for the same person are a person merge (M3, band 2); the reviewer picks the better-spelt one meanwhile. Applying labels to the catalog (§11.2, label reuse; slice 16) uses these links to resolve typed names.

## 12. Audit engine
Covers FR-44, FR-45 and FR-46.

**Cohorts.** Each provisionally accepted value, and each provisional merge or link, is assigned a cohort key: *field × agreeing-source combination × decade × segment*. Cohort IDs are stable, because each is a hash of its key.

**Audit population (spec FR-06).** Only values and merges of focus recordings are cohort members. A provisionally accepted value outside the focus set has no cohort and counts as unaudited, so the grader never treats it as passing (§13).

**Audit rounds.** An audit round is started by a command. For each cohort with unaudited members, it:
1. computes a **risk weight** for each member from the FR-44 factors: long-tail, credit field, variant distance, lowest tier, the cohort's past error rate, and the decade's baseline error rate (all 1.0 until the baseline exists). The multiplier for each factor is stored in `parameter_set`;
2. draws `min(P-07, cohort size)` members by **weighted sampling without replacement** (Efraimidis–Spirakis), using a random seed stored in `audit_round`, so the draw can be reproduced;
3. creates blind band-4 review items.

**Outcome.** A curator decision on an audit item is compared with the pipeline value:
- if it matches, the audit outcome is *correct*;
- if it differs, the outcome is *error*, and the decision supersedes the value.

**Threshold (FR-45).** When all items of a cohort in a round are done, the engine computes the error rate. If it exceeds P-06, one batch event:
- supersedes every member's value with a *proposed* copy;
- creates band 1 items (core fields) or band 5 items (others);
- triggers a re-grade.

**Reported errors.** A curator-raised correction (§11.6) to a provisionally accepted value is stored as a *reported error* on its cohort, and it starts an extra audit round for that cohort. Reported errors are listed in cohort health (§14). They are never mixed into the sampled error rate.

A cohort *passes* a round when its error rate is at or below P-06. The grader reads the latest pass or fail state.

**Second review (FR-46)** uses the same sampling code with the decisions table as its population. It is disabled while there is one curator (§11.5).

## 13. Grader
Covers FR-41 (priority score), FR-50, FR-51 and FR-52. Rewritten for the song unit (product owner, 2026-12-23).

**Inputs.** The grader is a pure function of a song's current field values, its credited persons' confirmation state, the latest audit state of the cohorts involved and, for the priority score, the latest popularity row and audio link. Songs outside the focus set are graded by the same function; their provisionally accepted values have no cohort, so they become golden only through human verification. A person counts as **confirmed** when a curator decision has verified its canonical name in at least one script, or confirmed a merge into it.

**Bucket.** The function applies spec FR-50:
- an attribute is **settled** when its current value is verified (including absent) or provisionally accepted in a cohort whose latest round passed;
- title and lyrics are settled by either script form;
- a *not checkable* lyrics result never holds a song back; it is shown as *unchecked lyrics*;
- **text golden** when every text attribute (P-01) is settled, none is disputed or unknown, and every credited person is confirmed;
- **golden** when text golden and the audio link is verified (Increment 2);
- otherwise **not golden**.

**Reasons.** The output is the bucket plus `reasons`: each attribute that keeps the song from golden, with its status and cause, and each unconfirmed person.

**Priority score (FR-41).** For a song that is not golden:
- **readiness** = the mean, over the song's text attributes, of the weight of each attribute's state. Starting weights, to be tuned with P-12 (spec open question 8):

  | State | Weight |
  |---|---|
  | settled (verified, absent, or provisionally accepted in a passed cohort) | 1.0 |
  | names matched to curator-confirmed persons only | 0.75 |
  | names matched to pipeline-proposed persons | 0.5 |
  | present, unchecked | 0.25 |
  | missing, unknown or disputed | 0 |

  An attribute takes the highest weight that applies. A curated-list match is not a readiness state: it counts only in popularity (product owner, 2026-12-24). All nine attributes count equally (product owner, 2026-12-24, an experiment to revisit after some songs are reviewed).
- **popularity** = the larger of log10(total views) ÷ 7, capped at 1, and 0.5 for each curated list the song is on, capped at 1;
- **audio** = 1 if an audio recording is linked to the song, else 0 (0 for every song until the audio inventory exists; deferred to M4 or the end of Increment 1, spec open question 7);
- **score** = P-12 weights × (readiness, popularity, audio). Starting weights 0.5, 0.3, 0.2.

The score orders curator work only. It is stored with the grade row and its parameter set, and it never reaches the export's trust labels.

**When it runs.** Grading runs (product owner, 2026-12-30):
- incrementally, for the affected songs, after every decision, in its transaction;
- in full, nightly after the baseline answers are applied and before the publish (`verimu catalog grade`, in `verimu-publish.service`), and by hand after a stage that changes values (seed, categories, focus grow). Until 2026-12-30 the plan was a full run at the end of every pipeline run; those stages are run by hand and rarely.

Every change of bucket appends a row to `grade`. A song that leaves golden appends a row too.

**Score changes do not add grade rows** (product owner, 2026-12-28):
- a `grade` row is appended only when a song's bucket or reasons change; each row stores the score at that moment;
- the current score lives in a separate table, `song_priority`, which the grader rebuilds on every run and the ranked queue reads;
- so a views refresh, which moves the score of almost every song, adds no `grade` rows, and the grade history stays about trust only (FR-52);
- a past score between grade changes is not stored; it can be recomputed from the dated inputs and the stored parameter set (CLAUDE.md rule 10).

**Built in slice 9 (product owner, 2026-12-30; `slice-9-plan.md`).**
- `grade/rules.py` is the pure function; `grade/stage.py` loads every song's inputs in a few set queries and writes only what changed. Migration 0014: buckets `text_golden`, `golden`, `not_golden` (none: left out, not a song); `grade.score` and `grade.parameter_set_id`; `song_priority`, a derived table the application may rebuild; parameter set 4 (P-01 with all nine attributes, P-12, P-13, the readiness weights).
- An attribute takes its best form (title and lyrics have two). A lyrics form that failed a check holds the song back even when the other script is settled. *Missing* and *failed a check* weigh 0 in readiness.
- Reasons: `{"attributes": [{attribute, field, status, cause}], "people": [{person_id, role}]}`. Cause is one of unchecked, missing, unknown, disputed, not_audited, failed_check. Names are shown from the catalog, so a renamed person adds no grade row.
- **Confirmed person**: a curator decision verified the person's current name (a person created by a decision counts). Merges (M3) will count too. A person is confirmed once, by a decision about the person, not again for each song; baseline songs are not reviewed again. The person check (a list ordered by how many focus songs credit each person, showing the baseline citation as a starting point) was built in slice 10a (product owner, 2026-12-30; §11.2).
- **Mark absent** (FR-15, FR-43): on the item screen, every attribute but the title, worded with the attribute ("Mark absent: this song has no lyricist") so it never reads as dropping the song (product owner, 2026-12-30); `{"absent": true}`, verified, action `enter`, evidence needed (a justification is enough).
- **Published status**: a text-golden song is published as `text_golden` and shown as *Verified*; other reviewed songs stay *reviewed* (product owner, 2026-12-30).
- The song page shows the bucket, the reasons and the score; the home page shows text golden and not golden for the focus set and the whole catalog, popular and long-tail side by side (rule 9).
- On the server on 2026-12-30 every value is *proposed* and no person is confirmed, so every song starts not golden. Applying the baseline labels to the catalog (FR-60, §11.2) follows in slice 16: it settles most attributes of the baseline songs, which then wait only for their names' links and the person check.

**Consumers (FR-52).** The export and the report get values only through a view that applies the FR-52 label rule. A value is labelled verified only if its status is verified, or provisionally accepted in a passed cohort. Unknown values are exported as explicit `null` with `status = unknown`; absent values as `{"absent": true}` with `status = verified`.

## 14. Quality reporting
Covers FR-60 to FR-66 and AC-01 to AC-04, AC-10 and AC-12.

**Baseline workflow (FR-60, FR-61)**
1. `verimu catalog baseline draw` runs only when the frozen snapshot exists and the popularity signal is set (D-1). It draws a stratified random sample of P-10 records **from the focus set** (§14.2) with a stored seed: half popular and half long-tail, spread across decades in proportion to their size within each segment. The same seed gives the same sample.
   - Run as `verimu catalog baseline draw --seed N`, once: the initial sample is never redrawn.
   - Segments and decades come from the latest segment run. Each member stores its frozen source record and its draw-time segment.
   - Each member gets one `baseline` review item in band 3. The home page shows progress, such as "37 of 400 done".
2. The curator verifies each sampled record field by field, as one band-3 item per record (§11.2), with the source values in view. The truth labels are stored in `baseline_label`, separate from catalog values. They are never used for scoring weights or calibration (spec FR-60).
3. The **before** error rate compares the frozen snapshot's values with the labels.
4. The **after** error rate compares the cleaned catalog with the labels. A fresh sample of the same design is drawn later and verified the same way.
5. **When the segments change after the draw** (a list is added, §14.1): each baseline record keeps the segment it was drawn under (`baseline_member.segment`), so before and after compare like with like. The sample is not redrawn. The report states how many baseline records have changed segment since the draw. The fresh sample is drawn on the segments current at that time.

**Popularity segment.** Each recording has a `segment` attribute (popular or long-tail), computed from the popularity signal and P-08 as described below. It is recomputed only when the lists or P-08 change, or a new view-count snapshot is taken (the monthly refresh, §14.1), and each change is recorded as a run.

### 14.1 Popularity from view counts and curated lists (D-1)
There is no agreed single popularity metric. Two signals are combined (product owner and product manager, 2026-12-14; details and sign-off in [d1-popularity-proposal.md](d1-popularity-proposal.md)):
- **online view counts** of each song's video, with an absolute threshold of 1,000,000 views. Newer songs gathering more views is accepted;
- **curated lists**: how many nostalgia anthologies and radio programme lists a song appears on, cut per decade. They represent the decades before online video.

A song is **popular if either signal says so** (option 2). A missing signal never penalises a song: a song with no video can be popular by lists, and a song on no list can be popular by views.

**What "same song" means (product owner, 2026-12-14).** Popularity belongs to the song, not to one recording of it. An original, its remixes and covers, and its happy and sad or male and female versions are all the same song.
- **Same song:** the same title and the same lyrics. Composer, singers and release year are **not** considered: songs are often re-recorded or re-orchestrated later by a different composer.
- **Same title:** equal title comparison keys, or near-identical ones: token-sort similarity of at least **90** (product owner, 2026-12-15), so spelling variants such as *…Hasin Raat…* and *…Hasi Raat…* are one title. The lyrics must still match. Each title is compared with the titles sharing one of its two rarest words.
- **Same lyrics, with tolerance:** the lyrics comparison keys score at least **85** on token-set similarity (rapidfuzz), compared within one script (Roman with Roman, otherwise Devanagari with Devanagari). Token-set similarity also accepts lyrics wholly contained in the other's, such as a remix that uses only the chorus, or a source text missing a verse.
- **Songs without lyrics are never grouped:** a recording with no lyrics in either script stands alone. It keeps its own view and list signals.
- **Traditional texts** (for example *Hanuman Chalisa*, *Vande Mataram*) are one song each, however many tunes they were recorded to.
- **The original recording** of a song is its earliest recording by release year that is not a remix and not a compilation re-release. It carries the song's popularity into the focus set (spec FR-05); remixes keep their category and stay out of the focus set.
- **Calibration (trial catalog, 2026-12-14):** 3,997 recordings share a title with another (excluding the junk title "List of songs", 370 recordings, listed for cleanup); 785 of them have no lyrics. Of 2,036 same-title pairs with lyrics, 1,174 score under 70 (different songs), 685 score 85 or more (same song), and 177 fall between 70 and 85. The trial lists those 177 pairs so the threshold can be checked.
- **Popularity only:** this grouping is used to compute popularity. It merges nothing and creates no review items; proper work detection with review remains in M2 (spec FR-24).

**0. View counts.**
- **Source:** the YouTube video linked in the source database's `video_url` (81 % of songs, 55,090 distinct videos). Counts come from the YouTube Data API.
- **Snapshot:** the counts are ingested by a `video_views` adapter as one dated source snapshot, frozen like the others. The registry note is **popularity only**.
- **Threshold:** a song is popular by views when its recordings have at least 1,000,000 views in total.
- **Several uploads and recordings:** a song's count is the sum over the uploads of all its recordings, including remixes and covers, fan or official: the linked videos. Uploads found by search are measured but count for no song in M1 (see *Other uploads* below).
- **Links to a different song are not credited** (product owner, 2026-12-15). Some linked videos are another song (the 2018 *Lag Ja Gale* links to "Kesariya Jugni"). A link counts only if the video title matches the song title (its first word, or half of its first four words), or the video's own name for the song appears in the song's lyrics or title: video titles often use a hook word ("Gerua" for *Rang De Tu Mohe Gerua*) or, for a title track, the film's name. The video's name for the song is the first part of its title that is not the film name or generic words such as "full video song".
- **Medleys** (and mashups and jukeboxes) are excluded: their views count toward none of their songs.
- **Shared videos:** a video linked to several recordings counts once if they are all the same song; otherwise (typically a full-album upload; 3,327 songs share a video) it counts for none.

**Other uploads, found by search (product owner, 2026-12-15).** Fan uploads count as much as official ones: for older songs most uploads are by fans. The source links one video per song, often not its most-watched, so other uploads are found with the YouTube search API.
- **Matching a found upload:** the song's title must appear in the video title nearly letter for letter (partial similarity at least 90; a video title shorter than the song title must match it whole), **and** the video title or description names the film or album, a singer or the composer, or the title has three or more words and no other song in the catalog has it. Search results are mostly other songs, so the looser checks used for the source's own links do not apply. Medleys, mashups and jukeboxes (in either script) never count. Each video counts once per song.
- **Cost:** a search costs 100 quota units and the free quota is 10,000 units a day, so about 95 songs a day.
- **Sample first:** 500 songs from before 1990 that the linked videos do not make popular, drawn with a recorded seed in proportion to each decade (1930s 14, 1940s 81, 1950s 126, 1960s 87, 1970s 91, 1980s 101). They are searched about 95 a day, cycling through the decades. The trial reports, per decade, how many now reach 1,000,000 views. If enough do, the product owner applies for a larger quota to search every pre-1990 song; that application includes YouTube's compliance review, which will ask how long view counts are stored (the API terms allow 30 days without refresh).
- **Commands:** `verimu catalog views sample`, `verimu catalog views search --limit 95` (once a day; stops cleanly when the quota is used up), `verimu catalog segment --trial`.
- **M1 rule (product owner, 2026-12-20; d1-popularity-proposal.md §6a, option 1):** searched uploads count for no song's segment (`segment-2`). They are kept for the sample's bias measurement and the curator upload checks. The sample is extended to 300 songs per decade, 1950s to 2010s, with `views sample --extend --seed <n>`; the rate per decade is disclosed in the quality report.

**Keeping the results (product owner, 2026-12-15).** Popularity is meant for production use beyond this increment.
- The raw data are source snapshots (`youtube_views`, `youtube_search`): append-only and dated.
- The answer is a `popularity` table written by the `segment` step, one row per recording per run, which goes into the catalog export and a public view.
- The counts are refreshed monthly through the cheap count call; searches are not repeated.
- Snapshots taken on the trial catalog are exported, keyed by source song key, and imported on the catalog server (plan-m1.md WP8 and WP10).

**Curator upload-count checks (product owner, 2026-12-15).** Curators check the automated count for songs from the 1950s to the 1980s, where it is least reliable.
- `verimu catalog views checks --count 100` creates band 5 items (FR-48, "all other queue items") for searched sample songs, spread evenly over the four decades. Each shows the uploads the pipeline counted, with links, and a YouTube search link.
- The curator searches YouTube for the song and chooses: **the count is about right**, **enter the count I found** (total views and the links of the uploads counted), or **cannot tell**. The first two need evidence, as every decision does; "cannot tell" needs none. Results are stored in `view_check` (append-only) with the decision.
- **The metric:** the share of checked songs where the pipeline and the curator agree on popular / not popular (1,000,000 views), overall and per decade, and the median ratio of the curator's count to the pipeline's. It is shown on the curator app's home page and in the trial report, and tells whether the automated count can be trusted for these decades.
- **Curator time:** about 5 minutes a check, so 100 checks take about 8 hours: two weeks of the 4-hour weekly budget. They wait behind bands 1 to 4.

**1. Choose the lists.** The product owner has chosen two kinds of list, because they reflect what the target users grew up with (mainly 1980s–2000s songs, plus the 1950s–70s classics heard at home and on radio):
- **nostalgia anthologies:** the song sets preloaded on retro music players, and box sets aimed at this age group;
- **radio programme lists:** the songs played on long-running film-song and classic-song radio programmes.

Other kinds of list (award nominations, books and magazine features, streaming playlists) are not used.

Rules for the set of lists:
- Use several lists of each kind, so no single editor or programme dominates. The aim is at least five lists in total, with every decade before 1990 covered by at least two lists; from 1990, view counts carry most of the signal.
- **A list is one editorial selection**: one radio programme, or one compilation series. It is not one organisation. Before 1990 the market had effectively one record label (Saregama/HMV) and one national broadcaster (Vividh Bharati), with Radio Ceylon as a smaller, well-respected second broadcaster. Counting by organisation would leave about three lists for those decades. Separate programmes and compilation series made their own selections, and a song that appears across many of them is what popularity meant for listeners of that era.
- **A reissue is the same list.** A box set repackaged as a player's song set, or a programme playlist republished elsewhere, counts once.
- **Radio Ceylon** programmes count as their own lists. Their playlists are small, so few songs appear on them, but each appearance is a strong signal. Counts are not weighted, so a song's score stays a plain number of lists.
- **Binaca/Cibaca Geetmala** counts as one radio programme list, whichever broadcaster carried it. Its year-end countdowns are close to chart history, but they are included because the reason for excluding charts (coverage thins after the early 1990s) is handled by requiring other lists for later decades.
- **From 1990 on**, the market had several labels, so anthologies for the 1990s and 2000s must come from at least two labels.
- Each kind of list has its own slant: anthologies favour the best-known hits of each era, and radio lists favour what was broadcast most. The report shows each song's count from each kind separately as well as the total.
- The product owner approves the final set of lists.

**Lists for day 1 (product owner, 2026-12-17; changed 2026-12-22 and 2026-12-23).** Two radio lists in use: *Purani Filmon Ka Sangeet* and Binaca Geetmala. *Chhaya Geet* is deferred until list matching works on titles alone (product owner, 2026-12-23). *Bhoole Bisre Geet* was dropped on 2026-12-22: only 3 episode pages were found, below the 20-episode rule (d1-popularity-proposal.md §5).
- *Chhaya Geet* (Vividh Bharati), built from episode pages. Its entries give the title only, with no film, so most match as ambiguous or weak; whether it stays is decided at the trial cut;
- *Purani Filmon Ka Sangeet* (Radio Ceylon), built from track logs;
- **Binaca Geetmala** year-end countdowns, 1954–1980, from the Sunil's Lists compilation (sunilslists.com). That compilation follows Ameen Sayani's *Geetmala Ki Chhaon Mein* series for Saregama, and its author left out a few countdown songs. It counts as the Geetmala list, not as an extra one. A song that charted in two years counts once. Only title, film and year are used; its credits are never evidence. Like every list, a Binaca match may raise a song's place in the curator's queue, as an instrument to promote the song; it never changes a value's status (product owner, 2026-12-23). Gaps are never filled from hindigeetmala.net, the origin of the source database.

**Set aside until access is gained:** Carvaan and the Saregama/HMV series (one parent company; the product manager is negotiating access), the 1990s–2000s label compilations and the FM retro programmes.

**Relaxed for day 1, and disclosed:** there are three lists, not five, all of the radio kind, and the 1980s have only *Chhaya Geet* (plus Geetmala for 1980). Songs that were popular but are on no list, or on only one, stay long-tail unless their views make them popular.

**Collecting a list.** `verimu catalog lists collect <list> --out <folder>` reads the list's public pages, one at a time, and writes a new dated folder: the raw pages, `list.csv` in the template format, and `manifest.json` (URLs, times, SHA-256s, collector version, pages that could not be fetched, counts). It writes nothing to the catalog. `--rebuild-from <folder>` rebuilds from an earlier collection's raw pages without the network, after checking them against its manifest. An entry it cannot read is reported and left out. Collections hold third-party data and are kept out of the repository: on the catalog server they live under `/var/lib/verimu/lists/<list>/`, one folder per list so a list's other sources sit beside it, and go into the nightly second copy (§16) (product owner, 2026-12-22). Built so far:
- `binaca` (2026-12-22): the one Sunil's Lists page.
- `pfks` (2026-12-23): every archive.org upload whose text names *Purani Filmon Ka Sangeet*; from each day's track log, the tracks of the programme's own part only, one row per play, with the episode date (from the upload's name, else its metadata) and the upload's link. Only the roman title, film, year, singers and composer are kept. An instrumental filler or a track in another form is left out and listed. The collection report says whether the 20-episode rule is met.

**Adding lists later.** The popular list does not need to be complete on day 1. When a new list is ingested:
- the segment step reruns as a new run, and songs now on two or more lists become popular. Songs only ever gain popularity from a new list;
- the focus set gets a new version that adds the newly popular originals (§14.2);
- the next pipeline run creates review items for the new focus members;
- the baseline sample is not redrawn (§14, baseline workflow step 5).

**2. Snapshot the lists.** Each list is ingested as a source snapshot (§4), with publisher, date and entries (title, film or album, year where given). Prefer lists that give both title and film, since matching is much more reliable. In the source registry (§4) each list has the usage note **popularity only**:
- list entries are never candidates for any field value;
- lists never count toward *agree*;
- this keeps the popularity signal separate from the sources used for grading, as the spec requires.

**List files (slice 6a).** Lists are collected in `config/popularity_list_template.csv` (UTF-8 CSV; product owner, 2026-12-17) and loaded with `verimu catalog ingest lists <file>`.
- Columns: `list`, `entry_no`, `title`, `film`, `year`; optional `singers`, `music_director`, `rank`, `episode_date`, `source_url`. `singers` and `music_director` may hold several names separated by semicolons.
- `list` names a registered list: `Bhoole Bisre Geet` is the source `list_bhoole_bisre_geet`. The four day-1 lists of 2026-12-17 are registered by migration 0008; `list_bhoole_bisre_geet` stays registered but receives no file after it was dropped (2026-12-22). A later list is added with `verimu catalog source add`, with usage notes starting "Popularity only".
- `list` plus `entry_no` identify an entry. A repeated pair, a missing or unknown column, or an unregistered list refuses the whole file.
- Other bad rows (no title or film, a year that is not a year) are kept in the snapshot with their problems, reported, and never matched.
- A file holds the whole of each list it names: the latest snapshot of a list replaces the earlier ones. An unchanged list gets no new snapshot.

**3. Match list entries to recordings.** In M1, before the §7 scorer exists, a **simple matcher** is used (G-4): title key plus film key (§6), with year as a tie-breaker. From M2 the same blocking and scoring as external linking (§7) replace it. Matches at or above P-05 are applied automatically and stored in `popularity_match`. P-05 is the merge threshold, reused here for now; if the list trial cut shows it is too strict or too loose for list entries, list matching gets its own parameter. Ambiguous entries become `link_external` review items in band 5, created only after the focus draw and only where a candidate is a focus recording (FR-06). Until then they count for no song (product owner, 2026-12-17). Entries that match nothing are listed in the report and otherwise ignored. **Changed 2026-12-24 (product owner), not built yet:** ambiguous, weak and unmatched entries become list-entry items (spec FR-49): band 5, one per distinct list, title and film, with no focus filter, ordered and resolved as FR-49 says. *Not in the catalog* outcomes feed a catalog-gap report for the product manager. The matcher is improved before the items are created.
- **Rules (slice 6a, `verimu catalog lists match`):** a candidate shares the film (token-set similarity of the film and album keys at least 90) and the title (title keys at least 90). Its score is the lower of the two, from 0 to 1.
- An entry is **matched** when every candidate scoring at least P-05 is in one song, or when the entry's year picks out one such song. The stored recording is the best scoring, then same year, then the original.
- It is **ambiguous** when strong candidates lie in several songs, **weak** when no candidate reaches P-05, and **unmatched** when there is none. Weak entries are listed with the ambiguous ones.
- An entry counts once per song: a remix and its original on one list give that list once.
- **List rules (slice 8b, `list-matcher-2`; product owner, 2026-12-24).** The exact rule above runs first, unchanged, so no match it makes is lost or moved. Only for an entry it does not match, the list rules run, at **P-15** (0.90) instead of P-05:
  - the entry title is cleaned: bracketed notes ("(F)", "(2)", "[sad version]") and ellipses are dropped; for the old-style *Purani Filmon Ka Sangeet* text, "mai.n" becomes "main" and a final "-ay" becomes "-e" ("meray" = "mere");
  - trailing version words (female, male, solo, duet, sad, part N, remix, ...) are dropped from both titles;
  - the title score is the best of the whole-title similarity, the shorter title against as many opening words of the longer, and the entry against the opening words of the lyrics. Token-set similarity is not used here, so a short catalog title inside a long entry title is no match by itself;
  - a film also matches an album whose key, with the spaces removed, is at least 92 similar ("Chit Chor" = "Chitchor");
  - ties are broken by year, then by the entry's singers or music directors against the recording's;
  - if the songs left are **versions of one song** on one film (every title the other's opening or inside it: male and female, part 1 and 2, solo and duet), the entry counts for each of them, one `popularity_match` row per recording. The catalog keeps such versions as separate songs until record merges (M3).
  - When neither rule matches, the more telling outcome is kept (ambiguous, then weak, then unmatched).
- **Effect on the real lists (dry run, 2026-12-24),** distinct entries: Binaca 393 → 622 of 717 matched (87 %); *Purani Filmon Ka Sangeet* 761 → 2,552 of about 3,791 (67 %). A spot check of 50 new matches found no wrong match. About 1,330 entries are left for list-entry review (spec FR-49).
- **Spelling rule (slice 11a, `list-matcher-3`; product owner, 2027-01-01).** The exact rule and the list rules run first, unchanged. Only for an entry they leave *weak* or *unmatched* does the spelling rule run. An entry they find in two songs stays *ambiguous*, for the curator.
  - **A spelling fold,** used only to compare list entries and never stored or shown: every vowel is one letter, d and r are one (ड़ is written either way), a glide y and a final nasal n are dropped, and the spaces go. So "pehla" = "pahla", "tujh ko" = "tujhko", "nahin" = "nahi", "huyi" = "hui".
  - **Films** by every name the entry gives ("Rang Raliyan aka Pathan", "Gaaon Ki Gori/Village Girl"). A film also matches an album whose folded name is at least 92 similar ("Shaahjahaan" = "Shahjehan"). A folded name under four letters must be equal ("CID" = "C. I. D.").
  - **Titles** are folded, and also tried without leading calls ("o", "aa", "la", "ai", ...). The score is the best of the whole folded title, the opening letters of the longer one (at least ten letters, and two words in the catalog title), and the opening words of the lyrics.
  - At **P-15** the list rules' decision applies: one song matches; year, credits or a version family decide between songs; otherwise the entry is ambiguous. The rules are named `spelling`, `spelling_credits` and `spelling_family`.
  - **Candidates from 75:** a song on the film whose folded title is 75 to 90 similar is a candidate. It is never matched automatically: the entry stays *weak*, and the curator sees the candidate.
  - **Measured before stored:** `verimu catalog lists match --dry-run` writes nothing, not even a run. It reports what would be stored, a sample of 50 new distinct entries (seed 11) and the 20 with the lowest scores.
- **Effect of the spelling rule (dry run, 2027-01-01):** 509 more distinct entries matched (2,134 plays): Binaca 39 plays, *Purani Filmon Ka Sangeet* 2,095. The 50 sampled matches and the 20 lowest-scored were checked; none was wrong. Left for list-entry review: 825 distinct entries (Binaca 58, *Purani Filmon Ka Sangeet* 767): 10 ambiguous, 386 weak with a candidate, 429 with none.

**4. List score.** A recording's list score is the number of distinct lists it appears on.

**5. Cut.**
- **By lists (product owner, 2026-12-17):** a song on **two or more** lists is popular by lists (option A of [d1-popularity-proposal.md](d1-popularity-proposal.md) §6). The cut does not depend on the decade or the release year; decades are still used for reporting and for the focus and baseline strata.
- **By views:** at least 1,000,000 views.
- **Combined:** a song is popular if popular by views or by lists (a song is on a list if any of its recordings is); otherwise long-tail. Every recording of a popular song is popular; only the original enters the focus set.
- **Ranking within the popular segment,** where one is needed (FR-05): popular by both signals first, then by list score, then by views.
- **Single-list songs:** a song on exactly one list is not popular by lists, but it is kept on a **single-list watch list**: the song, the list, and the entry as the list gives it (title, film, year and any other attributes, such as singers or rank). Every segment run writes the watch list, and the report shows its size per decade and per list. When a new list is added, the songs it confirms move to popular by the normal rule. The watch list is popularity data only: its attributes are never evidence for catalog values.

**6. Disclose.** The report names the lists and the view snapshot used, and shows per decade how many recordings each list matched and how many each signal made popular. It states the known biases:
- view counts favour recent songs, which were promoted online, and count every viewer, not only the target listeners;
- curated lists favour famous singers and composers;
- **decades come from uncleaned data (G-8):** the popularity cut and the baseline strata use release years from the frozen snapshot, which may be wrong for some records. This is accepted, because the cut must be made before cleanup;
- **day 1 lists are thin** (three radio lists from 2026-12-22, one for the 1980s, and that one names no films): popular songs on fewer than two lists are missed unless their views make them popular. The report shows the single-list watch list beside the segment figures.

**Effect on parameters.** P-08 is "popular if at least 1,000,000 views, or on at least two curated lists" (product owner, 2026-12-17). The popular share is not fixed per decade: newer decades may have a large share from views, and decades with few lists a small one. The list trial cut still runs, to report these shares before the segments are used.

**Effort.** Collecting the lists is a one-off task of a few hours, which needs no curator time. Ambiguous matches cost curator time in band 5, so lists without film names should be avoided.

### 14.2 Focus set (spec FR-05, FR-06)
The focus set is drawn by `verimu catalog focus draw --seed N --approval "..."`, after the popularity segments exist (§14.1) and before the baseline draw.
- `--approval` records the product owner's approval of the list trial cut, which releases the segments. It is stored in the version's rules.
- The draw uses the latest segment run, named in the rules, so the set can be rebuilt from it (AC-13). Version 1 is never redrawn.
- `verimu catalog focus grow --reason "..."` makes the next version (step 5). It does nothing when no new popular original exists.
- **In M1 (slice 6b)**, a candidate is the original of its song (§14.1, "same song"), unless it is a remix recording. The original is the earliest recording that is neither a remix nor on a compilation album; a song found only on a compilation keeps that recording as its candidate.

1. **Candidates: originals only.**
   - Remix recordings are excluded: those the source tags with a remix category.
   - Compilation re-releases are excluded. A recording counts as one when its album looks like a compilation (it spans more than two release years or more than four music-director sets, or the album name has compilation words such as *hits*, *best of* or *collection*) **and** another recording in the collection shares its title key and singer keys on a non-compilation album. The original stays a candidate.
   - Until M3, duplicates are found by comparison keys only. Confirmed merges from M3 refine this for later versions of the focus set.
2. **Popular recordings.** Every candidate in the popular segment (P-08) is included.
3. **Long-tail draw.** The rest of P-11 is a random draw of long-tail candidates, stratified by decade in proportion to the collection, using a seed stored on the `focus_set` row. Recordings with no release year form their own stratum.
4. **Record.** The rules, the parameter set, the seed and every member are stored. Rebuilding with the same snapshot, segments and seed gives the same set (spec AC-13).
5. **Growth.** A new version is a superset of the previous one, with its reason. Members are never removed in this increment (spec FR-06), except records a curator decided are not songs (spec FR-16; product owner, 2026-12-25), which also never enter a version; the run report gives `removed_not_songs`.

**Expected size.** View counts alone make 8,702 songs popular (trial, 2026-12-15), before any list is added. The popular originals may therefore come close to P-11 or exceed it, leaving little room for the long-tail draw. If popular candidates alone exceed P-11, the draw stops and the product owner decides: raise P-11, or keep the highest-ranked ones (spec FR-05; ranking in §14.1 step 5).

**In the report.** Error rates, calibration and audit health describe the focus set and say so. Record counts and grade shares are shown for the focus set and for the whole collection side by side.

**Report build.**
- `verimu catalog report` builds the report from SQL views into dated Markdown and HTML files.
- The template has **no slot for an unsplit figure**: every metric macro takes a segment argument and renders popular and long-tail side by side, with any overall figure placed next to them. This enforces AC-10 structurally.

**Report contents**
- Per-field before and after error rates, with Wilson intervals.
- Grade counts and shares.
- Review time per correction (median and p90) by item kind.
- Assertion-based verifications: count and share.
- Calibration table.
- Decade table: song count and golden share, 1950s onward.
- Cohort health: audited, returned, awaiting.
- Single-reviewer share.
- Capacity: hours used against budget, backlog per band, projected weeks.
- Unlinked audio and missing core fields.
- **Disclosures:** one-curator mode, the baseline and cleanup having the same reviewer (spec FR-60), and baseline labels made with the source values in view (§11.2).

## 15. Export
Covers FR-53 and AC-11.

`verimu catalog export` writes a directory `exports/<export_id>/` containing:
- **`manifest.json`**: export ID, schema version, run ID, last decision ID included, `parameter_set` ID, snapshot IDs, code SHA and record counts;
- **JSON Lines files**: `recordings.jsonl`, `persons.jsonl`, `albums.jsonl`, `works.jsonl`;
- **JSON Schema files** for each.

The export covers the whole collection (spec FR-04). Each recording carries `in_focus`, its bucket (golden, text golden or not golden) and reasons, and the manifest names the focus-set version. Absent values are exported as `{"absent": true}` with `status = verified`, never as `null`.

**Promotion to Increment 2 (product owner, 2026-12-23).** Text-golden songs are what Increment 2 matches audio against. Increment 2 reads them only from a versioned export, never from the catalog tables. Each export lists the text-golden songs at that moment; a song that has left golden since the previous export is listed as withdrawn. Each Increment 2 evaluation names the export it used. A link Increment 2 proposes between audio and a song is checked against the song's text; it is never evidence for that text (§9.4). Each field carries:
- value;
- status and its FR-52 label;
- confidence;
- method and version;
- timestamp;
- sources, as snapshot references;
- the single-reviewer and assertion flags where they apply.

Rebuilding an export from the same IDs gives byte-identical output (sorted keys, stable ordering). A test checks this.

**Published schema (music player, product owner 2026-12-26).** Separate from the export: the
`published` schema in the catalog database holds the reviewed songs for the music player,
rebuilt nightly by `verimu catalog publish`. It is a projection, not history (only its change
log is append-only), and never feeds the catalog. Design: `intent/music-player/plan.md` §5.

## 16. Reproducibility and operations
Covers NFR-01 to NFR-04.

**Reproducibility (NFR-03).** A pipeline run is fully determined by:
- its snapshot IDs;
- its `parameter_set`;
- the code git SHA;
- its model versions, with model outputs cached by input hash;
- the human decisions up to a given decision ID.

All random choices use stored seeds, and all iteration orders are sorted. The command `verimu catalog replay <run_id>` reruns a stage into a scratch schema and compares the result.

**Auditability (NFR-01).** The command `verimu catalog history <entity> <field>`, and the same view in the app, prints the supersedes chain with sources, methods, decisions, evidence and times.

**Operations**
- A nightly `pg_dump` of the catalog DB, kept for 30 days, plus a weekly off-server copy.
  - **Changed (product owner, 2026-12-20):** the second copy goes to an external USB disk on the catalog server (`/mnt/bluesea`, ext4), every night, kept 365 days. It survives a failed internal disk, but not a fault that hits the whole server (power surge, theft, a deletion on the server). A copy on another machine or in the cloud can be added later. The list collections (`/var/lib/verimu/lists`, §14.1) go into the same nightly copy, under `files/`, and nothing there is deleted (product owner, 2026-12-22).
  - The backup refuses to copy, and fails, when the disk is not mounted: an unplugged disk leaves an empty folder on the server's own disk.
- The content-addressed audio store is backed up once after each inventory.
- Secrets are kept in an environment file readable only by the service user.
- Source credentials are read-only and separate from catalog credentials.
- **Delivered in slice 7a** (`deploy/`): a systemd unit for the curator app; a backup service and nightly timer; `backup.sh`, which checks each dump is readable and fails when the weekly off-server target is missing; `restore-check.sh`, which restores the newest dump into a scratch database and compares row counts; the `vc` wrapper, which loads the environment file inside the shell so no secret appears on a command line; and `RUNBOOK.md`.
- Client tools on the server must match its PostgreSQL version: a newer `pg_restore` cannot restore into an older server.

**Release gate (NFR-06).** Nothing in Increment 1 is built for it. A release checklist item points to `permissions-tracker.xlsx`.

## 17. Testing strategy

**Kinds of test**
- **Unit tests:** script detection, normalization, comparison keys (the curated variant list), classification rules, grading rules (a table of cases taken from spec FR-50), band assignment, time capping.
- **Property tests** (Hypothesis):
  - history tables reject UPDATE and DELETE;
  - every random sequence of decisions and reruns leaves human decisions unchanged;
  - grade is a deterministic function of its inputs.
- **Pipeline fixture tests:** a small synthetic source database, lyrics folders and audio clips (generated tones plus a few clips of synthesized speech), covering duplicates, versions, conflicts, unknown-lineage agreement and circular audio links.
- **Database tests:** run against a real PostgreSQL in a container.

**Acceptance checks**

| AC | Automated check |
|---|---|
| AC-01, AC-02 | The report builder fails if any core field lacks a before or after figure for either segment, once the baseline is complete. |
| AC-03 | The report contains grade counts and review time p50/p90 that match direct SQL. |
| AC-04 | The calibration table is computed; a test fails when an eligible band (≥ 30 labels) is below its lower bound. This is surfaced as a report warning, not a build break. |
| AC-05 | An SQL query: values whose history contains a conflict classification and whose current status is provisionally accepted or verified without a `decision_id` in the chain. The expected count is zero. |
| AC-06 | Export validation: every field has a snapshot reference, method and version, timestamp, confidence and status. |
| AC-07 | A seeded-error cohort fixture: the audit round returns it to proposed, and the affected grades drop. |
| AC-08 | Export validation: no verified label without evidence, and unknowns are explicit. |
| AC-09 | An SQL query: no person `merge_event` without a `decision_id`. A rerun test checks human decisions are unchanged. |
| AC-10 | A template test: rendering any metric without a segment raises an error. A decade table is present. |
| AC-11 | Load the export with a separate reader against the JSON Schemas, and check record and field counts against the database. |
| AC-12 | Weekly capacity totals equal the sum of logged `seconds_spent`. A queue test checks band order. |
| AC-13 | Rebuilding the focus set from its stored rules, snapshot, segments and seed gives the same members. An SQL query finds no pipeline-created review item that affects only recordings outside the focus set. The export's record count equals the collection's. |

## 18. Delivery milestones
The milestones are ordered so the curator, the scarcest resource, can start useful work early.

| Milestone | Delivers | Curator can |
|---|---|---|
| **M1 Foundations** | Catalog DB schema with append-only guards. Source registry. Source survey and mapping. `pg_source`, `lyrics_files` and `popularity_lists` adapters. Frozen snapshot. Comparison keys (§6 steps 1–5). Seed values (§5.6). Curator app skeleton: login, item screen, evidence form, time logging, song page and search (§11.6). Popularity matching, focus set draw (§14.2) and baseline draw (once D-1 is decided). | Start the baseline sample (band 3). Flag and correct values on the song page. |
| **M2 Normalize and reconcile** | Transliteration proposals. MusicBrainz and Wikidata adapters with external linking. Reconciler and routing. Scorer v1. Queue bands 1 and 5. | Resolve core conflicts (band 1). |
| **M3 Entity resolution** | Duplicate detection, person and group merges, version detection, merge undo, alias feedback (FR-47). | Confirm person merges (band 2). |
| **M4 Audio** | Audio inventory and content store, fingerprints, vocal separation and ASR on the audio worker (§9.6), audio linking with the circularity guard, lyrics checks (FR-32, FR-33, FR-36). | Review audio links and lyrics failures (band 5). |
| **M5 Audit, grade, report, export** | Cohorts and audit rounds, grader, quality report, export, replay, calibration (once labels exist). | Do audit samples (band 4). |

**Release points** (product owner, 2026-12-28):
- When M1.5 is complete (designed, built, tested and ready to deploy), its commit on `main` is tagged. That tag is the cut-off shown to executives; they may take the code as it stands.
- M1.5 is the *curation loop complete* point, an internal pilot. It is not customer-ready: that is the Increment 1 release (M2, M3 and M5, the export and quality report, and the Release gate, NFR-06).
- From then on each iteration is built on its own branch and merged back to `main` only when it has a tangible deliverable.

**Overlap.** M2 work can start alongside M1, because the baseline is measured against the frozen snapshot (spec FR-48, band 3). The grader can show provisional results from M2 onward, but golden needs audits (M5) or human verification.

## 19. Traceability

| Spec item | Design section |
|---|---|
| FR-01, FR-02, FR-03 | §4, §7.3 |
| FR-04, FR-05, FR-06 | §2 (point 7), §11.1 (focus filter), §12 (audit population), §14.2, §15 |
| FR-10 to FR-15 | §5 |
| FR-20, FR-21 | §6 |
| FR-22, FR-23, FR-24 | §7 |
| FR-30, FR-31 | §8 |
| FR-32, FR-33, FR-36 | §9 |
| FR-34, FR-35 | §10 |
| FR-40 to FR-43 | §11, including §11.6 (curator-raised items) |
| FR-44, FR-45, FR-46 | §12, §11.5 |
| FR-47 | §8 (step 5), §6 (aliases) |
| FR-48 | §11.1 |
| FR-50 to FR-52 | §13 |
| FR-53 | §15 |
| FR-60 to FR-66 | §14, §10, §11.1 |
| NFR-01, NFR-02, NFR-03 | §5.2, §5.3, §16 |
| NFR-04 | §11.4 |
| NFR-05 | §11.2 |
| NFR-06 | §16 |
| AC-01 to AC-13 | §17 |
| P-01 to P-11, curator budget | `parameter_set` (§5.4) |

## 20. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| Wrong external links create false agreement | Wrong values reach *provisionally accepted* | Links need P-05 or a curator, are audited like merges, and give album-level evidence only for single-composer films (§7.3). |
| MusicBrainz and Wikidata share lineage | Agreement is counted twice | Independence is decided per statement from Wikidata references (§7.3). |
| ASR on sung Hindi with orchestration is weak | Few audio links and few audio lyrics checks | An early 20-song benchmark (§9.6), vocal separation, windowed overlap scoring, and a *not checkable* outcome that never holds a song back from golden. Results are reported as coverage. |
| Audio filenames and tags are poor | Many audio files stay unlinked | Transcript evidence can still propose links for review. Unlinked audio is reported, not forced. |
| Thin external coverage of long-tail songs | Long-tail stays single-source, and the golden share stays low | Expected and reported honestly (spec §13, Q1). Queue ordering prefers long-tail inside each band. |
| Curator capacity (4 h/week) | Long timeline | Curator-first milestones, one-screen items, batch alias decisions, projections in every report. |
| Source database changes during the increment | Snapshot drift | All reads go through snapshots, and "before" is fixed to the frozen snapshot. |

## 21. Decisions needed

| ID | Decision | Needed by | Proposal |
|---|---|---|---|
| D-1 | **Popularity signal** for P-08 (spec open question 2). Blocks the baseline draw. | M1 | Two signals (§14.1): **online view counts**, popular at 1,000,000 views or more summed over all uploads of a song, medleys excluded; and **curated lists**, popular on two or more lists. A song is popular if either signal says so (option 2). **Step 1, the method: signed off 2026-12-14. Step 2, signed off 2026-12-17:** four radio lists for day 1 (§14.1), more added as access is gained, and the two-list floor. Songs on one list are kept on a watch list. See [d1-popularity-proposal.md](d1-popularity-proposal.md). |
| D-2 | Confirm the stack and hosting (A-1 to A-3). | M1 | **Decided 2026-12-09:** as assumed. Python 3.12, a new PostgreSQL 16 catalog DB, and a browser-based curator app on one standalone Linux catalog server on the LAN. **Changed (product owner, 2026-12-20): PostgreSQL 19** for the catalog DB and all future uses. The catalog server (`verimu-catalog`, 10.0.0.179, Ubuntu 26.04 LTS) already runs PostgreSQL 19, and the full test suite passes on it. The source database stays on PostgreSQL 16; it is only read. |
| D-3 | Is a GPU available on the catalog server? | M4 | **Decided 2026-12-09:** no. Vocal separation and ASR run on a Mac Mini (M4 Pro, 24 GB, 16-core GPU) as the audio worker, with Apple-GPU runtimes (§9.6). Results are cached per file, so later additions are processed incrementally. |
| D-4 | Audio formats and total size (A-6). The count is known: about 3,000 files, which may grow (A-5). | M4 | Copy into the content-addressed store if size allows. Otherwise store hashes and read from the source in place. |
| D-5 | **Rule for audio links**, which the spec does not state explicitly. | M4 | Treat as a recording merge: provisionally accepted and audited at or above P-05, otherwise reviewed in band 5. The circularity guard (§9.4) applies. |
| D-6 | Lyrics files and database lyrics disagree. Which wins for display once a curator has not yet decided? | M2 | Neither: the field is disputed until reviewed, as FR-31 says. Listed here only so the volume can be watched. |
| D-7 | **Write-back to the source database.** Should curator corrections ever be written back to the original database, for other systems that still use it? | Before Increment 2 | No, for Increment 1. The catalog DB is the system of record, and the versioned export (§15) is the only output. A write-back, if needed later, can be built from the export without changing this design. |
| D-8 | **Scope: the collection holds about 70,000 songs, not 10,000.** Process all of them, or sample? | M1 | **Decided 2026-12-10:** process the whole collection and concentrate curator work on a focus set of about 10,000 recordings (spec FR-04 to FR-06, P-11; §14.2). |

## 22. Future enhancements
Recorded for later increments. These are not part of M1.

**E-2 Entity-creation workflow (product owner, 2026-12-18).** A separate workflow, planned as a slice after deployment, for creating new people (singers, actors, music directors, lyricists), albums and other catalog entities, with its own evidence and review. Baseline labels and list ingest never create entities.

**E-1 Formal, hardened login.** It replaces the simple LAN login of §11.4. It is needed before the app is reachable from beyond the LAN (VPN or internet), or when there are more reviewers than people who know each other. It covers:
- HTTPS everywhere: a reverse proxy (Caddy) with a certificate from an internal certificate authority, or a public certificate. This is the former G-10 resolution;
- server-side sessions that can be revoked, with an idle timeout and an absolute timeout;
- argon2id password hashing, a password policy, and a forced change at first login;
- rate limiting and temporary lockout after repeated failed logins;
- a per-form CSRF token in addition to the SameSite and Origin checks;
- a login audit trail: successful and failed logins, logouts and password changes;
- optional two-factor login, or single sign-on with an identity provider;
- a self-service password change, and an admin page for accounts.

