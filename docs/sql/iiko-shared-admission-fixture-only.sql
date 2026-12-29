-- Disposable isolated fixture ONLY, no production provisioning.
CREATE TABLE public.iiko_shared_fixture_account (
 account uuid PRIMARY KEY, revision uuid NOT NULL, active boolean NOT NULL DEFAULT TRUE,
 owner uuid, request uuid, lease_until timestamptz,
 observed_at timestamptz NOT NULL DEFAULT '-infinity',
 not_before timestamptz NOT NULL DEFAULT '-infinity',
 held boolean NOT NULL DEFAULT FALSE,
 CHECK((owner IS NULL AND request IS NULL AND lease_until IS NULL)
    OR (owner IS NOT NULL AND request IS NOT NULL AND lease_until IS NOT NULL))
);
CREATE TABLE public.iiko_shared_fixture_method (
 account uuid REFERENCES public.iiko_shared_fixture_account(account),
 bucket text NOT NULL,
 not_before timestamptz NOT NULL DEFAULT '-infinity',
 PRIMARY KEY(account,bucket)
);
CREATE TABLE public.iiko_shared_fixture_attempt (
 account uuid REFERENCES public.iiko_shared_fixture_account(account),
 request uuid NOT NULL,owner uuid NOT NULL,lane text NOT NULL,method text NOT NULL,
 state text NOT NULL CHECK(state IN ('claimed','complete','limited','uncertain')),
 limited_recorded boolean NOT NULL DEFAULT FALSE,
 PRIMARY KEY(account,request), UNIQUE(account,owner)
);
ALTER TABLE public.iiko_shared_fixture_account ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.iiko_shared_fixture_method ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.iiko_shared_fixture_attempt ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.iiko_shared_fixture_account,public.iiko_shared_fixture_method,public.iiko_shared_fixture_attempt FROM PUBLIC;
