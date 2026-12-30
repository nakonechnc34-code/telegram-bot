-- Isolated PG17 retention rehearsal ONLY. No production migration.
DO $$ BEGIN
 IF current_database()<>'wokker_iiko_kernel_fixture' OR current_setting('server_version_num')::int/10000<>17 THEN
  RAISE EXCEPTION 'fixture only';
 END IF;
 IF EXISTS(SELECT 1 FROM wokker_iiko_kernel_lab.snapshot) THEN RAISE EXCEPTION 'empty fixture only'; END IF;
END $$;
CREATE ROLE wokker_iiko_retention_gc LOGIN PASSWORD 'synthetic_gc_only' NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION NOINHERIT;
CREATE ROLE wokker_iiko_consumer_b LOGIN PASSWORD 'synthetic_consumer_b_only' NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION NOINHERIT;
SET ROLE wokker_iiko_kernel_owner;
SET search_path=pg_catalog;
REVOKE SELECT ON wokker_iiko_kernel_lab.sales_current,wokker_iiko_kernel_lab.sales_versions FROM wokker_iiko_kernel_sales;
GRANT USAGE ON SCHEMA wokker_iiko_kernel_lab TO wokker_iiko_retention_gc,wokker_iiko_consumer_b;

CREATE TABLE wokker_iiko_kernel_lab.retention_budget(
 singleton boolean PRIMARY KEY CHECK(singleton),logical_bytes bigint NOT NULL CHECK(logical_bytes BETWEEN 0 AND 536870912),
 versions bigint NOT NULL CHECK(versions BETWEEN 0 AND 65536),
 lineage_count bigint NOT NULL CHECK(lineage_count BETWEEN 0 AND 131072),
 facts_bytes bigint NOT NULL CHECK(facts_bytes BETWEEN 0 AND 536870912),
 facts_count bigint NOT NULL CHECK(facts_count BETWEEN 0 AND 262144)
);
INSERT INTO wokker_iiko_kernel_lab.retention_budget VALUES(true,0,0,0,0,0);
CREATE TABLE wokker_iiko_kernel_lab.lineage(
 account uuid,revision uuid,restaurant text,mapping text NOT NULL,business_day date,generation bigint,
 digest text NOT NULL,observed_at timestamptz NOT NULL,canonical_bytes integer NOT NULL,
 PRIMARY KEY(account,revision,restaurant,business_day,generation),
 FOREIGN KEY(account,revision,restaurant,mapping) REFERENCES wokker_iiko_kernel_lab.plan(account,revision,restaurant,mapping) 
);
CREATE TABLE wokker_iiko_kernel_lab.retired_payload(
 account uuid,revision uuid,restaurant text,business_day date,generation bigint,retired_at timestamptz NOT NULL,
 PRIMARY KEY(account,revision,restaurant,business_day,generation),
 FOREIGN KEY(account,revision,restaurant,business_day,generation)
 REFERENCES wokker_iiko_kernel_lab.lineage(account,revision,restaurant,business_day,generation)
);
CREATE TABLE wokker_iiko_kernel_lab.consumer(
 consumer uuid PRIMARY KEY,account uuid NOT NULL,revision uuid NOT NULL,restaurant text NOT NULL,mapping text NOT NULL,
 role_name name NOT NULL CHECK(role_name IN ('wokker_iiko_kernel_sales','wokker_iiko_consumer_b')),
 state text NOT NULL CHECK(state IN ('pending','active','revoked')),
 UNIQUE(account,revision,restaurant,mapping,role_name),
 UNIQUE(consumer,account,revision,restaurant,mapping),
 FOREIGN KEY(account,revision,restaurant,mapping) REFERENCES wokker_iiko_kernel_lab.plan(account,revision,restaurant,mapping)
);
CREATE TABLE wokker_iiko_kernel_lab.consumer_facts(
 consumer uuid,account uuid,revision uuid,restaurant text,mapping text NOT NULL,business_day date,generation bigint,
 digest text NOT NULL,payload jsonb NOT NULL,committed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(consumer,business_day,generation),
 FOREIGN KEY(consumer,account,revision,restaurant,mapping)
 REFERENCES wokker_iiko_kernel_lab.consumer(consumer,account,revision,restaurant,mapping),
 FOREIGN KEY(account,revision,restaurant,business_day,generation)
 REFERENCES wokker_iiko_kernel_lab.lineage(account,revision,restaurant,business_day,generation)
);
CREATE TABLE wokker_iiko_kernel_lab.checkpoint(
 consumer uuid,account uuid,revision uuid,restaurant text,mapping text NOT NULL,business_day date,
 generation bigint NOT NULL,digest text NOT NULL,acked_at timestamptz NOT NULL,
 PRIMARY KEY(consumer,business_day),
 FOREIGN KEY(consumer,account,revision,restaurant,mapping)
 REFERENCES wokker_iiko_kernel_lab.consumer(consumer,account,revision,restaurant,mapping),
 FOREIGN KEY(consumer,business_day,generation)
 REFERENCES wokker_iiko_kernel_lab.consumer_facts(consumer,business_day,generation)
);
CREATE INDEX retention_lineage_scope_day ON wokker_iiko_kernel_lab.lineage(account,revision,restaurant,business_day,generation);
CREATE INDEX retention_consumers_scope ON wokker_iiko_kernel_lab.consumer(account,revision,restaurant,mapping,state);
CREATE INDEX retention_snapshot_age ON wokker_iiko_kernel_lab.snapshot(account,revision,restaurant,business_day,observed_at,generation);

-- All modifications to registration serialize with publish/ack/GC on account.
-- No deletion or identity alteration; revoke remains explicit HOLD.
CREATE FUNCTION wokker_iiko_kernel_lab.registration_guard() RETURNS trigger
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'registration_retained'; END IF;
 PERFORM 1 FROM wokker_iiko_kernel_lab.account a WHERE a.account=NEW.account AND a.revision=NEW.revision FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'registration_scope'; END IF;
 PERFORM 1 FROM wokker_iiko_kernel_lab.plan p WHERE p.account=NEW.account AND p.revision=NEW.revision AND p.restaurant=NEW.restaurant AND p.mapping=NEW.mapping
  AND (p.active OR NEW.state<>'active') FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'registration_scope'; END IF;
 IF TG_OP='UPDATE' AND (OLD.consumer,OLD.account,OLD.revision,OLD.restaurant,OLD.mapping,OLD.role_name)
 IS DISTINCT FROM (NEW.consumer,NEW.account,NEW.revision,NEW.restaurant,NEW.mapping,NEW.role_name)
 THEN RAISE EXCEPTION 'registration_immutable'; END IF;
 IF NEW.state='active' AND (TG_OP='INSERT' OR OLD.state<>'active') AND EXISTS(
 SELECT 1 FROM wokker_iiko_kernel_lab.retired_payload r WHERE r.account=NEW.account AND r.revision=NEW.revision AND r.restaurant=NEW.restaurant)
 THEN RAISE EXCEPTION 'bootstrap_required'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER retention_registration BEFORE INSERT OR UPDATE OR DELETE ON wokker_iiko_kernel_lab.consumer
 FOR EACH ROW EXECUTE FUNCTION wokker_iiko_kernel_lab.registration_guard();

-- Immutable digest/size lineage and aggregate logical payload budget. Writer
-- cannot call this or alter/delete lineage. Account lock acquired by kernel first.
CREATE FUNCTION wokker_iiko_kernel_lab.lineage_insert() RETURNS trigger
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 UPDATE wokker_iiko_kernel_lab.retention_budget
 SET logical_bytes=logical_bytes+NEW.canonical_bytes,versions=versions+1,lineage_count=lineage_count+1
 WHERE singleton AND logical_bytes+NEW.canonical_bytes<=536870912 AND versions<65536 AND lineage_count<131072;
 IF NOT FOUND THEN RAISE EXCEPTION 'aggregate_budget_hold'; END IF;
 INSERT INTO wokker_iiko_kernel_lab.lineage(account,revision,restaurant,mapping,business_day,generation,digest,observed_at,canonical_bytes)
 VALUES(NEW.account,NEW.revision,NEW.restaurant,NEW.mapping,NEW.business_day,NEW.generation,NEW.digest,NEW.observed_at,NEW.canonical_bytes);
 RETURN NEW;
END $$;
CREATE TRIGGER retention_lineage AFTER INSERT ON wokker_iiko_kernel_lab.snapshot
 FOR EACH ROW EXECUTE FUNCTION wokker_iiko_kernel_lab.lineage_insert();

-- Exact registered identity only, next generation only. No raw cross-scope
-- table access, no caller-specified role, no implicit active scope expansion.
CREATE FUNCTION wokker_iiko_kernel_lab.read_next(cid uuid, aid uuid, rev uuid, rest text, map text, day date)
 RETURNS TABLE(generation bigint,digest text,payload jsonb,observed_at timestamptz)
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE n bigint; current_gen bigint;
BEGIN
 PERFORM 1 FROM wokker_iiko_kernel_lab.account a WHERE a.account=aid AND a.revision=rev AND a.active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'scope_hold'; END IF;
 PERFORM 1 FROM wokker_iiko_kernel_lab.plan p WHERE p.account=aid AND p.revision=rev AND p.restaurant=rest AND p.mapping=map AND p.active FOR SHARE;
 IF NOT FOUND OR NOT EXISTS(SELECT 1 FROM wokker_iiko_kernel_lab.consumer c WHERE c.consumer=cid AND c.account=aid AND c.revision=rev AND c.restaurant=rest AND c.mapping=map AND c.role_name=session_user AND c.state='active')
 THEN RAISE EXCEPTION 'consumer_scope'; END IF;
 SELECT coalesce((SELECT k.generation FROM wokker_iiko_kernel_lab.checkpoint k WHERE k.consumer=cid AND k.business_day=day),0)+1 INTO n;
 SELECT l.generation INTO current_gen FROM wokker_iiko_kernel_lab.publication l WHERE l.account=aid AND l.revision=rev AND l.restaurant=rest AND l.business_day=day;
 IF current_gen IS NULL OR n>current_gen THEN RETURN; END IF;
 RETURN QUERY SELECT s.generation,s.digest,s.payload,s.observed_at FROM wokker_iiko_kernel_lab.snapshot s
  WHERE s.account=aid AND s.revision=rev AND s.restaurant=rest AND s.mapping=map AND s.business_day=day AND s.generation=n;
 IF NOT FOUND THEN RAISE EXCEPTION 'missing_unacked_payload'; END IF;
END $$;

-- In this rehearsal, facts and acknowledgement commit together in one PG
-- transaction. Real separate consumer DB requires a separate durable outbox.
CREATE FUNCTION wokker_iiko_kernel_lab.persist_fact_and_ack(cid uuid, aid uuid, rev uuid, rest text, map text, day date, gen bigint, dig text, body jsonb)
 RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE old_gen bigint; src record;
BEGIN
 PERFORM 1 FROM wokker_iiko_kernel_lab.account a WHERE a.account=aid AND a.revision=rev AND a.active FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'scope_hold'; END IF;
 PERFORM 1 FROM wokker_iiko_kernel_lab.plan p WHERE p.account=aid AND p.revision=rev AND p.restaurant=rest AND p.mapping=map AND p.active FOR UPDATE;
 IF NOT FOUND OR NOT EXISTS(SELECT 1 FROM wokker_iiko_kernel_lab.consumer c WHERE c.consumer=cid AND c.account=aid AND c.revision=rev AND c.restaurant=rest AND c.mapping=map AND c.role_name=session_user AND c.state='active')
 THEN RAISE EXCEPTION 'consumer_scope'; END IF;
 SELECT coalesce((SELECT k.generation FROM wokker_iiko_kernel_lab.checkpoint k WHERE k.consumer=cid AND k.business_day=day),0) INTO old_gen;
 IF gen<=old_gen THEN
  IF EXISTS(SELECT 1 FROM wokker_iiko_kernel_lab.consumer_facts f WHERE f.consumer=cid AND f.business_day=day AND f.generation=gen AND f.digest=dig AND f.payload=body)
  THEN RETURN 'already_ack'; END IF;
  RAISE EXCEPTION 'ack_conflict';
 END IF;
 IF gen IS NULL OR gen<>old_gen+1 OR dig IS NULL OR body IS NULL THEN RAISE EXCEPTION 'ack_gap'; END IF;
 SELECT s.digest,s.payload,s.canonical_bytes INTO src FROM wokker_iiko_kernel_lab.snapshot s WHERE s.account=aid AND s.revision=rev AND s.restaurant=rest AND s.mapping=map AND s.business_day=day AND s.generation=gen;
 IF NOT FOUND OR src.digest<>dig OR src.payload<>body THEN RAISE EXCEPTION 'ack_mismatch'; END IF;
 UPDATE wokker_iiko_kernel_lab.retention_budget z SET facts_bytes=z.facts_bytes+src.canonical_bytes,facts_count=z.facts_count+1
 WHERE z.singleton AND z.facts_bytes+src.canonical_bytes<=536870912 AND z.facts_count<262144;
 IF NOT FOUND THEN RAISE EXCEPTION 'fact_budget_hold'; END IF;
 INSERT INTO wokker_iiko_kernel_lab.consumer_facts(consumer,account,revision,restaurant,mapping,business_day,generation,digest,payload)
 VALUES(cid,aid,rev,rest,map,day,gen,dig,body);
 INSERT INTO wokker_iiko_kernel_lab.checkpoint(consumer,account,revision,restaurant,mapping,business_day,generation,digest,acked_at)
 VALUES(cid,aid,rev,rest,map,day,gen,dig,clock_timestamp())
 ON CONFLICT(consumer,business_day) DO UPDATE SET generation=EXCLUDED.generation,digest=EXCLUDED.digest,acked_at=EXCLUDED.acked_at;
 RETURN 'acked';
END $$;

-- Keep current + predecessor, minimum 48h, and every payload not durably
-- acknowledged by ALL registered active consumers. Unknown/pending/revoked
-- is a HOLD, not a way to shrink the quorum. No auto-clearing provider HOLD.
CREATE FUNCTION wokker_iiko_kernel_lab.prune_scope(aid uuid,rev uuid,rest text,map text,day date,batch integer)
 RETURNS TABLE(state text,removed bigint,bytes bigint)
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE current_gen bigint; min_ack bigint; n bigint; b bigint;
BEGIN
 IF session_user<>'wokker_iiko_retention_gc' OR batch IS NULL OR batch<1 OR batch>50 THEN RAISE EXCEPTION 'gc_scope'; END IF;
 PERFORM 1 FROM wokker_iiko_kernel_lab.account a WHERE a.account=aid AND a.revision=rev AND a.active AND NOT a.held AND a.owner IS NULL FOR UPDATE;
 IF NOT FOUND THEN RETURN QUERY SELECT 'scope_hold'::text,0::bigint,0::bigint; RETURN; END IF;
 PERFORM 1 FROM wokker_iiko_kernel_lab.plan p WHERE p.account=aid AND p.revision=rev AND p.restaurant=rest AND p.mapping=map AND p.active FOR UPDATE;
 IF NOT FOUND THEN RETURN QUERY SELECT 'scope_hold'::text,0::bigint,0::bigint; RETURN; END IF;
 IF NOT EXISTS(SELECT 1 FROM wokker_iiko_kernel_lab.consumer c WHERE c.account=aid AND c.revision=rev AND c.restaurant=rest AND c.mapping=map AND c.state='active')
 OR EXISTS(SELECT 1 FROM wokker_iiko_kernel_lab.consumer c WHERE c.account=aid AND c.revision=rev AND c.restaurant=rest AND c.mapping=map AND c.state<>'active')
 THEN RETURN QUERY SELECT 'consumer_hold'::text,0::bigint,0::bigint; RETURN; END IF;
 SELECT min(coalesce(k.generation,0)) INTO min_ack
 FROM wokker_iiko_kernel_lab.consumer c LEFT JOIN wokker_iiko_kernel_lab.checkpoint k ON k.consumer=c.consumer AND k.business_day=day
 WHERE c.account=aid AND c.revision=rev AND c.restaurant=rest AND c.mapping=map AND c.state='active';
 IF min_ack IS NULL OR min_ack<1 THEN RETURN QUERY SELECT 'consumer_hold'::text,0::bigint,0::bigint; RETURN; END IF;
 SELECT l.generation INTO current_gen FROM wokker_iiko_kernel_lab.publication l WHERE l.account=aid AND l.revision=rev AND l.restaurant=rest AND l.business_day=day;
 IF current_gen IS NULL THEN RETURN QUERY SELECT 'scope_hold'::text,0::bigint,0::bigint; RETURN; END IF;
 WITH eligible AS (
  SELECT s.generation FROM wokker_iiko_kernel_lab.snapshot s
  WHERE s.account=aid AND s.revision=rev AND s.restaurant=rest AND s.mapping=map AND s.business_day=day
    AND s.generation<=min_ack AND s.generation<current_gen-1
    AND s.observed_at<=clock_timestamp()-interval '48 hours'
  ORDER BY s.generation LIMIT batch
 ), deleted AS (
 DELETE FROM wokker_iiko_kernel_lab.snapshot s USING eligible e
 WHERE s.account=aid AND s.revision=rev AND s.restaurant=rest AND s.mapping=map AND s.business_day=day AND s.generation=e.generation
 RETURNING s.generation,s.canonical_bytes
 ), retired AS (
 INSERT INTO wokker_iiko_kernel_lab.retired_payload(account,revision,restaurant,business_day,generation,retired_at)
 SELECT aid,rev,rest,day,d.generation,clock_timestamp() FROM deleted d RETURNING generation
 )
 SELECT count(*),coalesce(sum(d.canonical_bytes),0) INTO n,b FROM deleted d JOIN retired r USING(generation);
 UPDATE wokker_iiko_kernel_lab.account a SET logical_bytes=a.logical_bytes-b,version_count=a.version_count-n
 WHERE a.account=aid AND a.revision=rev AND a.logical_bytes>=b AND a.version_count>=n;
 IF NOT FOUND THEN RAISE EXCEPTION 'budget_mismatch'; END IF;
 UPDATE wokker_iiko_kernel_lab.retention_budget z SET logical_bytes=z.logical_bytes-b,versions=z.versions-n
 WHERE z.singleton AND z.logical_bytes>=b AND z.versions>=n;
 IF NOT FOUND THEN RAISE EXCEPTION 'aggregate_budget_mismatch'; END IF;
 RETURN QUERY SELECT CASE WHEN n>0 THEN 'pruned' ELSE 'retained' END,n,b;
END $$;

REVOKE ALL ON FUNCTION wokker_iiko_kernel_lab.registration_guard(),wokker_iiko_kernel_lab.lineage_insert() FROM PUBLIC;
REVOKE ALL ON FUNCTION wokker_iiko_kernel_lab.read_next(uuid,uuid,uuid,text,text,date),
 wokker_iiko_kernel_lab.persist_fact_and_ack(uuid,uuid,uuid,text,text,date,bigint,text,jsonb),
 wokker_iiko_kernel_lab.prune_scope(uuid,uuid,text,text,date,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION wokker_iiko_kernel_lab.read_next(uuid,uuid,uuid,text,text,date),
 wokker_iiko_kernel_lab.persist_fact_and_ack(uuid,uuid,uuid,text,text,date,bigint,text,jsonb) TO wokker_iiko_kernel_sales,wokker_iiko_consumer_b;
GRANT EXECUTE ON FUNCTION wokker_iiko_kernel_lab.prune_scope(uuid,uuid,text,text,date,integer) TO wokker_iiko_retention_gc;
RESET ROLE;
