-- STAGED DESIGN ONLY: separate Vendor V2 schema/roles; never apply to production.
-- No V1 objects, grants, data, source, scheduler or activation are changed.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='2s';
SET LOCAL statement_timeout='30s';
DO $$
BEGIN
 IF current_database()<>'postgres' OR session_user<>'postgres' OR current_user<>'postgres'
    OR current_setting('server_version_num')::integer NOT BETWEEN 170000 AND 179999
    OR NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolcreaterole AND rolbypassrls AND NOT rolsuper)
 THEN RAISE EXCEPTION 'Vendor V2: wrong operator or database'; END IF;
 IF EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='wokker_vendor_v2')
    OR EXISTS(SELECT 1 FROM pg_roles WHERE rolname IN ('wokker_vendor_v2_storage','wokker_vendor_v2_runtime'))
 THEN RAISE EXCEPTION 'Vendor V2: unexpected existing schema or role'; END IF;
END $$;
CREATE ROLE wokker_vendor_v2_storage NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
CREATE ROLE wokker_vendor_v2_runtime LOGIN PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
GRANT wokker_vendor_v2_storage TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres;
CREATE SCHEMA wokker_vendor_v2 AUTHORIZATION wokker_vendor_v2_storage;
SET LOCAL ROLE wokker_vendor_v2_storage;
REVOKE ALL ON SCHEMA wokker_vendor_v2 FROM PUBLIC;
CREATE TABLE wokker_vendor_v2.control(
 singleton boolean PRIMARY KEY CHECK(singleton), owner_id bigint NOT NULL CHECK(owner_id>0),
 generation uuid NOT NULL UNIQUE, scope_sha text NOT NULL CHECK(scope_sha ~ '^[0-9a-f]{64}$'),
 route_sha text NOT NULL CHECK(route_sha ~ '^[0-9a-f]{64}$'),
 legacy_seal_sha text NOT NULL CHECK(legacy_seal_sha ~ '^[0-9a-f]{64}$'),
 boundary timestamptz NOT NULL, until_at timestamptz NOT NULL CHECK(until_at>boundary),
 UNIQUE(owner_id,generation,scope_sha,route_sha)
);
CREATE TABLE wokker_vendor_v2.route(
 route_key text PRIMARY KEY CHECK(route_key ~ '^[a-z0-9_]{1,32}$'),
 revision uuid NOT NULL UNIQUE, chat_id bigint NOT NULL CHECK(chat_id<0),
 topic_id integer NOT NULL CHECK(topic_id>0), UNIQUE(route_key,revision), UNIQUE(route_key,revision,chat_id,topic_id),
 UNIQUE(chat_id,topic_id)
);
CREATE TABLE wokker_vendor_v2.storage_receipt(
 snapshot_sha text PRIMARY KEY CHECK(snapshot_sha ~ '^[0-9a-f]{64}$'),
 owner_id bigint NOT NULL, generation uuid NOT NULL, scope_sha text NOT NULL, route_sha text NOT NULL,
 observed_at timestamptz NOT NULL UNIQUE, expires_at timestamptz NOT NULL,
 visible_total integer NOT NULL CHECK(visible_total BETWEEN 1 AND 2000),
 legacy_matches integer NOT NULL CHECK(legacy_matches BETWEEN 0 AND visible_total),
 CHECK(expires_at>observed_at AND expires_at<=observed_at+interval '5 minutes'),
 FOREIGN KEY(owner_id,generation,scope_sha,route_sha) REFERENCES wokker_vendor_v2.control(owner_id,generation,scope_sha,route_sha)
);
CREATE TABLE wokker_vendor_v2.observation(
 review_hash text PRIMARY KEY CHECK(review_hash ~ '^[0-9a-f]{64}$'),
 route_key text NOT NULL, revision uuid NOT NULL, rating smallint NOT NULL CHECK(rating BETWEEN 1 AND 5),
 display_day date NOT NULL, first_seen timestamptz NOT NULL,
 FOREIGN KEY(route_key,revision) REFERENCES wokker_vendor_v2.route(route_key,revision)
);
CREATE TABLE wokker_vendor_v2.presence(
 snapshot_sha text REFERENCES wokker_vendor_v2.storage_receipt(snapshot_sha),
 review_hash text REFERENCES wokker_vendor_v2.observation(review_hash),
 proof_sha text NOT NULL CHECK(proof_sha ~ '^[0-9a-f]{64}$'),
 proof_state text NOT NULL CHECK(proof_state IN ('visible','absent','unverified')),
 checked_at timestamptz NOT NULL,
 PRIMARY KEY(snapshot_sha,review_hash)
);
CREATE TABLE wokker_vendor_v2.claim(
 review_hash text PRIMARY KEY REFERENCES wokker_vendor_v2.observation(review_hash),
 snapshot_sha text NOT NULL, route_key text NOT NULL, revision uuid NOT NULL,
 chat_id bigint NOT NULL, topic_id integer NOT NULL,
 proof_sha text NOT NULL CHECK(proof_sha ~ '^[0-9a-f]{64}$'),
 ticket_sha text NOT NULL CHECK(ticket_sha ~ '^[0-9a-f]{64}$'), claimed_at timestamptz NOT NULL,
 FOREIGN KEY(snapshot_sha,review_hash) REFERENCES wokker_vendor_v2.presence(snapshot_sha,review_hash),
 FOREIGN KEY(route_key,revision,chat_id,topic_id) REFERENCES wokker_vendor_v2.route(route_key,revision,chat_id,topic_id),
 UNIQUE(review_hash,chat_id,topic_id)
);
CREATE TABLE wokker_vendor_v2.delivery_result(
 review_hash text PRIMARY KEY REFERENCES wokker_vendor_v2.claim(review_hash),
 state text NOT NULL CHECK(state IN ('confirmed','unconfirmed')),
 chat_id bigint, topic_id integer, message_id bigint, recorded_at timestamptz NOT NULL,
 CHECK((state='confirmed' AND chat_id IS NOT NULL AND topic_id IS NOT NULL AND message_id IS NOT NULL AND message_id>0)
    OR (state='unconfirmed' AND chat_id IS NULL AND topic_id IS NULL AND message_id IS NULL)),
 FOREIGN KEY(review_hash,chat_id,topic_id) REFERENCES wokker_vendor_v2.claim(review_hash,chat_id,topic_id)
);
-- Separate V2 source authority and full witness storage. No active seed.
CREATE TABLE wokker_vendor_v2.source_authority(
 singleton boolean PRIMARY KEY CHECK(singleton), source_generation uuid NOT NULL,
 source_binding uuid NOT NULL, source_mapping uuid NOT NULL, proof_epoch uuid NOT NULL,
 route_map_sha text NOT NULL CHECK(route_map_sha ~ '^[0-9a-f]{64}
BEGIN
 FOREACH t IN ARRAY ARRAY['control','route','storage_receipt','observation','presence','claim','delivery_result','source_authority','source_route','full_source_receipt','source_witness','source_presence'] LOOP
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('REVOKE ALL ON TABLE wokker_vendor_v2.%I FROM PUBLIC',t);
  IF t IN ('control','route','source_authority','source_route') THEN
   EXECUTE format('CREATE POLICY scope_read ON wokker_vendor_v2.%I FOR SELECT TO wokker_vendor_v2_runtime USING(true)',t);
   EXECUTE format('CREATE POLICY operator_seed ON wokker_vendor_v2.%I FOR INSERT TO wokker_vendor_v2_storage WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  ELSE
   EXECUTE format('CREATE POLICY scoped_runtime ON wokker_vendor_v2.%I TO wokker_vendor_v2_runtime USING(true) WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT,INSERT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  END IF;
 END LOOP;
END $$;
GRANT USAGE ON SCHEMA wokker_vendor_v2 TO wokker_vendor_v2_runtime;
RESET ROLE;
REVOKE wokker_vendor_v2_storage FROM postgres GRANTED BY postgres;
COMMIT;
),
 sign_key_sha text NOT NULL CHECK(sign_key_sha ~ '^[0-9a-f]{64}
BEGIN
 FOREACH t IN ARRAY ARRAY['control','route','storage_receipt','observation','presence','claim','delivery_result'] LOOP
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('REVOKE ALL ON TABLE wokker_vendor_v2.%I FROM PUBLIC',t);
  IF t IN ('control','route') THEN
   EXECUTE format('CREATE POLICY scope_read ON wokker_vendor_v2.%I FOR SELECT TO wokker_vendor_v2_runtime USING(true)',t);
   EXECUTE format('CREATE POLICY operator_seed ON wokker_vendor_v2.%I FOR INSERT TO wokker_vendor_v2_storage WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  ELSE
   EXECUTE format('CREATE POLICY scoped_runtime ON wokker_vendor_v2.%I TO wokker_vendor_v2_runtime USING(true) WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT,INSERT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  END IF;
 END LOOP;
END $$;
GRANT USAGE ON SCHEMA wokker_vendor_v2 TO wokker_vendor_v2_runtime;
RESET ROLE;
REVOKE wokker_vendor_v2_storage FROM postgres GRANTED BY postgres;
COMMIT;
)
);
CREATE TABLE wokker_vendor_v2.source_route(
 restaurant_key text PRIMARY KEY CHECK(length(restaurant_key) BETWEEN 1 AND 100),
 route_key text NOT NULL, revision uuid NOT NULL,
 FOREIGN KEY(route_key,revision) REFERENCES wokker_vendor_v2.route(route_key,revision), UNIQUE(restaurant_key,route_key,revision)
);
CREATE TABLE wokker_vendor_v2.full_source_receipt(
 snapshot_sha text PRIMARY KEY REFERENCES wokker_vendor_v2.storage_receipt(snapshot_sha),
 source_snapshot_sha text NOT NULL UNIQUE CHECK(source_snapshot_sha ~ '^[0-9a-f]{64}
BEGIN
 FOREACH t IN ARRAY ARRAY['control','route','storage_receipt','observation','presence','claim','delivery_result'] LOOP
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('REVOKE ALL ON TABLE wokker_vendor_v2.%I FROM PUBLIC',t);
  IF t IN ('control','route') THEN
   EXECUTE format('CREATE POLICY scope_read ON wokker_vendor_v2.%I FOR SELECT TO wokker_vendor_v2_runtime USING(true)',t);
   EXECUTE format('CREATE POLICY operator_seed ON wokker_vendor_v2.%I FOR INSERT TO wokker_vendor_v2_storage WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  ELSE
   EXECUTE format('CREATE POLICY scoped_runtime ON wokker_vendor_v2.%I TO wokker_vendor_v2_runtime USING(true) WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT,INSERT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  END IF;
 END LOOP;
END $$;
GRANT USAGE ON SCHEMA wokker_vendor_v2 TO wokker_vendor_v2_runtime;
RESET ROLE;
REVOKE wokker_vendor_v2_storage FROM postgres GRANTED BY postgres;
COMMIT;
),
 partial_proof_sha text NOT NULL CHECK(partial_proof_sha ~ '^[0-9a-f]{64}
BEGIN
 FOREACH t IN ARRAY ARRAY['control','route','storage_receipt','observation','presence','claim','delivery_result'] LOOP
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('REVOKE ALL ON TABLE wokker_vendor_v2.%I FROM PUBLIC',t);
  IF t IN ('control','route') THEN
   EXECUTE format('CREATE POLICY scope_read ON wokker_vendor_v2.%I FOR SELECT TO wokker_vendor_v2_runtime USING(true)',t);
   EXECUTE format('CREATE POLICY operator_seed ON wokker_vendor_v2.%I FOR INSERT TO wokker_vendor_v2_storage WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  ELSE
   EXECUTE format('CREATE POLICY scoped_runtime ON wokker_vendor_v2.%I TO wokker_vendor_v2_runtime USING(true) WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT,INSERT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  END IF;
 END LOOP;
END $$;
GRANT USAGE ON SCHEMA wokker_vendor_v2 TO wokker_vendor_v2_runtime;
RESET ROLE;
REVOKE wokker_vendor_v2_storage FROM postgres GRANTED BY postgres;
COMMIT;
),
 legacy_matches integer NOT NULL CHECK(legacy_matches>=0),
 qualified_count integer NOT NULL CHECK(qualified_count>=0),
 unqualified_count integer NOT NULL CHECK(unqualified_count>=0),
 CHECK(legacy_matches+qualified_count+unqualified_count BETWEEN 1 AND 2000)
);
CREATE TABLE wokker_vendor_v2.source_witness(
 review_hash text PRIMARY KEY CHECK(review_hash ~ '^[0-9a-f]{64}
BEGIN
 FOREACH t IN ARRAY ARRAY['control','route','storage_receipt','observation','presence','claim','delivery_result'] LOOP
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('REVOKE ALL ON TABLE wokker_vendor_v2.%I FROM PUBLIC',t);
  IF t IN ('control','route') THEN
   EXECUTE format('CREATE POLICY scope_read ON wokker_vendor_v2.%I FOR SELECT TO wokker_vendor_v2_runtime USING(true)',t);
   EXECUTE format('CREATE POLICY operator_seed ON wokker_vendor_v2.%I FOR INSERT TO wokker_vendor_v2_storage WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  ELSE
   EXECUTE format('CREATE POLICY scoped_runtime ON wokker_vendor_v2.%I TO wokker_vendor_v2_runtime USING(true) WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT,INSERT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  END IF;
 END LOOP;
END $$;
GRANT USAGE ON SCHEMA wokker_vendor_v2 TO wokker_vendor_v2_runtime;
RESET ROLE;
REVOKE wokker_vendor_v2_storage FROM postgres GRANTED BY postgres;
COMMIT;
),
 restaurant_key text NOT NULL REFERENCES wokker_vendor_v2.source_route(restaurant_key),
 route_key text NOT NULL, revision uuid NOT NULL, rating smallint NOT NULL CHECK(rating BETWEEN 1 AND 5),
 display_day date NOT NULL, witness_sha text NOT NULL CHECK(witness_sha ~ '^[0-9a-f]{64}
BEGIN
 FOREACH t IN ARRAY ARRAY['control','route','storage_receipt','observation','presence','claim','delivery_result'] LOOP
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('REVOKE ALL ON TABLE wokker_vendor_v2.%I FROM PUBLIC',t);
  IF t IN ('control','route') THEN
   EXECUTE format('CREATE POLICY scope_read ON wokker_vendor_v2.%I FOR SELECT TO wokker_vendor_v2_runtime USING(true)',t);
   EXECUTE format('CREATE POLICY operator_seed ON wokker_vendor_v2.%I FOR INSERT TO wokker_vendor_v2_storage WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  ELSE
   EXECUTE format('CREATE POLICY scoped_runtime ON wokker_vendor_v2.%I TO wokker_vendor_v2_runtime USING(true) WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT,INSERT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  END IF;
 END LOOP;
END $$;
GRANT USAGE ON SCHEMA wokker_vendor_v2 TO wokker_vendor_v2_runtime;
RESET ROLE;
REVOKE wokker_vendor_v2_storage FROM postgres GRANTED BY postgres;
COMMIT;
),
 short_order_ref text NOT NULL CHECK(short_order_ref ~ '^[0-9a-f]{64}
BEGIN
 FOREACH t IN ARRAY ARRAY['control','route','storage_receipt','observation','presence','claim','delivery_result'] LOOP
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('REVOKE ALL ON TABLE wokker_vendor_v2.%I FROM PUBLIC',t);
  IF t IN ('control','route') THEN
   EXECUTE format('CREATE POLICY scope_read ON wokker_vendor_v2.%I FOR SELECT TO wokker_vendor_v2_runtime USING(true)',t);
   EXECUTE format('CREATE POLICY operator_seed ON wokker_vendor_v2.%I FOR INSERT TO wokker_vendor_v2_storage WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  ELSE
   EXECUTE format('CREATE POLICY scoped_runtime ON wokker_vendor_v2.%I TO wokker_vendor_v2_runtime USING(true) WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT,INSERT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  END IF;
 END LOOP;
END $$;
GRANT USAGE ON SCHEMA wokker_vendor_v2 TO wokker_vendor_v2_runtime;
RESET ROLE;
REVOKE wokker_vendor_v2_storage FROM postgres GRANTED BY postgres;
COMMIT;
),
 first_storage_sha text NOT NULL REFERENCES wokker_vendor_v2.full_source_receipt(snapshot_sha),
 stored_observed_at timestamptz NOT NULL,
 FOREIGN KEY(route_key,revision) REFERENCES wokker_vendor_v2.route(route_key,revision),
 FOREIGN KEY(restaurant_key,route_key,revision) REFERENCES wokker_vendor_v2.source_route(restaurant_key,route_key,revision)
);
CREATE TABLE wokker_vendor_v2.source_presence(
 snapshot_sha text REFERENCES wokker_vendor_v2.full_source_receipt(snapshot_sha),
 review_hash text REFERENCES wokker_vendor_v2.source_witness(review_hash),
 classification text NOT NULL CHECK(classification IN ('known_v2','new_marker','unqualified_witness')),
 marker_first_seen timestamptz, marker_checked_at timestamptz,
 marker_proof_sha text CHECK(marker_proof_sha ~ '^[0-9a-f]{64}
BEGIN
 FOREACH t IN ARRAY ARRAY['control','route','storage_receipt','observation','presence','claim','delivery_result'] LOOP
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('REVOKE ALL ON TABLE wokker_vendor_v2.%I FROM PUBLIC',t);
  IF t IN ('control','route') THEN
   EXECUTE format('CREATE POLICY scope_read ON wokker_vendor_v2.%I FOR SELECT TO wokker_vendor_v2_runtime USING(true)',t);
   EXECUTE format('CREATE POLICY operator_seed ON wokker_vendor_v2.%I FOR INSERT TO wokker_vendor_v2_storage WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  ELSE
   EXECUTE format('CREATE POLICY scoped_runtime ON wokker_vendor_v2.%I TO wokker_vendor_v2_runtime USING(true) WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT,INSERT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  END IF;
 END LOOP;
END $$;
GRANT USAGE ON SCHEMA wokker_vendor_v2 TO wokker_vendor_v2_runtime;
RESET ROLE;
REVOKE wokker_vendor_v2_storage FROM postgres GRANTED BY postgres;
COMMIT;
),
 marker_state text CHECK(marker_state IN ('visible','absent','unverified')),
 marker_reason text CHECK(marker_reason IN ('layout_unverified','comment_changed','scan_budget','proof_budget')),
 CHECK((marker_first_seen IS NULL AND marker_checked_at IS NULL AND marker_proof_sha IS NULL AND marker_state IS NULL AND marker_reason IS NULL)
 OR (marker_first_seen IS NOT NULL AND marker_checked_at IS NOT NULL AND marker_proof_sha IS NOT NULL AND marker_state IS NOT NULL
     AND marker_first_seen<=marker_checked_at AND ((marker_state='unverified' AND marker_reason IS NOT NULL) OR (marker_state IN ('visible','absent') AND marker_reason IS NULL)))),
 PRIMARY KEY(snapshot_sha,review_hash)
);
DO $
DECLARE t text;
BEGIN
 FOREACH t IN ARRAY ARRAY['control','route','storage_receipt','observation','presence','claim','delivery_result'] LOOP
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE wokker_vendor_v2.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('REVOKE ALL ON TABLE wokker_vendor_v2.%I FROM PUBLIC',t);
  IF t IN ('control','route') THEN
   EXECUTE format('CREATE POLICY scope_read ON wokker_vendor_v2.%I FOR SELECT TO wokker_vendor_v2_runtime USING(true)',t);
   EXECUTE format('CREATE POLICY operator_seed ON wokker_vendor_v2.%I FOR INSERT TO wokker_vendor_v2_storage WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  ELSE
   EXECUTE format('CREATE POLICY scoped_runtime ON wokker_vendor_v2.%I TO wokker_vendor_v2_runtime USING(true) WITH CHECK(true)',t);
   EXECUTE format('GRANT SELECT,INSERT ON TABLE wokker_vendor_v2.%I TO wokker_vendor_v2_runtime',t);
  END IF;
 END LOOP;
END $$;
GRANT USAGE ON SCHEMA wokker_vendor_v2 TO wokker_vendor_v2_runtime;
RESET ROLE;
REVOKE wokker_vendor_v2_storage FROM postgres GRANTED BY postgres;
COMMIT;
