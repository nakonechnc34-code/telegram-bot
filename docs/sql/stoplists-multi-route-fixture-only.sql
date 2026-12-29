-- Disposable multi-route rehearsal only. Never apply to production or startup.
-- Owner pre-provisions exact authority. Scheduler cannot create/change grants.
CREATE TABLE public.stoplists_multi_fixture_source (
    singleton boolean PRIMARY KEY CHECK(singleton),
    authority text NOT NULL CHECK(authority ~ '^[0-9a-f]{64}$')
);
CREATE TABLE public.stoplists_multi_fixture_routes (
    route_id uuid PRIMARY KEY,
    authority text NOT NULL CHECK(authority ~ '^[0-9a-f]{64}$'),
    enabled boolean NOT NULL DEFAULT false,
    valid_until timestamptz NOT NULL,
    revoked boolean NOT NULL DEFAULT false,
    CHECK(NOT (enabled AND revoked))
);
CREATE FUNCTION public.stoplists_multi_fixture_revocation() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN
    IF NEW.route_id<>OLD.route_id OR NEW.authority<>OLD.authority OR NEW.valid_until<>OLD.valid_until
        OR OLD.revoked AND NOT NEW.revoked THEN
        RAISE EXCEPTION 'immutable fixture route grant';
    END IF;
    IF OLD.enabled AND NOT NEW.enabled THEN NEW.revoked:=true; END IF;
    IF NEW.enabled AND NEW.revoked THEN RAISE EXCEPTION 'revoked fixture route'; END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER stoplists_multi_fixture_revocation BEFORE UPDATE ON public.stoplists_multi_fixture_routes
    FOR EACH ROW EXECUTE FUNCTION public.stoplists_multi_fixture_revocation();
CREATE TABLE public.stoplists_multi_fixture_bindings (
    outbox_id uuid PRIMARY KEY REFERENCES public.stoplists_outbox_draft(id),
    route_id uuid NOT NULL REFERENCES public.stoplists_multi_fixture_routes(route_id)
);
CREATE TABLE public.stoplists_multi_fixture_poll (
    singleton boolean PRIMARY KEY CHECK(singleton),
    next_due timestamptz NOT NULL,
    claim_token uuid,
    lease_until timestamptz,
    CHECK((claim_token IS NULL)=(lease_until IS NULL))
);
CREATE TABLE public.stoplists_multi_fixture_state (
    organization_id uuid NOT NULL,
    group_id uuid NOT NULL,
    state_json text NOT NULL,
    PRIMARY KEY (organization_id,group_id)
);
ALTER TABLE public.stoplists_multi_fixture_source ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.stoplists_multi_fixture_routes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.stoplists_multi_fixture_state ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.stoplists_multi_fixture_bindings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.stoplists_multi_fixture_poll ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.stoplists_multi_fixture_source,public.stoplists_multi_fixture_routes,
    public.stoplists_multi_fixture_state,public.stoplists_multi_fixture_bindings,public.stoplists_multi_fixture_poll FROM PUBLIC;
-- Owner-only disposable local test. No production role, policy or grant.
