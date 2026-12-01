-- Expand the shared counter scopes without discarding existing limits.
ALTER TABLE login_rate_limits DROP CONSTRAINT IF EXISTS login_rate_limits_scope_check;
ALTER TABLE login_rate_limits ADD CONSTRAINT login_rate_limits_scope_check
    CHECK (scope IN ('ip', 'account', 'ip_account'));
