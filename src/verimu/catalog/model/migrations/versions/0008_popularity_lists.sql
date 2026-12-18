-- Day-1 popularity lists, parameter set 2 and popularity segments
-- (design §14.1; D-1 step 2, product owner 2026-12-17).

SET search_path = catalog;

-- The four day-1 lists. Popularity only: never a field-value candidate, never counted
-- toward agreement (CLAUDE.md rule 7). Later lists are added with `verimu catalog source add`.
WITH initial (name, independence_group, usage_notes) AS (VALUES
    ('list_bhoole_bisre_geet', 'vividh_bharati',
     'Popularity only: Bhoole Bisre Geet (Vividh Bharati), songs from episode pages. Never a '
     'field-value candidate; never counts toward agreement.'),
    ('list_chhaya_geet', 'vividh_bharati',
     'Popularity only: Chhaya Geet (Vividh Bharati), songs from episode pages. Never a '
     'field-value candidate; never counts toward agreement.'),
    ('list_purani_filmon_ka_sangeet', 'radio_ceylon',
     'Popularity only: Purani Filmon Ka Sangeet (Radio Ceylon), broadcast track logs. Never a '
     'field-value candidate; never counts toward agreement.'),
    ('list_binaca_geetmala', 'binaca_geetmala',
     'Popularity only: Binaca Geetmala year-end countdowns 1954-1980, from the Sunil''s Lists '
     'compilation. Never a field-value candidate; never counts toward agreement.')
), added AS (
    INSERT INTO source (name, tier, independence_group, usage_notes)
    SELECT name, NULL, independence_group, usage_notes FROM initial
    RETURNING id, tier, independence_group, usage_notes
)
INSERT INTO source_history (source_id, change, evidence, changed_by)
SELECT id,
       jsonb_build_object('action', 'add', 'tier', tier,
                          'independence_group', independence_group, 'usage_notes', usage_notes),
       'Product owner, 2026-12-17: day-1 lists (D-1 step 2, d1-popularity-proposal.md).',
       'migration 0008'
FROM added;

-- Parameter set 2: the signed-off P-08 and the focus-set size P-11. Set 1 keeps the old
-- proposed P-08, because parameter sets never change.
INSERT INTO parameter_set ("values", note)
SELECT "values" || jsonb_build_object(
           'P-08', jsonb_build_object(
               'views', 1000000, 'lists', 2, 'per', NULL,
               'signals', jsonb_build_array('views', 'curated_lists'),
               'status', 'signed off by the product owner, 2026-12-14 and 2026-12-17'),
           'P-11', 10000),
       'D-1 signed off (product owner, 2026-12-14 and 2026-12-17): popular at 1,000,000 '
       'views or on two or more lists; focus set of 10,000 (P-11).'
FROM parameter_set ORDER BY id DESC LIMIT 1;

-- One row per recording per segment run. Popularity data only (rule 7).
CREATE TABLE popularity (
    id                bigserial PRIMARY KEY,
    run_id            bigint   NOT NULL REFERENCES pipeline_run (id),
    recording_id      bigint   NOT NULL REFERENCES recording (id),
    song_id           bigint   NOT NULL REFERENCES recording (id),
    is_original       boolean  NOT NULL,
    decade            text     NOT NULL,
    views             bigint   CHECK (views >= 0),
    list_score        integer  NOT NULL CHECK (list_score >= 0),
    lists             text[]   NOT NULL,
    popular_by_views  boolean  NOT NULL,
    popular_by_lists  boolean  NOT NULL,
    segment           text     NOT NULL CHECK (segment IN ('popular', 'long_tail')),
    created_at        timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, recording_id),
    CHECK ((segment = 'popular') = (popular_by_views OR popular_by_lists))
);
CREATE INDEX popularity_song ON popularity (run_id, song_id);
CREATE TRIGGER popularity_append_only BEFORE UPDATE OR DELETE ON popularity
    FOR EACH ROW EXECUTE FUNCTION reject_change();
CREATE TRIGGER popularity_no_truncate BEFORE TRUNCATE ON popularity
    FOR EACH STATEMENT EXECUTE FUNCTION reject_change();
GRANT SELECT, INSERT ON popularity TO verimu_app;
GRANT USAGE, SELECT ON SEQUENCE popularity_id_seq TO verimu_app;

CREATE INDEX popularity_match_recording ON popularity_match (recording_id);

-- Single-list watch list: songs on exactly one list in the latest segment run, with each
-- matching list entry as the list gives it. A view, since every run's rows are kept.
CREATE VIEW popularity_watch_list AS
SELECT p.run_id, p.song_id, p.recording_id, p.decade, p.segment, p.views,
       src.name AS list, rec.source_record_key AS entry_key, rec.payload AS entry,
       m.score
FROM popularity p
JOIN pipeline_run run ON run.id = p.run_id
JOIN popularity_match m ON m.recording_id = p.recording_id
JOIN source_record rec ON rec.id = m.list_entry_record_id
                      AND rec.snapshot_id = ANY (run.snapshot_ids)
JOIN source_snapshot snap ON snap.id = rec.snapshot_id
JOIN source src ON src.id = snap.source_id
WHERE p.list_score = 1
  AND p.run_id = (SELECT max(run_id) FROM popularity);
GRANT SELECT ON popularity_watch_list TO verimu_app;
