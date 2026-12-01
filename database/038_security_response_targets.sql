CREATE OR REPLACE VIEW security_incident_response AS
SELECT i.id,i.kind,i.status,i.created_at,i.last_seen_at,i.recovered_at,
    CASE WHEN i.kind='scanner_unavailable' THEN 'critical' ELSE 'high' END AS severity,
    i.created_at + CASE i.kind
        WHEN 'scanner_unavailable' THEN INTERVAL '15 minutes'
        WHEN 'blocked_file' THEN INTERVAL '30 minutes'
        ELSE INTERVAL '60 minutes' END AS response_due_at,
    h.acknowledged_at
FROM security_incidents i
LEFT JOIN LATERAL (
    SELECT MIN(created_at) AS acknowledged_at FROM security_incident_history
    WHERE incident_id=i.id AND action='acknowledged'
) h ON TRUE;
CREATE INDEX IF NOT EXISTS idx_security_incident_open
    ON security_incidents(created_at,kind) WHERE status='open';
