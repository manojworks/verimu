-- Slice 9: the song grader (design §13; spec FR-41, FR-50; product owner, 2026-12-28 and
-- 2026-12-30). Not reversed: the catalog DB is append-only.

SET search_path = catalog;

-- 1. Buckets. Gold, silver and bronze were replaced by golden and not golden (product owner,
-- 2026-12-23); the table is empty. No bucket means a record left out (not a song) after it
-- was graded. Each row stores the score and its parameter set at that moment.
ALTER TABLE grade DROP CONSTRAINT grade_grade_check;
ALTER TABLE grade ADD CONSTRAINT grade_grade_check
    CHECK (grade IN ('text_golden', 'golden', 'not_golden'));
ALTER TABLE grade ADD COLUMN score numeric(5, 4) CHECK (score BETWEEN 0 AND 1);
ALTER TABLE grade ADD COLUMN parameter_set_id integer REFERENCES parameter_set (id);
CREATE INDEX grade_recording ON grade (recording_id, id);

-- 2. The current priority score of each focus song that is not golden: a working table,
-- rebuilt by the grader (product owner, 2026-12-28). Slice 10's queue reads it.
CREATE TABLE song_priority (
    recording_id      bigint  PRIMARY KEY REFERENCES recording (id),
    readiness         numeric(5, 4) NOT NULL CHECK (readiness BETWEEN 0 AND 1),
    popularity        numeric(5, 4) NOT NULL CHECK (popularity BETWEEN 0 AND 1),
    audio             numeric(5, 4) NOT NULL CHECK (audio BETWEEN 0 AND 1),
    score             numeric(5, 4) NOT NULL CHECK (score BETWEEN 0 AND 1),
    parameter_set_id  integer NOT NULL REFERENCES parameter_set (id),
    run_id            bigint  REFERENCES pipeline_run (id),
    decision_id       bigint  REFERENCES decision (id),
    updated_at        timestamptz NOT NULL DEFAULT now(),
    CHECK (num_nonnulls(run_id, decision_id) = 1)
);
CREATE INDEX song_priority_score ON song_priority (score DESC, recording_id);
GRANT SELECT, INSERT, UPDATE, DELETE ON song_priority TO verimu_app;

-- 3. Parameter set: P-01 lists all nine text attributes (product owner, 2026-12-24); the
-- priority score weights P-12, the long-tail share P-13 and the readiness weights (design §13).
INSERT INTO parameter_set ("values", note)
SELECT "values" || jsonb_build_object(
           'P-01', jsonb_build_array('title', 'release_year', 'album', 'singers',
                                     'music_director', 'lyricist', 'actors', 'categories',
                                     'lyrics'),
           'P-12', jsonb_build_object('readiness', 0.5, 'popularity', 0.3, 'audio', 0.2),
           'P-13', 0.2,
           'readiness_weights', jsonb_build_object(
               'settled', 1.0, 'confirmed_people', 0.75, 'proposed_people', 0.5,
               'unchecked', 0.25, 'open', 0)),
       'Product owner, 2026-12-23 to 2026-12-30: nine text attributes (P-01), priority '
       'weights P-12 = 0.5 / 0.3 / 0.2, P-13 = 20 %, readiness weights (design §13; slice 9).'
FROM parameter_set ORDER BY id DESC LIMIT 1;

-- 4. A text-golden song is published as text_golden and shown as Verified (product owner,
-- 2026-12-30).
ALTER TABLE published.song DROP CONSTRAINT song_status_check;
ALTER TABLE published.song ADD CONSTRAINT song_status_check
    CHECK (status IN ('reviewed', 'text_golden', 'golden'));
