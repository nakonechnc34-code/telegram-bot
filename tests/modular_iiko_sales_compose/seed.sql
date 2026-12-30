-- Only synthetic isolated PostgreSQL after exact #914/#920 fixtures; never production DDL.
DO $$ BEGIN
 IF current_database()<>'wokker_iiko_kernel_fixture' OR current_setting('server_version_num')::int/10000<>17 THEN
  RAISE EXCEPTION 'fixture only';
 END IF;
END $$;
REVOKE ALL ON DATABASE wokker_iiko_kernel_fixture FROM PUBLIC;
GRANT CONNECT ON DATABASE wokker_iiko_kernel_fixture TO wokker_iiko_kernel_writer,wokker_iiko_kernel_sales;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
INSERT INTO wokker_iiko_kernel_lab.account(account,revision,active)
VALUES('11111111-2222-4333-8444-555555555555','22222222-3333-4444-8555-666666666666',true);
INSERT INTO wokker_iiko_kernel_lab.plan(account,revision,restaurant,mapping,active)
VALUES('11111111-2222-4333-8444-555555555555','22222222-3333-4444-8555-666666666666','fixture_a',
       encode(sha256(convert_to('["fixture_a","Fixture Point","A1"]','UTF8')),'hex'),true);
INSERT INTO public.iiko_shared_fixture_account(account,revision,active)
VALUES('11111111-2222-4333-8444-555555555555','22222222-3333-4444-8555-666666666666',true);
INSERT INTO public.iiko_shared_fixture_method(account,bucket)
SELECT '11111111-2222-4333-8444-555555555555',bucket
FROM unnest(ARRAY['auth','dictionary','metadata','olap','attendance','availability','stoplists']) AS t(bucket);
