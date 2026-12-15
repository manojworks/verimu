-- Upload search and curator upload-count checks (design §14.1, D-1 version 5).

SET search_path = catalog;

WITH added AS (
    INSERT INTO source (name, tier, independence_group, usage_notes)
    VALUES ('youtube_search', NULL, 'youtube',
            'Popularity only: other uploads of a song (fan or official) found by YouTube '
            'search, with their view counts. Never a field-value candidate; never counts '
            'toward agreement.')
    RETURNING id, tier, independence_group, usage_notes
)
INSERT INTO source_history (source_id, change, evidence, changed_by)
SELECT id,
       jsonb_build_object('action', 'add', 'tier', tier,
                          'independence_group', independence_group, 'usage_notes', usage_notes),
       'Product owner, 2026-12-15: search other uploads for a 500-song sample.',
       'migration 0007'
FROM added;

-- A curator checks a song's upload count (band 5 of FR-48).
ALTER TABLE review_item DROP CONSTRAINT review_item_kind_check;
ALTER TABLE review_item ADD CONSTRAINT review_item_kind_check CHECK (kind IN (
    'conflict', 'single_source', 'person_merge', 'record_merge',
    'audio_link', 'lyrics_check', 'baseline', 'audit', 'cohort_recheck',
    'link_external', 'curator_raised', 'view_check'));

-- The outcome of one upload-count check. The evidence is on the decision.
CREATE TABLE view_check (
    id                bigserial PRIMARY KEY,
    review_item_id    bigint  NOT NULL REFERENCES review_item (id),
    recording_id      bigint  NOT NULL REFERENCES recording (id),
    automated_views   bigint  NOT NULL CHECK (automated_views >= 0),
    automated_uploads jsonb   NOT NULL,
    verdict           text    NOT NULL CHECK (verdict IN ('confirmed', 'corrected', 'unknown')),
    curator_views     bigint  CHECK (curator_views >= 0),
    curator_uploads   text[],
    decision_id       bigint  NOT NULL REFERENCES decision (id),
    created_at        timestamptz NOT NULL DEFAULT now(),
    CHECK ((verdict = 'corrected') = (curator_views IS NOT NULL))
);
CREATE TRIGGER view_check_append_only BEFORE UPDATE OR DELETE ON view_check
    FOR EACH ROW EXECUTE FUNCTION reject_change();
CREATE TRIGGER view_check_no_truncate BEFORE TRUNCATE ON view_check
    FOR EACH STATEMENT EXECUTE FUNCTION reject_change();
GRANT SELECT, INSERT ON view_check TO verimu_app;
GRANT USAGE, SELECT ON SEQUENCE view_check_id_seq TO verimu_app;
