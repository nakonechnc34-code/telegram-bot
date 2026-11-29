-- Permanently invalidate CONTROL sessions when authentication or scope changes.
CREATE OR REPLACE FUNCTION control_revoke_sessions_on_user_change() RETURNS trigger
LANGUAGE plpgsql AS $control_revoke$
BEGIN
    IF OLD.password_hash IS DISTINCT FROM NEW.password_hash
       OR OLD.login IS DISTINCT FROM NEW.login
       OR OLD.position IS DISTINCT FROM NEW.position
       OR OLD.restaurant_key IS DISTINCT FROM NEW.restaurant_key
       OR OLD.is_admin IS DISTINCT FROM NEW.is_admin
       OR OLD.is_super_admin IS DISTINCT FROM NEW.is_super_admin
       OR OLD.is_fired IS DISTINCT FROM NEW.is_fired
       OR to_jsonb(OLD.permissions) IS DISTINCT FROM to_jsonb(NEW.permissions) THEN
        DELETE FROM control_sessions WHERE user_id=NEW.user_id;
    END IF;
    RETURN NEW;
END;
$control_revoke$;
DROP TRIGGER IF EXISTS control_session_revoke_user_change ON users;
CREATE TRIGGER control_session_revoke_user_change
AFTER UPDATE OF password_hash,login,position,restaurant_key,is_admin,is_super_admin,is_fired,permissions
ON users FOR EACH ROW EXECUTE FUNCTION control_revoke_sessions_on_user_change();
