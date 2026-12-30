-- Synthetic shared-admission store for actual GateCore; not production DDL.
DO $$ BEGIN
 IF current_database()<>'wokker_iiko_kernel_fixture' THEN RAISE EXCEPTION 'fixture only'; END IF;
END $$;
CREATE TABLE public.iiko_shared_fixture_account(
 account uuid PRIMARY KEY,revision uuid NOT NULL,active boolean NOT NULL,
 owner uuid,request uuid,lease_until timestamptz,observed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 not_before timestamptz NOT NULL DEFAULT '-infinity',held boolean NOT NULL DEFAULT false
);
CREATE TABLE public.iiko_shared_fixture_method(
 account uuid,bucket text,not_before timestamptz NOT NULL DEFAULT '-infinity',PRIMARY KEY(account,bucket)
);
CREATE TABLE public.iiko_shared_fixture_attempt(
 account uuid,request uuid,owner uuid NOT NULL,lane text NOT NULL,method text NOT NULL,
 state text NOT NULL,limited_recorded boolean NOT NULL DEFAULT false,PRIMARY KEY(account,request)
);
REVOKE ALL ON public.iiko_shared_fixture_account,public.iiko_shared_fixture_method,public.iiko_shared_fixture_attempt FROM PUBLIC;
GRANT SELECT,UPDATE ON public.iiko_shared_fixture_account,public.iiko_shared_fixture_method TO wokker_iiko_kernel_writer;
GRANT SELECT,UPDATE,INSERT ON public.iiko_shared_fixture_attempt TO wokker_iiko_kernel_writer;
