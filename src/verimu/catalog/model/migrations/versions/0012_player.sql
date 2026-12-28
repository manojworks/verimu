-- The music player read API (intent/music-player/plan.md §6; slice P2, product owner
-- 2026-12-28). Not reversed, like every catalog migration.
--
-- verimu_reader is the player's role: SELECT on the published schema only, so the player
-- can never change the catalog. It is created once per cluster by a superuser
-- (deploy/sql/reader_role.sql) before this migration runs.

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'verimu_reader') THEN
        RAISE EXCEPTION 'Role verimu_reader does not exist. Create it first: '
                        'deploy/sql/reader_role.sql (deploy/RUNBOOK.md §6).';
    END IF;
END $$;

-- Search (plan §6.1): trigram similarity on comparison keys. pg_trgm is a trusted extension,
-- so the database owner may create it.
CREATE EXTENSION IF NOT EXISTS pg_trgm SCHEMA published;

-- The title's keys alone, so title matches rank first.
ALTER TABLE published.song_search ADD COLUMN title_keys text NOT NULL DEFAULT '';

CREATE INDEX song_search_keys_trgm ON published.song_search
    USING gin (keys published.gin_trgm_ops);
CREATE INDEX song_search_title_trgm ON published.song_search
    USING gin (title_keys published.gin_trgm_ops);
CREATE INDEX song_search_lyrics ON published.song_search USING gin (lyrics);
CREATE INDEX person_name_trgm ON published.person USING gin (name_key published.gin_trgm_ops);
CREATE INDEX film_name_trgm ON published.film USING gin (name_key published.gin_trgm_ops);
CREATE INDEX song_film ON published.song (film_id);
CREATE INDEX song_category_category ON published.song_category (category_id);

-- The catalog's value before a curator's correction, for the internal view's
-- "What the curator changed" (plan §7.1). Null unless the curator corrected the attribute.
ALTER TABLE published.song_attribute ADD COLUMN source_value jsonb;

-- Counts for the internal view's progress panel (plan §7.1; product owner, 2026-12-28).
-- One row, written by the sync. The player reads only the published schema, so the catalog's
-- counts come through here. Popular and long-tail come from the latest segment run.
CREATE TABLE published.summary (
    id                  smallint PRIMARY KEY CHECK (id = 1),
    catalog_songs       integer NOT NULL,
    catalog_popular     integer NOT NULL,
    catalog_long_tail   integer NOT NULL,
    reviewed            integer NOT NULL,
    reviewed_popular    integer NOT NULL,
    reviewed_long_tail  integer NOT NULL,
    run_id              bigint  NOT NULL REFERENCES catalog.pipeline_run (id),
    updated_at          timestamptz NOT NULL DEFAULT now()
);

GRANT SELECT, INSERT, UPDATE ON published.summary TO verimu_app;

GRANT USAGE ON SCHEMA published TO verimu_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA published TO verimu_reader;
