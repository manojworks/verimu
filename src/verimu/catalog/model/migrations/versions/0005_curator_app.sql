-- Migration 0005: the curator app (design §11).

SET search_path = catalog;

-- FR-43: every action except "mark unknown" needs evidence. An unknown may have none.
ALTER TABLE decision DROP CONSTRAINT decision_evidence_kind_check;
ALTER TABLE decision ADD CONSTRAINT decision_evidence_kind_check
    CHECK (evidence_kind IN ('citation', 'assertion', 'none'));
ALTER TABLE decision ADD CONSTRAINT decision_evidence_needed
    CHECK (evidence_kind <> 'none' OR action = 'unknown');

-- Time logging (design §11.3): one timer per opening of an item. A working table: the
-- outcome that matters is copied to decision.seconds_spent when the item is decided.
CREATE TABLE review_timer (
    id              bigserial PRIMARY KEY,
    review_item_id  bigint   NOT NULL REFERENCES review_item (id),
    curator_id      integer  NOT NULL REFERENCES curator (id),
    opened_at       timestamptz NOT NULL DEFAULT now(),
    last_beat_at    timestamptz NOT NULL DEFAULT now(),
    seconds         integer  NOT NULL DEFAULT 0 CHECK (seconds >= 0),
    capped          boolean  NOT NULL DEFAULT false,
    decision_id     bigint   REFERENCES decision (id)
);
GRANT SELECT, INSERT, UPDATE ON review_timer TO verimu_app;
GRANT USAGE, SELECT ON SEQUENCE review_timer_id_seq TO verimu_app;

-- Songs crediting a person: credit values hold {"persons": [ids], ...}.
CREATE INDEX field_value_credit_idx ON field_value USING gin (value jsonb_path_ops)
    WHERE field IN ('singers', 'music_director', 'lyricist', 'on_screen_performers');
CREATE INDEX field_value_album_idx ON field_value ((value ->> 'album_id'))
    WHERE field = 'album';
CREATE INDEX review_item_target_idx ON review_item USING gin (target jsonb_path_ops);
