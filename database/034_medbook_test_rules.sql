-- Existing references retain their previous effective behavior (required for everyone).
ALTER TABLE medbook_tests ADD COLUMN IF NOT EXISTS no_expiry BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE medbook_tests ADD COLUMN IF NOT EXISTS requirement_scope TEXT NOT NULL DEFAULT 'legacy'
    CHECK (requirement_scope IN ('legacy', 'all', 'selected', 'optional'));

CREATE TABLE IF NOT EXISTS medbook_test_citizenships (
    test_id INTEGER NOT NULL REFERENCES medbook_tests(id) ON DELETE CASCADE,
    citizenship_id INTEGER NOT NULL CONSTRAINT medbook_test_citizenships_citizenship_fk
        REFERENCES citizenships(id) ON DELETE RESTRICT,
    PRIMARY KEY (test_id, citizenship_id)
);
CREATE INDEX IF NOT EXISTS idx_medbook_test_citizenships_citizenship
    ON medbook_test_citizenships(citizenship_id);
