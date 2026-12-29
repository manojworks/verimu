-- Name links (design §11.7; slice 15; product owner, 2026-12-29).
--
-- A curator's baseline label holds names as text (FR-60). When the publish cannot link a
-- typed name to the person or film the source credited, a reviewer decides which catalog
-- person or album it is, a new one, or that they cannot tell. Band 5, its own kind.

SET search_path = catalog;

ALTER TABLE review_item DROP CONSTRAINT review_item_kind_check;
ALTER TABLE review_item ADD CONSTRAINT review_item_kind_check CHECK (kind IN (
    'conflict', 'single_source', 'person_merge', 'record_merge',
    'audio_link', 'lyrics_check', 'baseline', 'audit', 'cohort_recheck',
    'link_external', 'curator_raised', 'view_check', 'name_link'));

-- The outcome of one name link. The evidence is on the decision. A later change inserts a
-- new row that supersedes this one (rule 1).
CREATE TABLE name_link (
    id              bigserial PRIMARY KEY,
    review_item_id  bigint  NOT NULL REFERENCES review_item (id),
    recording_id    bigint  NOT NULL REFERENCES recording (id),
    field           text    NOT NULL CHECK (field IN (
                        'singers', 'music_director', 'lyricist', 'actors', 'album')),
    name            text    NOT NULL,
    name_key        text    NOT NULL,
    outcome         text    NOT NULL CHECK (outcome IN ('same', 'new', 'unknown')),
    person_id       bigint  REFERENCES person (id),
    album_id        bigint  REFERENCES album (id),
    decision_id     bigint  NOT NULL REFERENCES decision (id),
    supersedes_id   bigint  REFERENCES name_link (id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    CHECK (person_id IS NULL OR album_id IS NULL),
    CHECK ((outcome = 'unknown') = (person_id IS NULL AND album_id IS NULL)),
    CHECK (outcome = 'unknown' OR (field = 'album') = (album_id IS NOT NULL))
);
CREATE INDEX name_link_target ON name_link (recording_id, field, name_key);
CREATE TRIGGER name_link_append_only BEFORE UPDATE OR DELETE ON name_link
    FOR EACH ROW EXECUTE FUNCTION reject_change();
CREATE TRIGGER name_link_no_truncate BEFORE TRUNCATE ON name_link
    FOR EACH STATEMENT EXECUTE FUNCTION reject_change();
GRANT SELECT, INSERT ON name_link TO verimu_app;
GRANT USAGE, SELECT ON SEQUENCE name_link_id_seq TO verimu_app;
