-- OFF by default; separate approved installation and key binding required.
BEGIN;
CREATE TABLE public.wokker_login_limit_config (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    key_fingerprint text NOT NULL CHECK (key_fingerprint ~ '^[0-9a-f]{64}$')
);
CREATE TABLE public.wokker_login_attempts (
    bucket text PRIMARY KEY CHECK (bucket ~ '^[0-9a-f]{64}$'),
    attempt_ids uuid[] NOT NULL DEFAULT '{}' CHECK (cardinality(attempt_ids)<=5),
    attempted_at timestamptz[] NOT NULL DEFAULT '{}',
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (cardinality(attempt_ids)=cardinality(attempted_at))
);
CREATE INDEX wokker_login_attempts_expiry ON public.wokker_login_attempts(updated_at);
REVOKE ALL ON public.wokker_login_limit_config, public.wokker_login_attempts FROM PUBLIC;
COMMIT;
