-- Disposable isolated fixture only, NOT a production migration.
CREATE TABLE public.stoplists_multi_fixture_worker_control (
 singleton boolean PRIMARY KEY CHECK(singleton),
 contract_version integer NOT NULL CHECK(contract_version=1),
 owner_user_id bigint NOT NULL CHECK(owner_user_id>0),
 epoch uuid NOT NULL,
 enabled boolean NOT NULL DEFAULT false
);
CREATE TABLE public.stoplists_multi_fixture_worker_plans (
 id uuid PRIMARY KEY REFERENCES public.stoplists_multi_fixture_routes(route_id),
 owner_user_id bigint NOT NULL CHECK(owner_user_id>0),
 revision integer NOT NULL CHECK(revision>0),
 plan jsonb NOT NULL CHECK(jsonb_typeof(plan)='object'),
 valid_until timestamptz NOT NULL
);
ALTER TABLE public.stoplists_multi_fixture_worker_control ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.stoplists_multi_fixture_worker_plans ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.stoplists_multi_fixture_worker_control,public.stoplists_multi_fixture_worker_plans FROM PUBLIC;
-- Owner-only lab. No production role, policy, source, transport or grant.
