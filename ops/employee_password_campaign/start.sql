-- OPERATOR ONLY. Run once after 065/067, verified backup/role and deployed guards.
-- Does not change passwords or revoke existing sessions. Repeat is a no-op.
BEGIN;
-- As in preflight, fail if RLS would hide any part of the cohort.
-- This setting does not grant access or bypass row policies.
SET LOCAL row_security = off;
LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE;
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
