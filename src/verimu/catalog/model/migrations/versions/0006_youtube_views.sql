-- View counts of the videos linked from the source database (design §14.1, D-1 version 3).
-- Popularity only: never a field-value candidate, never counts toward agreement.

SET search_path = catalog;

WITH added AS (
    INSERT INTO source (name, tier, independence_group, usage_notes)
    VALUES ('youtube_views', NULL, 'youtube',
            'Popularity only: view counts of the videos linked in the source database, '
            'read through the YouTube Data API. Never a field-value candidate; never counts '
            'toward agreement.')
    RETURNING id, tier, independence_group, usage_notes
)
INSERT INTO source_history (source_id, change, evidence, changed_by)
SELECT id,
       jsonb_build_object('action', 'add', 'tier', tier,
                          'independence_group', independence_group, 'usage_notes', usage_notes),
       'D-1 step 1 signed off by the product owner, 2026-12-14 (d1-popularity-proposal.md).',
       'migration 0006'
FROM added;
