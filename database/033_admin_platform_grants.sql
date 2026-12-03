-- Preserve effective legacy access once. Do not re-grant removed rights on app restart.
CREATE TABLE IF NOT EXISTS wokker_permission_migrations (
    migration_key TEXT PRIMARY KEY
);

WITH applied AS (
    INSERT INTO wokker_permission_migrations(migration_key)
    VALUES ('033_admin_platform_grants')
    ON CONFLICT DO NOTHING
    RETURNING migration_key
)
UPDATE users
SET permissions = jsonb_build_object('admin_access', true, 'academy_access', true)
    || CASE WHEN UPPER(BTRIM(COALESCE(position, ''))) = 'HR'
       THEN jsonb_build_object('timesheet_access', true, 'academy_edit', true) ELSE '{}'::jsonb END
    || CASE WHEN jsonb_typeof(permissions) = 'object' THEN permissions ELSE '{}'::jsonb END
WHERE EXISTS (SELECT 1 FROM applied)
    AND COALESCE(is_admin, FALSE)
    AND NOT COALESCE(is_super_admin, FALSE)
    AND NOT COALESCE(is_fired, FALSE)
    AND LOWER(BTRIM(COALESCE(position, ''))) <> 'тайный гость';
