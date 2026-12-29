-- REVIEW-ONLY DRAFT. Do not apply to production until separately authorised.
-- No activation, sender, job, provider key, webhook or token fields.
-- Application role and owner/RLS policy must be separately verified before use.
CREATE TABLE public.stoplists_plan_drafts (
    id uuid PRIMARY KEY,
    owner_user_id bigint NOT NULL,
    revision integer NOT NULL CHECK (revision BETWEEN 1 AND 2147483647),
    plan jsonb NOT NULL CHECK (jsonb_typeof(plan) = 'object'),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX stoplists_plan_drafts_owner_updated_idx
    ON public.stoplists_plan_drafts(owner_user_id,updated_at DESC);
ALTER TABLE public.stoplists_plan_drafts ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.stoplists_plan_drafts FROM PUBLIC;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN
        REVOKE ALL ON public.stoplists_plan_drafts FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='authenticated') THEN
        REVOKE ALL ON public.stoplists_plan_drafts FROM authenticated;
    END IF;
END $$;
-- Intentionally no policies or service-role grant. Only isolated owner fixtures
-- run this draft. Production data access needs reviewed least-privilege design.
