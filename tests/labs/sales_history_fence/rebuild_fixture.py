"""One allowlisted, bounded, in-process historical rebuild on a disposable PG17."""
import asyncio
from datetime import timedelta
from uuid import uuid4

import asyncpg


class Rebuilder:
    def __init__(self, dsn, build, today, key):
        self.dsn,self.build,self.key=dsn,build,key
        self.first,self.last=today-timedelta(days=14),today-timedelta(days=1)
        self.task=self.last_attempt=self.barrier=None
        self.started=0

    async def install(self, conn, initial_version, initial_revision):
        await conn.execute("""
            CREATE TABLE public.model_lab_slot(singleton boolean PRIMARY KEY CHECK(singleton),
                 point text NOT NULL, first_day date NOT NULL,last_day date NOT NULL,
                 active uuid NOT NULL REFERENCES public.model_version, revision uuid NOT NULL);
            CREATE ROLE fixture_compact_builder LOGIN PASSWORD 'fixture_only_builder'
                NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
            GRANT USAGE ON SCHEMA public,sales_history_lab TO fixture_compact_builder;
            GRANT SELECT ON public.sales_records,public.sales_iiko_snapshots,
                public.model_lab_slot,public.model_groups,public.model_version,
                sales_history_lab.epoch,sales_history_lab.day_revision TO fixture_compact_builder;
            GRANT INSERT ON public.model_groups,public.model_version,public.model_origin,public.model_day_pins
                TO fixture_compact_builder;
            GRANT UPDATE(ready) ON public.model_version TO fixture_compact_builder;
            GRANT SELECT ON public.model_lab_slot TO fixture_model_reader;
            CREATE ROLE fixture_compact_publisher NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
            GRANT USAGE,CREATE ON SCHEMA public TO fixture_compact_publisher;
            GRANT USAGE ON SCHEMA sales_history_lab TO fixture_compact_publisher;
            GRANT SELECT ON public.model_lab_slot,public.model_version,public.model_origin,public.model_day_pins,
                sales_history_lab.day_revision,sales_history_lab.epoch TO fixture_compact_publisher;
            GRANT UPDATE(active,revision) ON public.model_lab_slot TO fixture_compact_publisher;
            -- PostgreSQL SELECT FOR SHARE requires an UPDATE column privilege.
            GRANT UPDATE(token) ON sales_history_lab.day_revision,sales_history_lab.epoch TO fixture_compact_publisher;
        """)
        await conn.execute("INSERT INTO public.model_lab_slot VALUES(true,$1,$2,$3,$4,$5)",
                           self.key,self.first,self.last,initial_version,initial_revision)
        await conn.execute("""
            SET ROLE fixture_compact_publisher;
            CREATE FUNCTION public.lab_publish_compact(old_id uuid,new_id uuid,new_rev uuid)
            RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
            DECLARE slot public.model_lab_slot%rowtype;
                    live_epoch uuid; pin record; observed int := 0;
            BEGIN
              IF current_database()<>'wokker_sales_fence_lab'
                 OR current_setting('transaction_isolation')<>'repeatable read' THEN
                RAISE EXCEPTION 'HOLD isolation' USING ERRCODE='P0001';
              END IF;
              SELECT * INTO STRICT slot FROM public.model_lab_slot WHERE singleton FOR UPDATE;
              IF slot.active<>old_id OR NOT EXISTS(
                  SELECT FROM public.model_version v WHERE v.version=new_id AND v.source_revision=new_rev
                    AND v.points=ARRAY[slot.point] AND v.first_day=slot.first_day
                    AND v.last_day=slot.last_day AND v.ready) THEN
                RAISE EXCEPTION 'HOLD plan' USING ERRCODE='P0001';
              END IF;
              -- Locks are intentionally deferred to the short publication step.
              -- PG17 raises 40001 if a writer has changed a locked row since the build snapshot.
              SELECT token INTO STRICT live_epoch FROM sales_history_lab.epoch WHERE singleton FOR SHARE;
              IF NOT EXISTS(SELECT FROM public.model_origin WHERE version=new_id AND epoch=live_epoch) THEN
                RAISE EXCEPTION 'HOLD origin' USING ERRCODE='P0001';
              END IF;
              FOR pin IN
                  SELECT d.token,p.source_token FROM sales_history_lab.day_revision d
                  JOIN public.model_day_pins p ON (p.restaurant_key,p.day)=(d.restaurant_key,d.sale_date)
                  WHERE p.version=new_id AND d.restaurant_key=slot.point
                    AND d.sale_date BETWEEN slot.first_day AND slot.last_day
                  ORDER BY d.sale_date FOR SHARE OF d
              LOOP
                IF pin.token<>pin.source_token THEN RAISE EXCEPTION 'HOLD changed' USING ERRCODE='P0001'; END IF;
                observed:=observed+1;
              END LOOP;
              IF observed<>slot.last_day-slot.first_day+1 THEN
                RAISE EXCEPTION 'HOLD no evidence' USING ERRCODE='P0001';
              END IF;
              UPDATE public.model_lab_slot SET active=new_id,revision=new_rev WHERE singleton;
            END $$;
            REVOKE ALL ON FUNCTION public.lab_publish_compact(uuid,uuid,uuid) FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION public.lab_publish_compact(uuid,uuid,uuid) TO fixture_compact_builder;
            RESET ROLE;
            REVOKE CREATE ON SCHEMA public FROM fixture_compact_publisher;
        """)
        self.base=initial_version

    def applies(self,points,first,after):
        return points==[self.key] and self.first<=first<after<=self.last+timedelta(days=1)

    async def get_ref(self,r,points,first,after,base):
        if not self.applies(points,first,after):
            return base
        row=await r.fetchrow("SELECT active,revision FROM model_lab_slot WHERE singleton")
        return base if row["active"]==self.base else (row["active"],row["revision"],[self.key],self.first,self.last)

    async def hint(self,r,points,first,after):
        if not self.applies(points,first,after) or (self.task and not self.task.done()):
            return
        rows=await r.fetch("""SELECT d.sale_date,d.token FROM sales_history_lab.day_revision d
            WHERE restaurant_key=$1 AND sale_date BETWEEN $2 AND $3 ORDER BY sale_date""",
            self.key,self.first,self.last)
        sig=(await r.fetchval("SELECT token FROM sales_history_lab.epoch WHERE singleton"),
             tuple((x["sale_date"],x["token"]) for x in rows))
        if self.last_attempt==sig:
            return  # Keep HOLD, do not continuously rebuild the same unproven source.
        self.last_attempt=sig; self.started+=1
        self.task=asyncio.create_task(self._run())

    async def _run(self):
        c=await asyncpg.connect(self.dsn.replace("sales_ci:ci-only","fixture_compact_builder:fixture_only_builder"),
                                command_timeout=10)
        try:
            assert not await c.fetchval("SELECT has_table_privilege('sales_records','UPDATE') "
                "OR has_table_privilege('sales_history_lab.day_revision','UPDATE') "
                "OR has_table_privilege('model_lab_slot','UPDATE')")
            old=await c.fetchval("SELECT active FROM model_lab_slot WHERE singleton")
            async def publish(conn,v,rev):
                if self.barrier:
                    reached,resume=self.barrier
                    reached.set(); await asyncio.wait_for(resume.wait(),10)
                await conn.execute("SELECT public.lab_publish_compact($1,$2,$3)",old,v,rev)
            await self.build(c,uuid4(),uuid4(),self.first,self.last,[self.key],publish)
            return "PUBLISHED"
        except (asyncpg.SerializationError,asyncpg.RaiseError):
            return "HOLD"
        finally:
            await c.close()

    async def finish(self):
        assert self.task is not None, "A stale HTTP read must notify the worker"
        return await asyncio.wait_for(asyncio.shield(self.task),15)

    async def close(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task,return_exceptions=True)


async def exercise_rebuild(c,run,end,key,initial,worker,parity):
    q={"period":"custom","date_from":(end-timedelta(days=7)).isoformat(),
       "date_to":(end-timedelta(days=1)).isoformat(),"mobile_summary":True,"restaurant_keys":[key]}
    when=end-timedelta(days=2)
    async def current():
        return await c.fetchval("SELECT active FROM model_lab_slot WHERE singleton")
    async def nversions():
        return await c.fetchval("SELECT count(*) FROM model_version")
    async def matched():
        a,b=await run(q,False),await run(q,True)
        parity(a,b);assert a[0]==200 and len(b[4])==2
        return a[1]
    async def held():
        b=await run(q,True)
        assert b[:2]==(503,{"status":"HOLD"})
        assert not any("GROUP BY 1, 2, 3, sr.restaurant_key" in x.query for x in b[3])
    async def change():
        assert await c.execute("""UPDATE sales_records SET total_amount=total_amount+123
            WHERE id=(SELECT min(id) FROM sales_records WHERE restaurant_key=$1 AND sale_date=$2)""",
            key,when)=="UPDATE 1"

    before=await matched()
    await change()
    await held()
    assert await worker.finish()=="PUBLISHED" and worker.started==1
    v1=await current(); assert v1!=initial and await matched()!=before
    count=await nversions()

    # Real update on a separate connection AFTER source capture, BEFORE publish.
    await change()
    reached,resume=asyncio.Event(),asyncio.Event()
    worker.barrier=reached,resume
    await held()
    await asyncio.wait_for(reached.wait(),10)
    await held(); assert worker.started==2 and await current()==v1
    await change()
    resume.set()
    assert await worker.finish()=="HOLD" and await current()==v1 and await nversions()==count
    worker.barrier=None
    await held()
    assert await worker.finish()=="PUBLISHED" and worker.started==3
    v2=await current(); assert v2!=v1
    await matched()

    # No last-row -> confirmed-zero inference. No pointer switch, orphan staging
    # or unbounded retry. Other restaurants' projections remain independent.
    count=await nversions()
    await c.execute("DELETE FROM sales_records WHERE restaurant_key=$1 AND sale_date=$2",key,when)
    await held()
    assert await worker.finish()=="HOLD" and await current()==v2
    assert await nversions()==count and worker.started==4
    await held(); assert worker.started==4 and await current()==v2
    print("PG17_HTTP_REBUILD_OK stale_http_to_worker; correction=published_exact; "
          "midbuild_change=rollback_then_recover; delete_last=HOLD; same_source_no_retry",flush=True)
