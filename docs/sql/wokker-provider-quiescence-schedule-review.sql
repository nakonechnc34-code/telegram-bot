-- REVIEW-ONLY: reuses existing News binding; separate owner-approved role,
-- isolated backup/restore and old/new cutover. Never a startup migration.
BEGIN;
CREATE ROLE wokker_provider_schedule_definer NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOCREATEDB NOREPLICATION;
GRANT USAGE ON SCHEMA wokker_provider_quiescence_review TO wokker_provider_schedule_definer;
GRANT SELECT,UPDATE(state) ON wokker_provider_quiescence_review.gate TO wokker_provider_schedule_definer;
GRANT SELECT,INSERT,UPDATE(state) ON wokker_provider_quiescence_review.permit TO wokker_provider_schedule_definer;
CREATE POLICY provider_schedule_gate_actor ON wokker_provider_quiescence_review.gate
  FOR ALL TO wokker_provider_schedule_definer USING(true) WITH CHECK(true);
CREATE POLICY provider_schedule_permit_actor ON wokker_provider_quiescence_review.permit
  FOR ALL TO wokker_provider_schedule_definer USING(true) WITH CHECK(true);
GRANT EXECUTE ON FUNCTION wokker_provider_quiescence_review.reserve(uuid,uuid,uuid,uuid,text),
  wokker_provider_quiescence_review.finish(uuid,uuid,uuid,uuid,text) TO wokker_provider_schedule_definer;
GRANT SELECT ON wokker_provider_quiescence_review.news_binding TO wokker_provider_schedule_definer;
CREATE POLICY provider_schedule_binding_reader ON wokker_provider_quiescence_review.news_binding
  FOR SELECT TO wokker_provider_schedule_definer USING(true);

CREATE FUNCTION wokker_provider_quiescence_review.schedule_reserve(s uuid,g uuid,o uuid,t uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
  IF NOT EXISTS(SELECT 1 FROM wokker_provider_quiescence_review.news_binding
      WHERE singleton AND scope=s AND generation=g) THEN RETURN false; END IF;
  RETURN wokker_provider_quiescence_review.reserve(s,g,o,t,'fcm_schedule');
END $$;
CREATE FUNCTION wokker_provider_quiescence_review.schedule_finish(s uuid,g uuid,o uuid,t uuid,outcome text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
  IF NOT EXISTS(SELECT 1 FROM wokker_provider_quiescence_review.news_binding
      WHERE singleton AND scope=s AND generation=g) THEN RETURN false; END IF;
  IF NOT EXISTS(SELECT 1 FROM wokker_provider_quiescence_review.permit
      WHERE scope=s AND generation=g AND owner_id=o AND token=t AND lane='fcm_schedule') THEN RETURN false; END IF;
  RETURN wokker_provider_quiescence_review.finish(s,g,o,t,outcome);
END $$;
ALTER FUNCTION wokker_provider_quiescence_review.schedule_reserve(uuid,uuid,uuid,uuid) OWNER TO wokker_provider_schedule_definer;
ALTER FUNCTION wokker_provider_quiescence_review.schedule_finish(uuid,uuid,uuid,uuid,text) OWNER TO wokker_provider_schedule_definer;
REVOKE ALL ON FUNCTION wokker_provider_quiescence_review.schedule_reserve(uuid,uuid,uuid,uuid),
  wokker_provider_quiescence_review.schedule_finish(uuid,uuid,uuid,uuid,text) FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_provider_quiescence_review TO wokker_push_schedule_sender;
GRANT EXECUTE ON FUNCTION wokker_provider_quiescence_review.schedule_reserve(uuid,uuid,uuid,uuid),
  wokker_provider_quiescence_review.schedule_finish(uuid,uuid,uuid,uuid,text) TO wokker_push_schedule_sender;
-- No binding, provider, or runtime flag is provisioned here.
COMMIT;
