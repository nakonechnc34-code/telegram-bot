-- Staged migration: activate only together with updated session readers/writers.
-- Existing web tokens are URL-safe ASCII; the colon prefix distinguishes hashes.
-- PostgreSQL SHA-256 is built in; no extension installation is required.
LOCK TABLE web_sessions IN ACCESS EXCLUSIVE MODE;
UPDATE web_sessions
SET token = 'sha256:' || encode(sha256(convert_to(token, 'UTF8')), 'hex')
WHERE token !~ '^sha256:[0-9a-f]{64}$';
-- Preserve user_id and last_used_at. Re-running the migration is idempotent.
