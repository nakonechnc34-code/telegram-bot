-- Keep the companion grant bound to the employee's continuous role eligibility.
ALTER TABLE users ADD COLUMN IF NOT EXISTS mobile_medbook_grant_revision BIGINT NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS mobile_medbook_grant_audit (
    id BIGSERIAL PRIMARY KEY,
    actor_user_id BIGINT,
    target_user_id BIGINT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('granted','revoked','employee_changed','position_changed')),
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE OR REPLACE FUNCTION wokker_specialist_position(value TEXT) RETURNS BOOLEAN
LANGUAGE sql IMMUTABLE AS $$
    SELECT lower(btrim(regexp_replace(coalesce(value,''), '\s+', ' ', 'g'))) = 'специалист по стандартам'
$$;

CREATE OR REPLACE FUNCTION wokker_medbook_grant_employee_change() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    grant_key CONSTANT TEXT := 'mobile_medbooks_network';
    changed BOOLEAN;
BEGIN
    changed := (OLD.position,OLD.is_admin,OLD.is_super_admin,OLD.is_fired,OLD.login)
        IS DISTINCT FROM (NEW.position,NEW.is_admin,NEW.is_super_admin,NEW.is_fired,NEW.login);
    IF changed AND coalesce(OLD.permissions ? grant_key,FALSE) THEN
        NEW.permissions := coalesce(NEW.permissions,'{}'::jsonb) - grant_key;
        IF OLD.permissions->grant_key = 'true'::jsonb THEN
            INSERT INTO mobile_medbook_grant_audit(target_user_id,action) VALUES (OLD.user_id,'employee_changed');
        END IF;
    END IF;
    NEW.mobile_medbook_grant_revision := OLD.mobile_medbook_grant_revision;
    IF changed OR OLD.permissions->grant_key IS DISTINCT FROM NEW.permissions->grant_key THEN
        NEW.mobile_medbook_grant_revision := OLD.mobile_medbook_grant_revision + 1;
    END IF;
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS wokker_medbook_grant_employee_change ON users;
CREATE TRIGGER wokker_medbook_grant_employee_change
BEFORE UPDATE OF position,is_admin,is_super_admin,is_fired,login,permissions,mobile_medbook_grant_revision ON users
FOR EACH ROW EXECUTE FUNCTION wokker_medbook_grant_employee_change();

-- A catalog change and an owner grant are serialized before either locks a row.
-- This also covers insertion of an ambiguous spelling/case variant.
CREATE OR REPLACE FUNCTION wokker_medbook_grant_position_lock() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(764250964);
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION wokker_medbook_grant_position_change() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    relevant BOOLEAN;
BEGIN
    IF TG_OP='UPDATE' THEN
        relevant := (OLD.name,OLD.is_archived) IS DISTINCT FROM (NEW.name,NEW.is_archived)
            AND (wokker_specialist_position(OLD.name) OR wokker_specialist_position(NEW.name));
    ELSIF TG_OP='DELETE' THEN
        relevant := wokker_specialist_position(OLD.name);
    ELSE
        relevant := wokker_specialist_position(NEW.name);
    END IF;
    IF relevant THEN
        WITH revoked AS (
            UPDATE users SET permissions=permissions - 'mobile_medbooks_network'
            WHERE wokker_specialist_position(position)
              AND permissions->'mobile_medbooks_network'='true'::jsonb
            RETURNING user_id
        )
        INSERT INTO mobile_medbook_grant_audit(target_user_id,action)
        SELECT user_id,'position_changed' FROM revoked;
    END IF;
    RETURN NULL;
END $$;

DROP TRIGGER IF EXISTS wokker_medbook_grant_position_lock ON positions;
CREATE TRIGGER wokker_medbook_grant_position_lock BEFORE INSERT OR UPDATE OF name,is_archived OR DELETE ON positions
FOR EACH STATEMENT EXECUTE FUNCTION wokker_medbook_grant_position_lock();
DROP TRIGGER IF EXISTS wokker_medbook_grant_position_change ON positions;
CREATE TRIGGER wokker_medbook_grant_position_change AFTER INSERT OR UPDATE OF name,is_archived OR DELETE ON positions
FOR EACH ROW EXECUTE FUNCTION wokker_medbook_grant_position_change();
