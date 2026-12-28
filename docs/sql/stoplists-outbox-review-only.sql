-- REVIEW-ONLY outbox lab schema. Not a production migration.
-- No activation, sender, scheduler, provider credentials or real receipts.
CREATE TABLE public.stoplists_outbox_draft (
    id uuid PRIMARY KEY,
    chat text NOT NULL CHECK(chat ~ '^-[1-9][0-9]{0,15}$'),
    topic text NOT NULL CHECK(topic ~ '^([1-9][0-9]{0,9})?$'),
    kind text NOT NULL CHECK(kind IN ('event','summary')),
    dedupe_key text NOT NULL CHECK(dedupe_key ~ '^[0-9a-f]{64}$'),
    body text NOT NULL CHECK(char_length(body) BETWEEN 1 AND 4096),
    state text NOT NULL DEFAULT 'ready' CHECK(state IN ('ready','claimed','sent','uncertain','failed')),
    attempts smallint NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 3),
    claim_token uuid,
    lease_until timestamptz,
    receipt text CHECK(receipt IS NULL OR receipt ~ '^mock:[0-9a-f]{32}$'),
    diagnostic_code text CHECK(diagnostic_code IS NULL OR diagnostic_code IN (
        'mock_not_sent','mock_delivery_unverified','mock_claim_expired')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(chat,topic,kind,dedupe_key),
    UNIQUE(id,chat,topic,kind),
    UNIQUE(chat,topic,receipt),
    CHECK((state='claimed' AND claim_token IS NOT NULL AND lease_until IS NOT NULL)
       OR (state<>'claimed' AND claim_token IS NULL AND lease_until IS NULL)),
    CHECK((state='sent')=(receipt IS NOT NULL))
);
CREATE INDEX stoplists_outbox_draft_ready_idx ON public.stoplists_outbox_draft(chat,topic,created_at,id)
    WHERE state='ready';
CREATE TABLE public.stoplists_outbox_event_keys (
    chat text NOT NULL,
    topic text NOT NULL,
    event_key text NOT NULL CHECK(event_key ~ '^[0-9a-f]{64}$'),
    outbox_id uuid NOT NULL,
    kind text NOT NULL DEFAULT 'event' CHECK(kind='event'),
    PRIMARY KEY(chat,topic,event_key),
    FOREIGN KEY(outbox_id,chat,topic,kind) REFERENCES public.stoplists_outbox_draft(id,chat,topic,kind)
);
ALTER TABLE public.stoplists_outbox_draft ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.stoplists_outbox_event_keys ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.stoplists_outbox_draft,public.stoplists_outbox_event_keys FROM PUBLIC;
DO $$
BEGIN
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='anon') THEN
   REVOKE ALL ON public.stoplists_outbox_draft,public.stoplists_outbox_event_keys FROM anon;
 END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='authenticated') THEN
   REVOKE ALL ON public.stoplists_outbox_draft,public.stoplists_outbox_event_keys FROM authenticated;
 END IF;
END $$;
-- Intentionally no policies or service-role grant. Only isolated fixture owner
-- may run lab. Production provisioning requires separate reviewed ACL/RLS DDL.
