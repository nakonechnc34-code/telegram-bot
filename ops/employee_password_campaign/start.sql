-- OPERATOR ONLY. Run once after 065/067, verified backup/role and deployed guards.
-- Does not change passwords or revoke existing sessions. Repeat is a no-op.
BEGIN;
-- As in preflight, fail if RLS would hide any part of the cohort.
-- This setting does not grant access or bypass row policies.
SET LOCAL row_security = off;
LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE;
-- Recheck the cohort under the same lock as enrollment. A successful earlier
-- preflight cannot prove that the account flags/logins did not change since.
DO $cohort_guard$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM wokker_employee_password_campaign) THEN
        IF EXISTS (SELECT 1 FROM wokker_employee_password_campaign_members)
           OR EXISTS (SELECT 1 FROM users WHERE is_fired IS NULL OR is_super_admin IS NULL)
           OR EXISTS (SELECT 1 FROM users WHERE NOT is_fired AND NOT is_super_admin
                         AND (login IS NULL OR lower(login) !~ '^[a-z]{3}[0-9]{2}$'))
           OR EXISTS (SELECT lower(login) FROM users GROUP BY lower(login)
                         HAVING count(*)>1 AND bool_or(NOT is_fired AND NOT is_super_admin))
        THEN
            RAISE EXCEPTION 'employee campaign: cohort preflight failed';
        END IF;
    END IF;
END
$cohort_guard$;
SELECT count(*) FILTER (WHERE NOT is_fired AND NOT is_super_admin) AS eligible_before,
       count(*) FILTER (WHERE NOT is_fired AND is_super_admin) AS excluded_superadmins,
       EXISTS (SELECT 1 FROM wokker_employee_password_campaign) AS already_started
FROM users;
WITH started AS (
  INSERT INTO wokker_employee_password_campaign(singleton)
  VALUES (true) ON CONFLICT DO NOTHING RETURNING singleton
), eligible AS (
  SELECT u.user_id FROM users u, started
  WHERE NOT u.is_fired AND NOT u.is_super_admin
  ORDER BY u.user_id FOR UPDATE OF u
)
INSERT INTO wokker_employee_password_campaign_members (user_id)
SELECT user_id FROM eligible ON CONFLICT DO NOTHING;
SELECT count(*) AS enrolled,
       count(*) FILTER (WHERE completed_at IS NULL) AS pending,
       count(*) FILTER (WHERE completed_at IS NOT NULL) AS completed
FROM wokker_employee_password_campaign_members;
COMMIT;
