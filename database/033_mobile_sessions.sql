ALTER TABLE users ADD COLUMN IF NOT EXISTS mobile_access_blocked boolean NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS mobile_sessions (
    id uuid PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    access_hash text NOT NULL UNIQUE,
    access_expires_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz
);
CREATE INDEX IF NOT EXISTS mobile_sessions_active_user
    ON mobile_sessions(user_id) WHERE revoked_at IS NULL;
CREATE INDEX IF NOT EXISTS mobile_sessions_expiry ON mobile_sessions(expires_at);

CREATE TABLE IF NOT EXISTS mobile_refresh_tokens (
    digest text PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES mobile_sessions(id) ON DELETE CASCADE,
    used_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS mobile_refresh_current
    ON mobile_refresh_tokens(session_id) WHERE used_at IS NULL;
CREATE INDEX IF NOT EXISTS mobile_refresh_family ON mobile_refresh_tokens(session_id);

CREATE OR REPLACE FUNCTION revoke_mobile_on_user_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.password_hash IS DISTINCT FROM NEW.password_hash
       OR OLD.login IS DISTINCT FROM NEW.login
       OR OLD.is_fired IS DISTINCT FROM NEW.is_fired
       OR OLD.mobile_access_blocked IS DISTINCT FROM NEW.mobile_access_blocked
       OR OLD.position IS DISTINCT FROM NEW.position
       OR OLD.restaurant_key IS DISTINCT FROM NEW.restaurant_key
       OR OLD.is_admin IS DISTINCT FROM NEW.is_admin
       OR OLD.is_super_admin IS DISTINCT FROM NEW.is_super_admin
       OR to_jsonb(OLD.permissions) IS DISTINCT FROM to_jsonb(NEW.permissions) THEN
        UPDATE mobile_sessions SET revoked_at=clock_timestamp()
        WHERE user_id=NEW.user_id AND revoked_at IS NULL;
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS mobile_revoke_user_change ON users;
CREATE TRIGGER mobile_revoke_user_change
AFTER UPDATE OF password_hash,login,is_fired,mobile_access_blocked,position,restaurant_key,is_admin,is_super_admin,permissions
ON users FOR EACH ROW EXECUTE FUNCTION revoke_mobile_on_user_change();

CREATE OR REPLACE FUNCTION revoke_mobile_on_territory_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.territory_manager_id IS DISTINCT FROM NEW.territory_manager_id THEN
        PERFORM user_id FROM users WHERE user_id IN (OLD.territory_manager_id,NEW.territory_manager_id)
        ORDER BY user_id FOR UPDATE;
        UPDATE mobile_sessions SET revoked_at=clock_timestamp()
        WHERE user_id IN (OLD.territory_manager_id,NEW.territory_manager_id) AND revoked_at IS NULL;
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS mobile_revoke_territory_change ON restaurants;
CREATE TRIGGER mobile_revoke_territory_change
AFTER UPDATE OF territory_manager_id ON restaurants
FOR EACH ROW EXECUTE FUNCTION revoke_mobile_on_territory_change();
