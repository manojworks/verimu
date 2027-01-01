# Verimu

Verimu builds a trusted catalog of Hindi songs from noisy metadata. Increment 1 (current) is the **golden catalog**: about 70,000 recordings are ingested, normalized, reconciled and graded **golden** or **not golden**, with full provenance. The unit is the song: its text attributes (Increment 1) and its audio (Increment 2) (product owner, 2026-12-23). One curator reviews a focus set of about 10,000 at 4 hours a week. Increment 2 (later) is audio ↔ record matching.

## Read first
- `intent/audio-metadata-reconciliation/intent.md`: why.
- `spec.md`: what (FR, NFR, AC and P IDs).
- `design.md`: how (§ numbers).
- `plan-m1.md`: the M1 work packages. **Current status: plan-m1.md §0.**
- `d1-popularity-proposal.md`: popularity (D-1). Both steps are signed off; day 1 has three lists (2026-12-22).

Requirement IDs in code, tests and commits refer to these files.

## Commands
- `uv sync`: install.
- `uv run ruff check`: lint (line length 100).
- `uv run pytest`: all tests. Database tests (`tests/catalog/db`, `tests/player/db`, `tests/player/browser`, marker `db`) start PostgreSQL 19 through testcontainers (another image: `VERIMU_TEST_PG_IMAGE`), so Docker must be running. Otherwise they are skipped, not failed. Browser tests (`tests/player/browser`, marker `browser`) also need Chromium once: `uv run playwright install chromium`.
- `uv run verimu catalog --help`: the CLI. One command per pipeline stage (`db upgrade`, `survey`, `ingest`, `snapshot freeze`, `seed`, `categories`, `grade`, `publish`, `views`, `lists`, `segment`, `focus`, `baseline draw`, `baseline apply`, `export trial`, `import trial`, `curator`, `names queue`, `people queue`, `songs queue`, `serve`).
- `uv run verimu player serve`: the music player, its API and web pages (`intent/music-player/plan.md`).
- `cd web/player && npm ci && npm run build`: build the player's web pages (Node 24) into `src/verimu/player/web/`. Commit the build with the source; CI fails if they differ. `npm start` serves the pages with live reload on :4200, using the API on :8770.
- CI (`.github/workflows/ci.yml`) runs ruff and pytest on every push.
- Deployment: `deploy/RUNBOOK.md` (server setup, ingest, cutover from the trial, draws).

## Code layout
- `src/verimu/catalog/` is the golden catalog package (design §3).
  - `model/`: tables and Alembic migrations.
  - `history/`: runs and snapshots.
  - `adapters/`, `normalize/`, `seed/`, `popularity/`, `registry/`.
  - `review/`: the curator web app (FastAPI, Jinja2, HTMX).
- `src/verimu/player/` is the music player API. It reads only the `published` schema, as `verimu_reader`. It also serves the built web pages (`web/`, generated).
- `web/player/` is the source of the player's web pages (Angular, plain CSS; plan §7.3).
- Later code bases are sibling packages under `src/verimu/`. They read the catalog only through its export or public views.
- Configuration comes from `.env` (see `.env.example`). Source column mapping is in `config/source_mapping.yaml`.

## Rules that must not be broken
1. **Append-only history.** History tables (design §5.2) are never updated or deleted. A change inserts a new row with `supersedes_id`. A new history table gets the append-only trigger and no UPDATE or DELETE grant for `verimu_app`. Migrations run as `verimu_owner`; the app runs as `verimu_app`.
2. **Sources are read-only.** Never write to the source database, the lyrics folders or the audio store. Curator corrections live only in the catalog DB (design §5.5).
3. **Provenance on every value.** Every field value carries its sources (snapshot references), method and version, timestamp, confidence and status (FR-10, AC-06).
4. **No silent guessing.** The pipeline proposes and flags. Only a human decision with evidence (a citation, or a curator assertion with a justification) sets *verified*. *Unknown* is a valid outcome and is never filled with a guess.
5. **A human decision is never overwritten by a pipeline run** (FR-47). Contradicting new data creates a review item.
6. **Independence is not assumed.** These are all one origin, never two corroborating sources:
   - the source DB and the lyrics files (lyrics files are master; the DB columns are a cross-check);
   - the source DB, lyrics files and audio tags (all unknown-lineage);
   - hindigeetmala.net and hindilyrics4u.com, which are one website. That site is an origin, never evidence.
7. **Popularity data is popularity only.** View counts, search results and curated lists are never field-value candidates and never count toward *agree*. A list match may raise a song's place in the curator's queue; it never changes a value's status and is never evidence (product owner, 2026-12-23).
8. **The focus set gates the queue.** Pipeline-created review items must affect at least one focus recording (FR-06). Curator-raised items may target any recording. List-entry items (FR-49) are the one exception, since an unmatched entry has no recording (product owner, 2026-12-24).
9. **Honest reporting.** No figure for the whole catalog appears without the popular and long-tail split beside it (AC-10).
10. **Reproducible.** Random draws use stored seeds. Iteration is sorted. Stages are idempotent: rerunning one on the same inputs creates nothing new.
11. **No secrets in the repo, memory or logs.** Credentials come from the environment only.
12. **Permissions** (`permissions-tracker.xlsx`) are assumed granted until the Release gate (NFR-06). Don't design around them.

## How we work
- Plan before building. The work goes in slices; each slice is one commit (or a few) containing the code, the tests, and updates to design.md and plan-m1.md.
- When a slice finishes, update the status table in plan-m1.md §0 in the same commit.
- Work is on `main` until M1.5 is complete. Then `main` is tagged, and each later iteration is built on its own branch and merged back when it has a tangible deliverable (product owner, 2026-12-28; design §18).
- A decision by the product owner is written into the relevant doc with its date, e.g. "(product owner, 2026-12-15)".
- Size any human step against the curator budget: 4 hours a week, one curator, second review suspended.
- Docs are written in plain, short sentences, with lists rather than long paragraphs.

## Review checklist
`/code-review` and human reviewers check every change against this list as well as for bugs:
- [ ] Rules 1–11 above hold. Check especially for new history tables, writes outside `history/` or the decision path, and any code that touches a source.
- [ ] A new migration is reversible or says why not. It keeps the grants and triggers, and is tested in `tests/catalog/db/test_schema_guards.py`.
- [ ] New pipeline values pass the AC-06 check: snapshot reference, method and version, timestamp, confidence and status.
- [ ] New stages record a `pipeline_run`, are idempotent, and have a rerun test.
- [ ] New review items set the right band (design §11.1) and respect the focus filter.
- [ ] Every curator action needs evidence, except *mark unknown*. Time is logged.
- [ ] Tests name the requirement they cover (FR, AC or design §). Database behavior is tested against a real PostgreSQL, not mocks.
- [ ] Docs changed in the same commit when behavior, parameters or decisions change.
- [ ] `ruff check` and `pytest` pass.
