-- Disposable fixture only, NOT production startup or migration.
CREATE TABLE public.stoplists_runtime_fixture_owner (
 singleton boolean PRIMARY KEY CHECK(singleton),
 route_id uuid NOT NULL,
 authority text NOT NULL CHECK(authority ~ '^[0-9a-f]{64}$')
);
CREATE TABLE public.stoplists_runtime_fixture_state (
 organization_id uuid NOT NULL,
 group_id uuid NOT NULL,
 state_json text NOT NULL,
 PRIMARY KEY(organization_id,group_id)
);
ALTER TABLE public.stoplists_runtime_fixture_owner ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.stoplists_runtime_fixture_state ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.stoplists_runtime_fixture_owner,public.stoplists_runtime_fixture_state FROM PUBLIC;
