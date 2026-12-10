-- Initial data, migration 0002: parameter set 1 (spec §10) and the source registry (design §4).

SET search_path = catalog;

INSERT INTO parameter_set ("values", note) VALUES (
    '{
      "P-01": ["title", "album", "release_year", "singers", "music_director", "lyricist"],
      "P-02": 2,
      "P-03": 1,
      "P-04": 0.90,
      "P-05": 0.97,
      "P-06": 0.02,
      "P-07": 30,
      "P-08": {"share": 0.10, "per": "decade", "signal": "curated_lists", "floor_lists": 2,
               "status": "proposed, pending product owner sign-off"},
      "P-09": 0.10,
      "P-10": {"total": 400, "popular": 200, "long_tail": 200},
      "curator_budget_hours_per_week": 4,
      "second_review_enabled": false
    }'::jsonb,
    'Initial values from spec §10 (2026-12-10).'
);

WITH initial (name, tier, independence_group, usage_notes) AS (VALUES
    ('source_postgresql',       3, 'unknown-lineage', 'Existing metadata database, with lyrics columns. Read-only.'),
    ('lyrics_files_roman',      3, 'unknown-lineage', 'Roman-script lyrics folder; files named by source primary key.'),
    ('lyrics_files_devanagari', 3, 'unknown-lineage', 'Devanagari lyrics folder; files named by source primary key.'),
    ('audio_tags_filenames',    3, 'unknown-lineage', 'Embedded audio tags and file and folder names.'),
    ('musicbrainz',             2, 'musicbrainz',     'Queried per candidate, 1 request per second.'),
    ('wikidata',                2, 'wikidata',        'Independence decided per statement (design §7.3).')
), added AS (
    INSERT INTO source (name, tier, independence_group, usage_notes)
    SELECT name, tier, independence_group, usage_notes FROM initial
    RETURNING id, name, tier, independence_group, usage_notes
)
INSERT INTO source_history (source_id, change, evidence, changed_by)
SELECT id,
       jsonb_build_object('action', 'add', 'tier', tier,
                          'independence_group', independence_group, 'usage_notes', usage_notes),
       'Initial registry, design.md §4.',
       'migration 0002'
FROM added;
