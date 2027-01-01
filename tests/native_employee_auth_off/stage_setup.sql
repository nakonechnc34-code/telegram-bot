REVOKE TEMP ON DATABASE postgres FROM PUBLIC;
CREATE TABLE public.users(user_id bigint PRIMARY KEY,login text,full_name text,position text,
 is_admin bool,is_super_admin bool,is_fired bool,is_blocked bool,permissions jsonb,
 restaurant_key text,additional_restaurant_keys text[],office_employee bool,password_hash text);
CREATE TABLE public.web_sessions(token text);
INSERT INTO public.web_sessions VALUES ('legacy-only');
CREATE SCHEMA central_pilot;
CREATE TABLE central_pilot.owner_binding(active bool);
INSERT INTO central_pilot.owner_binding VALUES(true);
CREATE TABLE central_pilot.web_sessions(token text);
CREATE FUNCTION central_pilot.fake_owner_revoke() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RETURN NULL; END $$;
CREATE TRIGGER central_pilot_owner_revoke AFTER UPDATE ON public.users FOR EACH ROW EXECUTE FUNCTION central_pilot.fake_owner_revoke();
INSERT INTO public.users VALUES (1,'ADM01','owner','owner',true,true,false,false,'{}',NULL,ARRAY[]::text[],false,'synthetic-only');
