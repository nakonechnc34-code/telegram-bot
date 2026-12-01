-- Opt-in mail routing. Only completions after enabling are queued.
CREATE TABLE IF NOT EXISTS control_email_settings (
 id SMALLINT PRIMARY KEY CHECK(id=1),
 enabled BOOLEAN NOT NULL DEFAULT FALSE,
 resubmit BOOLEAN NOT NULL DEFAULT TRUE,
 rules JSONB NOT NULL DEFAULT '[]'::jsonb CHECK(jsonb_typeof(rules)='array' AND jsonb_array_length(rules)<=100),
 revision BIGINT NOT NULL DEFAULT 0,
 updated_by BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
 updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
INSERT INTO control_email_settings(id) VALUES(1) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS control_email_outbox (
 id BIGSERIAL PRIMARY KEY,
 check_id BIGINT NOT NULL REFERENCES control_checks(id) ON DELETE CASCADE,
 report_revision BIGINT NOT NULL,
 recipient TEXT NOT NULL CHECK(length(recipient) BETWEEN 3 AND 254),
 resubmitted BOOLEAN NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','sending','retry','sent','failed','cancelled','unknown')),
 attempts INTEGER NOT NULL DEFAULT 0,
 next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 sent_at TIMESTAMPTZ,
 error_code TEXT,
 UNIQUE(check_id,report_revision,recipient)
);
CREATE INDEX IF NOT EXISTS control_email_due_idx ON control_email_outbox(next_attempt_at,id) WHERE status IN ('pending','retry');
CREATE OR REPLACE FUNCTION control_email_recipients(c control_checks, again BOOLEAN)
RETURNS TABLE(recipient TEXT) LANGUAGE sql STABLE AS $$
 SELECT DISTINCT rule->>'email'
 FROM control_email_settings s
 JOIN restaurants r ON r.key=($1).restaurant_key
 JOIN control_template_versions v ON v.id=($1).version_id
 CROSS JOIN LATERAL jsonb_array_elements(s.rules) rule
 WHERE s.id=1 AND s.enabled AND (NOT $2 OR s.resubmit)
 AND COALESCE(r.force_status,'open') <> 'closed'
 AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
 AND (rule->>'category'='all' OR rule->>'category'=COALESCE(v.definition->>'category','checklist'))
 AND (rule->>'scope'='all' OR (rule->>'scope'='restaurant' AND rule->>'restaurant_key'=r.key)
      OR (rule->>'scope'='territory' AND rule->>'manager_id'=r.territory_manager_id::text))
 AND rule->>'email' IS NOT NULL
$$;
CREATE OR REPLACE FUNCTION control_enqueue_email_on_completion()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.completed_at IS NULL AND NEW.completed_at IS NOT NULL AND NEW.report_state='active' THEN
  PERFORM id FROM control_email_settings WHERE id=1 FOR SHARE;
  INSERT INTO control_email_outbox(check_id,report_revision,recipient,resubmitted)
  SELECT NEW.id,NEW.report_revision,r.recipient,OLD.report_state='rework'
  FROM control_email_recipients(NEW,OLD.report_state='rework') r
  ON CONFLICT(check_id,report_revision,recipient) DO NOTHING;
 END IF;
 RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS control_email_completion ON control_checks;
CREATE TRIGGER control_email_completion AFTER UPDATE OF completed_at ON control_checks
 FOR EACH ROW EXECUTE FUNCTION control_enqueue_email_on_completion();
