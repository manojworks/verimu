-- Migration 0004: tables the seed needs (design §5.6, §6).

SET search_path = catalog;

-- Which entity was created for which natural key, so the seed can be rerun without creating
-- duplicates. A recording's key is its source record key (e.g. "public.songs:<song_id>");
-- a person's is the cleaned raw spelling of the name; an album's is the cleaned name plus
-- the release year. Identity mapping only: it never merges anything.
CREATE TABLE entity_origin (
    entity_type  text   NOT NULL CHECK (entity_type IN ('recording', 'work', 'album', 'person')),
    natural_key  text   NOT NULL,
    entity_id    bigint NOT NULL,
    run_id       bigint NOT NULL REFERENCES pipeline_run (id),
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (entity_type, natural_key)
);
CREATE INDEX entity_origin_entity_idx ON entity_origin (entity_type, entity_id);

-- Comparison keys (§6) of text field values, used for search and matching only. A change to
-- the key rules is a new key_version; keys of earlier versions are kept.
CREATE TABLE comparison_key (
    field_value_id  bigint NOT NULL REFERENCES field_value (id),
    key_version     text   NOT NULL,
    key             text   NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (field_value_id, key_version)
);
CREATE INDEX comparison_key_lookup_idx ON comparison_key (key_version, key);

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['entity_origin', 'comparison_key'] LOOP
        EXECUTE format('CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON %I '
                       'FOR EACH ROW EXECUTE FUNCTION reject_change()', t || '_append_only', t);
        EXECUTE format('CREATE TRIGGER %I BEFORE TRUNCATE ON %I '
                       'FOR EACH STATEMENT EXECUTE FUNCTION reject_change()', t || '_no_truncate', t);
    END LOOP;
END $$;

GRANT SELECT, INSERT ON entity_origin, comparison_key TO verimu_app;
