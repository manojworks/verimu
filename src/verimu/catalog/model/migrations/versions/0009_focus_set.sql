-- Focus set (design §14.2; spec FR-05, FR-06, AC-13). Append-only: a new version is a
-- superset of the previous one, with its reason. Every version lists all its members.

SET search_path = catalog;

CREATE TABLE focus_set (
    id                serial  PRIMARY KEY,
    version           integer NOT NULL UNIQUE CHECK (version >= 1),
    rules             jsonb   NOT NULL,
    seed              bigint  NOT NULL,
    parameter_set_id  integer NOT NULL REFERENCES parameter_set (id),
    reason            text    NOT NULL CHECK (reason <> ''),
    run_id            bigint  NOT NULL REFERENCES pipeline_run (id),
    created_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE focus_member (
    focus_set_id  integer NOT NULL REFERENCES focus_set (id),
    recording_id  bigint  NOT NULL REFERENCES recording (id),
    reason        text    NOT NULL CHECK (reason IN ('popular', 'drawn')),
    PRIMARY KEY (focus_set_id, recording_id)
);

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['focus_set', 'focus_member'] LOOP
        EXECUTE format('CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON %I '
                       'FOR EACH ROW EXECUTE FUNCTION reject_change()', t || '_append_only', t);
        EXECUTE format('CREATE TRIGGER %I BEFORE TRUNCATE ON %I '
                       'FOR EACH STATEMENT EXECUTE FUNCTION reject_change()', t || '_no_truncate', t);
        EXECUTE format('GRANT SELECT, INSERT ON %I TO verimu_app', t);
    END LOOP;
END $$;
GRANT USAGE, SELECT ON SEQUENCE focus_set_id_seq TO verimu_app;
