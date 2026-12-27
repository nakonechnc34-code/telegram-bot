-- Separate manual installation; flag defaults OFF. Runtime role and exact
-- RLS policies are commissioned separately after a read-only role check.
BEGIN;
CREATE TABLE public.wokker_post_limit_config (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    key_fingerprint text NOT NULL CHECK (key_fingerprint ~ '^[0-9a-f]{64}$'),
    requests_per_minute integer NOT NULL CHECK (requests_per_minute BETWEEN 1 AND 10000)
);
CREATE TABLE public.wokker_post_attempts (
    bucket text PRIMARY KEY CHECK (bucket ~ '^[0-9a-f]{64}$'),
    attempted_at timestamptz[] NOT NULL DEFAULT '{}' CHECK (cardinality(attempted_at)<=10000),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX wokker_post_attempts_expiry ON public.wokker_post_attempts(updated_at);
REVOKE ALL ON public.wokker_post_limit_config, public.wokker_post_attempts FROM PUBLIC;
ALTER TABLE public.wokker_post_limit_config ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.wokker_post_limit_config FORCE ROW LEVEL SECURITY;
ALTER TABLE public.wokker_post_attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.wokker_post_attempts FORCE ROW LEVEL SECURITY;
COMMIT;
