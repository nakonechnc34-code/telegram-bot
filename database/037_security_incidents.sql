CREATE TABLE IF NOT EXISTS security_incidents (
    id BIGSERIAL PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('blocked_file','scanner_unavailable','signature_stale')),
    source_scan_id BIGINT UNIQUE REFERENCES medical_scan_audit(id) ON DELETE RESTRICT,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','acknowledged','resolved')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    recovered_at TIMESTAMPTZ,
    CHECK ((kind='blocked_file') = (source_scan_id IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_security_active_condition
    ON security_incidents(kind) WHERE source_scan_id IS NULL AND status <> 'resolved';
CREATE INDEX IF NOT EXISTS idx_security_incident_status ON security_incidents(status,id DESC);
CREATE TABLE IF NOT EXISTS security_incident_history (
    id BIGSERIAL PRIMARY KEY,
    incident_id BIGINT NOT NULL REFERENCES security_incidents(id) ON DELETE RESTRICT,
    actor_id BIGINT,
    action TEXT NOT NULL CHECK (action IN ('created','acknowledged','resolved','recovered','recurred')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK ((actor_id IS NULL) = (action IN ('created','recovered','recurred')))
);
CREATE INDEX IF NOT EXISTS idx_security_incident_history ON security_incident_history(incident_id,id DESC);

CREATE OR REPLACE FUNCTION register_blocked_medical_incident() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE incident BIGINT;
BEGIN
    IF NEW.verdict = 'blocked' THEN
        INSERT INTO security_incidents(kind,source_scan_id)
        VALUES ('blocked_file',NEW.id) RETURNING id INTO incident;
        INSERT INTO security_incident_history(incident_id,action) VALUES (incident,'created');
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS medical_blocked_incident ON medical_scan_audit;
CREATE TRIGGER medical_blocked_incident AFTER INSERT ON medical_scan_audit
FOR EACH ROW EXECUTE FUNCTION register_blocked_medical_incident();
