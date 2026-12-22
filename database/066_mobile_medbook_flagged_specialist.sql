-- Separate opt-in grant for flagged standards specialists. No migration-time user writes.
CREATE OR REPLACE FUNCTION wokker_medbook_grant_employee_change() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    grant_key CONSTANT TEXT := 'mobile_medbooks_network';
    flagged_key CONSTANT TEXT := 'mobile_medbooks_network_flagged';
    changed BOOLEAN;
    flagged_changed BOOLEAN;
BEGIN
    changed := (OLD.position,OLD.is_admin,OLD.is_super_admin,OLD.is_fired,OLD.login)
        IS DISTINCT FROM (NEW.position,NEW.is_admin,NEW.is_super_admin,NEW.is_fired,NEW.login);
    IF changed AND coalesce(OLD.permissions ? grant_key,FALSE) THEN
        NEW.permissions := coalesce(NEW.permissions,'{}'::jsonb) - grant_key;
        IF OLD.permissions->grant_key = 'true'::jsonb THEN
            INSERT INTO mobile_medbook_grant_audit(target_user_id,action) VALUES (OLD.user_id,'employee_changed');
        END IF;
    END IF;
    flagged_changed := changed OR (coalesce(OLD.permissions->'admin_access' = 'true'::jsonb,false)
        IS DISTINCT FROM coalesce(NEW.permissions->'admin_access' = 'true'::jsonb,false));
    IF flagged_changed AND coalesce(OLD.permissions ? flagged_key,FALSE) THEN
        NEW.permissions := coalesce(NEW.permissions,'{}'::jsonb) - flagged_key;
        IF OLD.permissions->flagged_key = 'true'::jsonb THEN
            INSERT INTO mobile_medbook_grant_audit(target_user_id,action) VALUES (OLD.user_id,'employee_changed');
        END IF;
    END IF;
    NEW.mobile_medbook_grant_revision := OLD.mobile_medbook_grant_revision;
    IF changed OR OLD.permissions->grant_key IS DISTINCT FROM NEW.permissions->grant_key
       OR OLD.permissions->flagged_key IS DISTINCT FROM NEW.permissions->flagged_key THEN
        NEW.mobile_medbook_grant_revision := OLD.mobile_medbook_grant_revision + 1;
    END IF;
    RETURN NEW;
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
            UPDATE users SET permissions=permissions - 'mobile_medbooks_network' - 'mobile_medbooks_network_flagged'
            WHERE wokker_specialist_position(position)
              AND (permissions->'mobile_medbooks_network'='true'::jsonb
                   OR permissions->'mobile_medbooks_network_flagged'='true'::jsonb)
            RETURNING user_id
        )
        INSERT INTO mobile_medbook_grant_audit(target_user_id,action)
        SELECT user_id,'position_changed' FROM revoked;
    END IF;
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION wokker_medbook_flagged_policy_v1() RETURNS BOOLEAN
LANGUAGE sql IMMUTABLE AS $$ SELECT true $$;
