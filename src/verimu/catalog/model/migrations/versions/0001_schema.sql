-- Catalog DB schema, migration 0001 (design §4, §5; gap resolutions G-5, G-6, G-9).
-- Runs as verimu_owner inside schema "catalog". Roles are created by deploy/sql/roles.sql.

SET search_path = catalog;

-- ---------------------------------------------------------------------------
-- Parameters and runs
-- ---------------------------------------------------------------------------

CREATE TABLE parameter_set (
    id          serial PRIMARY KEY,
    "values"    jsonb       NOT NULL,
    note        text        NOT NULL DEFAULT '',
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE pipeline_run (
    id                bigserial PRIMARY KEY,
    stage             text        NOT NULL,
    code_sha          text        NOT NULL,
    parameter_set_id  integer     NOT NULL REFERENCES parameter_set (id),
    snapshot_ids      bigint[]    NOT NULL DEFAULT '{}',
    model_versions    jsonb       NOT NULL DEFAULT '{}',
    started_at        timestamptz NOT NULL DEFAULT now(),
    finished_at       timestamptz,
    status            text        NOT NULL DEFAULT 'running'
                      CHECK (status IN ('running', 'succeeded', 'failed'))
);

-- ---------------------------------------------------------------------------
-- Source registry and snapshots (design §4)
-- ---------------------------------------------------------------------------

CREATE TABLE source (
    id                  serial PRIMARY KEY,
    name                text     NOT NULL UNIQUE,
    tier                smallint CHECK (tier BETWEEN 1 AND 3),
    independence_group  text     NOT NULL,
    usage_notes         text     NOT NULL DEFAULT '',
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE source_history (
    id          bigserial PRIMARY KEY,
    source_id   integer     NOT NULL REFERENCES source (id),
    change      jsonb       NOT NULL,
    evidence    text        NOT NULL,
    changed_by  text        NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE source_snapshot (
    id               bigserial PRIMARY KEY,
    source_id        integer     NOT NULL REFERENCES source (id),
    run_id           bigint      REFERENCES pipeline_run (id),
    taken_at         timestamptz NOT NULL DEFAULT now(),
    adapter_version  text        NOT NULL,
    record_count     integer,
    content_hash     text,
    closed_at        timestamptz,
    CHECK ((closed_at IS NULL) OR (record_count IS NOT NULL AND content_hash IS NOT NULL))
);

CREATE TABLE source_record (
    id                 bigserial PRIMARY KEY,
    snapshot_id        bigint NOT NULL REFERENCES source_snapshot (id),
    source_record_key  text   NOT NULL,
    payload            jsonb  NOT NULL,
    content_hash       text   NOT NULL,
    UNIQUE (snapshot_id, source_record_key)
);

-- The frozen baseline (FR-60): one row per frozen snapshot.
CREATE TABLE snapshot_freeze (
    snapshot_id  bigint PRIMARY KEY REFERENCES source_snapshot (id),
    frozen_at    timestamptz NOT NULL DEFAULT now(),
    run_id       bigint REFERENCES pipeline_run (id)
);

-- ---------------------------------------------------------------------------
-- Curators, review items and decisions (design §5.4, §11)
-- ---------------------------------------------------------------------------

CREATE TABLE curator (
    id             serial PRIMARY KEY,
    name           text    NOT NULL UNIQUE,
    password_hash  text    NOT NULL,
    role           text    NOT NULL DEFAULT 'curator' CHECK (role IN ('curator', 'adjudicator')),
    active         boolean NOT NULL DEFAULT true,
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE review_item (
    id                bigserial PRIMARY KEY,
    kind              text     NOT NULL CHECK (kind IN (
                          'conflict', 'single_source', 'person_merge', 'record_merge',
                          'audio_link', 'lyrics_check', 'baseline', 'audit', 'cohort_recheck',
                          'link_external', 'curator_raised')),
    band              smallint NOT NULL CHECK (band BETWEEN 1 AND 5),
    target            jsonb    NOT NULL,
    is_core           boolean  NOT NULL DEFAULT false,
    records_affected  integer  NOT NULL DEFAULT 1,
    segment           text     CHECK (segment IN ('popular', 'long_tail')),
    created_by_run    bigint   REFERENCES pipeline_run (id),
    created_by_curator integer REFERENCES curator (id),
    state             text     NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'done', 'superseded')),
    created_at        timestamptz NOT NULL DEFAULT now(),
    closed_at         timestamptz
);
CREATE INDEX review_item_open_idx ON review_item (band, created_at) WHERE state = 'open';

CREATE TABLE decision (
    id               bigserial PRIMARY KEY,
    review_item_id   bigint   NOT NULL REFERENCES review_item (id),
    curator_id       integer  NOT NULL REFERENCES curator (id),
    action           text     NOT NULL CHECK (action IN (
                         'accept', 'enter', 'reject', 'unknown', 'confirm_merge', 'split_merge')),
    evidence_kind    text     NOT NULL CHECK (evidence_kind IN ('citation', 'assertion')),
    citation         text,
    citation_url     text,
    justification    text,
    seconds_spent    integer  NOT NULL DEFAULT 0 CHECK (seconds_spent >= 0),
    seconds_capped   boolean  NOT NULL DEFAULT false,
    single_reviewer  boolean  NOT NULL DEFAULT true,
    created_at       timestamptz NOT NULL DEFAULT now(),
    CHECK (evidence_kind <> 'citation'  OR coalesce(citation, '') <> ''),
    CHECK (evidence_kind <> 'assertion' OR coalesce(justification, '') <> '')
);

-- ---------------------------------------------------------------------------
-- Entities: identity only (design §5.1). Every attribute is a field value.
-- ---------------------------------------------------------------------------

-- Each entity is created by a pipeline run or by a curator decision, never both.
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['recording', 'work', 'album', 'person'] LOOP
        EXECUTE format($f$
            CREATE TABLE %I (
                id           bigserial PRIMARY KEY,
                run_id       bigint REFERENCES pipeline_run (id),
                decision_id  bigint REFERENCES decision (id),
                created_at   timestamptz NOT NULL DEFAULT now(),
                CHECK (num_nonnulls(run_id, decision_id) = 1)
            )$f$, t);
    END LOOP;
END $$;

-- ---------------------------------------------------------------------------
-- Field values (design §5.2): append-only, one supersedes chain per attribute
-- ---------------------------------------------------------------------------

CREATE TABLE field_value (
    id              bigserial PRIMARY KEY,
    entity_type     text    NOT NULL CHECK (entity_type IN ('recording', 'work', 'album', 'person')),
    entity_id       bigint  NOT NULL,
    field           text    NOT NULL,
    script          text    CHECK (script IN ('devanagari', 'roman', 'mixed')),
    value           jsonb,
    status          text    NOT NULL CHECK (status IN (
                        'proposed', 'provisionally_accepted', 'verified', 'disputed', 'unknown')),
    confidence      numeric(5, 4) CHECK (confidence BETWEEN 0 AND 1),
    method          text    NOT NULL,
    method_version  text    NOT NULL,
    run_id          bigint  REFERENCES pipeline_run (id),
    decision_id     bigint  REFERENCES decision (id),
    supersedes_id   bigint  UNIQUE REFERENCES field_value (id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    CHECK (num_nonnulls(run_id, decision_id) = 1)
);
-- Exactly one chain root per attribute; with UNIQUE(supersedes_id) the chain is linear.
CREATE UNIQUE INDEX field_value_root_idx
    ON field_value (entity_type, entity_id, field) WHERE supersedes_id IS NULL;
CREATE INDEX field_value_attr_idx ON field_value (entity_type, entity_id, field);

CREATE FUNCTION field_value_same_attribute() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.supersedes_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM field_value p
        WHERE p.id = NEW.supersedes_id
          AND p.entity_type = NEW.entity_type
          AND p.entity_id = NEW.entity_id
          AND p.field = NEW.field
    ) THEN
        RAISE EXCEPTION 'field_value % must supersede a version of the same attribute', NEW.id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER field_value_same_attribute BEFORE INSERT ON field_value
    FOR EACH ROW EXECUTE FUNCTION field_value_same_attribute();

CREATE VIEW field_value_current AS
    SELECT fv.* FROM field_value fv
    WHERE NOT EXISTS (SELECT 1 FROM field_value n WHERE n.supersedes_id = fv.id);

CREATE TABLE field_value_source (
    field_value_id    bigint NOT NULL REFERENCES field_value (id),
    source_record_id  bigint NOT NULL REFERENCES source_record (id),
    role              text   NOT NULL CHECK (role IN ('supports', 'contradicts')),
    PRIMARY KEY (field_value_id, source_record_id, role)
);

CREATE TABLE field_value_check (
    id              bigserial PRIMARY KEY,
    field_value_id  bigint NOT NULL REFERENCES field_value (id),
    check_name      text   NOT NULL,
    result          text   NOT NULL CHECK (result IN ('pass', 'fail', 'not_checkable')),
    evidence        jsonb  NOT NULL DEFAULT '{}',
    run_id          bigint REFERENCES pipeline_run (id),
    created_at      timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- Merges and grades (filled from M3 and M5; created now so keys stay stable)
-- ---------------------------------------------------------------------------

CREATE TABLE merge_event (
    id           bigserial PRIMARY KEY,
    entity_type  text     NOT NULL CHECK (entity_type IN ('recording', 'work', 'album', 'person')),
    kind         text     NOT NULL CHECK (kind IN ('merge', 'unmerge', 'split')),
    survivor_id  bigint   NOT NULL,
    merged_ids   bigint[] NOT NULL,
    confidence   numeric(5, 4),
    evidence     jsonb    NOT NULL DEFAULT '{}',
    run_id       bigint   REFERENCES pipeline_run (id),
    decision_id  bigint   REFERENCES decision (id),
    created_at   timestamptz NOT NULL DEFAULT now(),
    CHECK (num_nonnulls(run_id, decision_id) = 1)
);

CREATE TABLE grade (
    id            bigserial PRIMARY KEY,
    recording_id  bigint NOT NULL REFERENCES recording (id),
    grade         text   CHECK (grade IN ('gold', 'silver', 'bronze')),
    reasons       jsonb  NOT NULL DEFAULT '[]',
    run_id        bigint REFERENCES pipeline_run (id),
    decision_id   bigint REFERENCES decision (id),
    created_at    timestamptz NOT NULL DEFAULT now(),
    CHECK (num_nonnulls(run_id, decision_id) = 1)
);

-- ---------------------------------------------------------------------------
-- Baseline (design §14, G-5) and popularity (design §14.1, G-4)
-- ---------------------------------------------------------------------------

CREATE TABLE baseline_sample (
    id                serial PRIMARY KEY,
    kind              text    NOT NULL CHECK (kind IN ('initial', 'fresh')),
    seed              bigint  NOT NULL,
    parameter_set_id  integer NOT NULL REFERENCES parameter_set (id),
    run_id            bigint  REFERENCES pipeline_run (id),
    drawn_at          timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE baseline_member (
    sample_id         integer NOT NULL REFERENCES baseline_sample (id),
    recording_id      bigint  NOT NULL REFERENCES recording (id),
    source_record_id  bigint  NOT NULL REFERENCES source_record (id),
    segment           text    NOT NULL CHECK (segment IN ('popular', 'long_tail')),
    decade            integer,
    review_item_id    bigint  NOT NULL REFERENCES review_item (id),
    PRIMARY KEY (sample_id, recording_id)
);

-- One label per core field of a sampled record. The evidence lives on the decision.
CREATE TABLE baseline_label (
    id            bigserial PRIMARY KEY,
    sample_id     integer NOT NULL,
    recording_id  bigint  NOT NULL,
    field         text    NOT NULL,
    value         jsonb,
    decision_id   bigint  NOT NULL REFERENCES decision (id),
    created_at    timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (sample_id, recording_id) REFERENCES baseline_member (sample_id, recording_id)
);

CREATE TABLE popularity_match (
    id                    bigserial PRIMARY KEY,
    list_entry_record_id  bigint NOT NULL REFERENCES source_record (id),
    recording_id          bigint NOT NULL REFERENCES recording (id),
    score                 numeric(5, 4),
    run_id                bigint REFERENCES pipeline_run (id),
    decision_id           bigint REFERENCES decision (id),
    created_at            timestamptz NOT NULL DEFAULT now(),
    CHECK (num_nonnulls(run_id, decision_id) = 1)
);

-- ---------------------------------------------------------------------------
-- Guards (G-6, G-9)
-- ---------------------------------------------------------------------------

CREATE FUNCTION reject_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: % is not allowed', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'insufficient_privilege';
END $$;

-- History tables: no UPDATE, DELETE or TRUNCATE, whoever asks.
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'parameter_set', 'source_history', 'source_record', 'snapshot_freeze',
        'recording', 'work', 'album', 'person',
        'field_value', 'field_value_source', 'field_value_check',
        'decision', 'merge_event', 'grade',
        'baseline_sample', 'baseline_member', 'baseline_label', 'popularity_match']
    LOOP
        EXECUTE format('CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON %I '
                       'FOR EACH ROW EXECUTE FUNCTION reject_change()', t || '_append_only', t);
        EXECUTE format('CREATE TRIGGER %I BEFORE TRUNCATE ON %I '
                       'FOR EACH STATEMENT EXECUTE FUNCTION reject_change()', t || '_no_truncate', t);
    END LOOP;
END $$;

-- Snapshots: may be updated only while open (to close them); never deleted.
CREATE FUNCTION snapshot_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'source_snapshot rows are never deleted' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF OLD.closed_at IS NOT NULL THEN
        RAISE EXCEPTION 'source_snapshot % is closed and cannot change', OLD.id
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER source_snapshot_guard BEFORE UPDATE OR DELETE ON source_snapshot
    FOR EACH ROW EXECUTE FUNCTION snapshot_guard();
CREATE TRIGGER source_snapshot_no_truncate BEFORE TRUNCATE ON source_snapshot
    FOR EACH STATEMENT EXECUTE FUNCTION reject_change();

-- No record may be added to a closed snapshot.
CREATE FUNCTION source_record_open_snapshot() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM source_snapshot s
               WHERE s.id = NEW.snapshot_id AND s.closed_at IS NOT NULL) THEN
        RAISE EXCEPTION 'snapshot % is closed: no records can be added', NEW.snapshot_id
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER source_record_open_snapshot BEFORE INSERT ON source_record
    FOR EACH ROW EXECUTE FUNCTION source_record_open_snapshot();

-- Only closed snapshots can be frozen.
CREATE FUNCTION freeze_closed_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM source_snapshot s
                   WHERE s.id = NEW.snapshot_id AND s.closed_at IS NOT NULL) THEN
        RAISE EXCEPTION 'snapshot % is not closed and cannot be frozen', NEW.snapshot_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER snapshot_freeze_closed_only BEFORE INSERT ON snapshot_freeze
    FOR EACH ROW EXECUTE FUNCTION freeze_closed_only();

-- G-9: no decision before the frozen baseline exists (FR-60).
CREATE FUNCTION decision_needs_frozen_baseline() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM snapshot_freeze) THEN
        RAISE EXCEPTION 'no frozen baseline snapshot exists: decisions are not allowed yet (FR-60)'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER decision_needs_frozen_baseline BEFORE INSERT ON decision
    FOR EACH ROW EXECUTE FUNCTION decision_needs_frozen_baseline();

-- ---------------------------------------------------------------------------
-- Grants for the application role. History tables get SELECT and INSERT only.
-- ---------------------------------------------------------------------------

GRANT USAGE ON SCHEMA catalog TO verimu_app;
GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA catalog TO verimu_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA catalog TO verimu_app;
-- Working tables (G-6) may change.
GRANT UPDATE ON source, source_snapshot, pipeline_run, review_item, curator TO verimu_app;
REVOKE INSERT ON field_value_current FROM verimu_app;
REVOKE INSERT ON alembic_version FROM verimu_app;
