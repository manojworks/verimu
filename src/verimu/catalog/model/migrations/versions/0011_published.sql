-- The published schema for the music player (intent/music-player/plan.md §5.1; slice P1,
-- product owner 2026-12-26). The reviewed songs, rebuilt from the catalog by
-- `verimu catalog publish`.
--
-- Every table but song_change is a projection, not history: the sync updates and deletes its
-- rows (CLAUDE.md rule 1 covers the catalog's history tables, which the sync never changes).
-- People, films and categories are never deleted, so their published ids stay valid.
-- song_change is history: append-only, no UPDATE or DELETE.
-- Not reversed, like every catalog migration.

CREATE SCHEMA published;
GRANT USAGE ON SCHEMA published TO verimu_app;

CREATE TABLE published.film (
    id                bigserial PRIMARY KEY,
    catalog_album_id  bigint UNIQUE REFERENCES catalog.album (id),
    name_key          text    NOT NULL,
    name_en           text,
    name_dn           text,
    album_type        text,
    linked            boolean NOT NULL,
    CHECK (linked = (catalog_album_id IS NOT NULL)),
    CHECK (name_en IS NOT NULL OR name_dn IS NOT NULL)
);
CREATE UNIQUE INDEX film_unlinked_name ON published.film (name_key)
    WHERE catalog_album_id IS NULL;

CREATE TABLE published.person (
    id                 bigserial PRIMARY KEY,
    catalog_person_id  bigint UNIQUE REFERENCES catalog.person (id),
    name_key           text    NOT NULL,
    name_en            text,
    name_dn            text,
    linked             boolean NOT NULL,
    CHECK (linked = (catalog_person_id IS NOT NULL)),
    CHECK (name_en IS NOT NULL OR name_dn IS NOT NULL)
);
CREATE UNIQUE INDEX person_unlinked_name ON published.person (name_key)
    WHERE catalog_person_id IS NULL;

CREATE TABLE published.category (
    id        bigserial PRIMARY KEY,
    name      text     NOT NULL UNIQUE,
    kind      text     NOT NULL CHECK (kind IN ('category', 'kept_tag', 'typed')),
    position  smallint NOT NULL
);

CREATE TABLE published.song (
    id            bigint PRIMARY KEY REFERENCES catalog.recording (id),
    title_en      text,
    title_dn      text,
    film_id       bigint REFERENCES published.film (id),
    release_year  smallint,
    status        text   NOT NULL CHECK (status IN ('reviewed', 'golden')),
    reviewed_at   timestamptz NOT NULL,
    published_at  timestamptz NOT NULL DEFAULT now(),
    publish_run   bigint NOT NULL REFERENCES catalog.pipeline_run (id),
    CHECK (title_en IS NOT NULL OR title_dn IS NOT NULL)
);

CREATE TABLE published.song_credit (
    song_id    bigint   NOT NULL REFERENCES published.song (id),
    role       text     NOT NULL
               CHECK (role IN ('singer', 'music_director', 'lyricist', 'actor')),
    position   smallint NOT NULL CHECK (position >= 1),
    person_id  bigint   NOT NULL REFERENCES published.person (id),
    PRIMARY KEY (song_id, role, position)
);
CREATE INDEX song_credit_person ON published.song_credit (person_id);

CREATE TABLE published.song_category (
    song_id      bigint NOT NULL REFERENCES published.song (id),
    category_id  bigint NOT NULL REFERENCES published.category (id),
    PRIMARY KEY (song_id, category_id)
);

CREATE TABLE published.song_lyrics (
    song_id  bigint NOT NULL REFERENCES published.song (id),
    script   text   NOT NULL CHECK (script IN ('roman', 'devanagari')),
    text     text,
    verdict  text   NOT NULL CHECK (verdict IN ('right', 'wrong', 'not_reviewed')),
    problem  text,
    PRIMARY KEY (song_id, script),
    CHECK (text IS NOT NULL OR verdict = 'wrong')
);

CREATE TABLE published.song_search (
    song_id     bigint PRIMARY KEY REFERENCES published.song (id),
    keys        text   NOT NULL,
    lyrics      tsvector,
    views       bigint,
    list_score  integer
);

CREATE TABLE published.song_attribute (
    song_id        bigint NOT NULL REFERENCES published.song (id),
    attribute      text   NOT NULL,
    origin         text   NOT NULL CHECK (origin IN ('decision', 'label', 'source')),
    answer         text   CHECK (answer IN ('confirm', 'correct', 'absent', 'unknown')),
    evidence_kind  text,
    decided_at     timestamptz,
    value          jsonb,
    matches        jsonb,
    PRIMARY KEY (song_id, attribute)
);

CREATE TABLE published.song_change (
    id          bigserial PRIMARY KEY,
    song_id     bigint NOT NULL,
    attribute   text   NOT NULL,
    old_value   jsonb,
    new_value   jsonb,
    reason      text   NOT NULL CHECK (reason IN ('new_song', 'changed', 'removed')),
    run_id      bigint NOT NULL REFERENCES catalog.pipeline_run (id),
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX song_change_song ON published.song_change (song_id);
CREATE TRIGGER song_change_append_only BEFORE UPDATE OR DELETE ON published.song_change
    FOR EACH ROW EXECUTE FUNCTION catalog.reject_change();
CREATE TRIGGER song_change_no_truncate BEFORE TRUNCATE ON published.song_change
    FOR EACH STATEMENT EXECUTE FUNCTION catalog.reject_change();

GRANT SELECT, INSERT, UPDATE ON published.film, published.person, published.category
    TO verimu_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON published.song, published.song_credit,
    published.song_category, published.song_lyrics, published.song_search,
    published.song_attribute TO verimu_app;
GRANT SELECT, INSERT ON published.song_change TO verimu_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA published TO verimu_app;
