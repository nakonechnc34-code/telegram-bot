-- REVIEW-ONLY primitive. Not a startup migration; no runtime grants.
BEGIN;
CREATE SCHEMA wokker_provider_quiescence_review;
REVOKE ALL ON SCHEMA wokker_provider_quiescence_review FROM PUBLIC;
CREATE TABLE wokker_provider_quiescence_review.gate (
    scope uuid PRIMARY KEY,
    generation uuid NOT NULL,
    state text NOT NULL CHECK(state IN ('open','draining','blocked'))
);
CREATE TABLE wokker_provider_quiescence_review.permit (
    token uuid PRIMARY KEY,
    scope uuid NOT NULL REFERENCES wokker_provider_quiescence_review.gate(scope),
    generation uuid NOT NULL,
    owner_id uuid NOT NULL,
    lane text NOT NULL CHECK(lane IN ('fcm','fcm_news','fcm_schedule','ios','smtp')),
    state text NOT NULL CHECK(state IN ('active','terminal','unknown'))
);
ALTER TABLE wokker_provider_quiescence_review.gate ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_provider_quiescence_review.gate FORCE ROW LEVEL SECURITY;
ALTER TABLE wokker_provider_quiescence_review.permit ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_provider_quiescence_review.permit FORCE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_provider_quiescence_review FROM PUBLIC;

CREATE FUNCTION wokker_provider_quiescence_review.reserve(s uuid,g uuid,o uuid,t uuid,l text)
RETURNS boolean LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
    PERFORM 1 FROM wokker_provider_quiescence_review.gate
      WHERE scope=s AND generation=g AND state='open' FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    INSERT INTO wokker_provider_quiescence_review.permit(token,scope,generation,owner_id,lane,state)
      VALUES(t,s,g,o,l,'active') ON CONFLICT DO NOTHING;
    RETURN FOUND;
END $$;
CREATE FUNCTION wokker_provider_quiescence_review.begin_drain(s uuid,g uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
    UPDATE wokker_provider_quiescence_review.gate SET state='draining'
      WHERE scope=s AND generation=g AND state='open';
    RETURN FOUND;
END $$;
CREATE FUNCTION wokker_provider_quiescence_review.finish(s uuid,g uuid,o uuid,t uuid,outcome text)
RETURNS boolean LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
    IF outcome IS NULL OR outcome NOT IN ('terminal','unknown') THEN RETURN false; END IF;
    PERFORM 1 FROM wokker_provider_quiescence_review.gate
      WHERE scope=s AND generation=g FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    UPDATE wokker_provider_quiescence_review.permit SET state=outcome
      WHERE scope=s AND generation=g AND owner_id=o AND token=t AND state='active';
    IF NOT FOUND THEN RETURN false; END IF;
    IF outcome='unknown' THEN
      UPDATE wokker_provider_quiescence_review.gate SET state='blocked'
        WHERE scope=s AND generation=g;
    END IF;
    RETURN true;
END $$;
CREATE FUNCTION wokker_provider_quiescence_review.quiescent(s uuid,g uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
BEGIN
    PERFORM 1 FROM wokker_provider_quiescence_review.gate
      WHERE scope=s AND generation=g AND state='draining' FOR UPDATE;
    IF NOT FOUND THEN RETURN false; END IF;
    RETURN NOT EXISTS(SELECT 1 FROM wokker_provider_quiescence_review.permit
      WHERE scope=s AND generation=g AND state<>'terminal');
END $$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA wokker_provider_quiescence_review FROM PUBLIC;
COMMIT;
