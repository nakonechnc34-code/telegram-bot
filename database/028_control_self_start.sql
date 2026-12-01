-- Self-started checks have an exclusive execution owner; ordinary assigned checks are unchanged.
ALTER TABLE control_checks ADD COLUMN IF NOT EXISTS self_started_by BIGINT REFERENCES users(user_id);
CREATE UNIQUE INDEX IF NOT EXISTS control_self_start_open_uidx
 ON control_checks(self_started_by,restaurant_key,version_id)
 WHERE self_started_by IS NOT NULL AND completed_at IS NULL AND report_state='active';
