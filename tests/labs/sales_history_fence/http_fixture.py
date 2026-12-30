"""Laboratory adapter: historical point/day evidence, not application code."""
from contextlib import asynccontextmanager
from datetime import date, timedelta
import json
from pathlib import Path
import re

from aiohttp import web

DATABASE = "wokker_sales_fence_lab"
DSN = f"postgresql://sales_ci:ci-only@127.0.0.1:5432/{DATABASE}"


def hold():
    # The lab adapter returns no partially computed totals, nor source/SQL detail.
    raise web.HTTPServiceUnavailable(text=json.dumps({"status": "HOLD"}),
                                     content_type="application/json",
                                     headers={"Cache-Control": "no-store"})


class FencedHistory:
    accepted = False

    async def setup(self, conn):
        assert await conn.fetchval("SELECT current_database()") == DATABASE
        assert await conn.fetchval("SELECT to_regclass('public.sales_records')") is None
        await conn.execute("""
            CREATE ROLE sales_fence_lab_owner NOLOGIN;
            GRANT CREATE ON DATABASE wokker_sales_fence_lab TO sales_fence_lab_owner;
            GRANT CREATE ON SCHEMA public TO sales_fence_lab_owner;
            SET ROLE sales_fence_lab_owner;
            SET search_path TO public
        """)

    async def install(self, conn):
        sql = Path(__file__).with_name("fence-fixture.sql").read_text()
        await conn.execute(sql)
        await conn.execute("""
            CREATE TABLE model_day_pins(
                version uuid REFERENCES model_version, restaurant_key text NOT NULL,
                day date NOT NULL, source_token uuid NOT NULL, rows_all bigint NOT NULL CHECK(rows_all>0),
                rows_payment bigint NOT NULL CHECK(rows_payment>0), PRIMARY KEY(version,restaurant_key,day));
            CREATE TABLE model_origin(version uuid PRIMARY KEY REFERENCES model_version, epoch uuid NOT NULL)
        """)

    async def pin(self, conn, version):
        # Same repeatable-read build transaction as model_groups and model_version.ready.
        # A missing source/day is never turned into a confirmed empty observation.
        await conn.execute("""
            INSERT INTO model_day_pins
            SELECT g.version,g.restaurant_key,g.day,d.token,
               count(*) FILTER(WHERE g.basis='all'),count(*) FILTER(WHERE g.basis='payment')
            FROM model_groups g JOIN sales_history_lab.day_revision d
              ON (d.restaurant_key,d.sale_date)=(g.restaurant_key,g.day)
            WHERE g.version=$1 GROUP BY g.version,g.restaurant_key,g.day,d.token
        """,version)
        await conn.execute("INSERT INTO model_origin SELECT $1,token FROM sales_history_lab.epoch WHERE singleton",version)

    async def grant(self, conn):
        await conn.execute("""
            GRANT USAGE ON SCHEMA sales_history_lab TO fixture_model_reader;
            GRANT SELECT ON sales_history_lab.epoch,sales_history_lab.day_revision,
                            model_origin,model_day_pins TO fixture_model_reader
        """)

    async def verify(self, reader, version, basis, first, after, points):
        if not self.accepted or not points or len(set(points))!=len(points) or basis not in ("all","payment"):
            hold()
        epoch_ok = await reader.fetchval("""
            SELECT p.epoch=e.token FROM model_origin p CROSS JOIN sales_history_lab.epoch e
            WHERE p.version=$1 AND e.singleton
        """,version)
        if epoch_ok is not True:
            hold()
        expected=(after-first).days*len(points)
        rows=await reader.fetch("""
            SELECT p.restaurant_key,p.day,p.source_token=d.token AS live,
                   CASE WHEN $5::text='all' THEN p.rows_all ELSE p.rows_payment END AS n
            FROM model_day_pins p LEFT JOIN sales_history_lab.day_revision d
              ON (p.restaurant_key,p.day)=(d.restaurant_key,d.sale_date)
            WHERE p.version=$1 AND p.day >= $2 AND p.day < $3 AND p.restaurant_key=ANY($4::text[])
        """,version,first,after,points,basis)
        if len(rows)!=expected or any(r["live"] is not True for r in rows):
            hold()
        return {(r["restaurant_key"],r["day"]):r["n"] for r in rows}

    @asynccontextmanager
    async def request(self, conn, reader, body, selected, today):
        self.accepted=False
        # Independently validate a narrow, completed full-day request. For any
        # other mode, including today/partial cutoff, stay on the original path.
        if (selected and set(body)=={"period","mobile_summary","date_from","date_to","restaurant_keys"}
                and body["period"]=="custom" and body["mobile_summary"] is True):
            first, last = date.fromisoformat(body["date_from"]), date.fromisoformat(body["date_to"])
            self.accepted = first < last < today
        if not self.accepted:
            yield
            return
        try:
            async with conn.transaction(isolation="repeatable_read",readonly=True):
                snap=await conn.fetchval("SELECT pg_export_snapshot()")
                assert re.fullmatch(r"[a-fA-F0-9]+-[a-fA-F0-9]+-[0-9]+",snap)
                async with reader.transaction(isolation="repeatable_read",readonly=True):
                    await reader.execute("SET TRANSACTION SNAPSHOT '" + snap + "'")
                    yield
        finally:
            self.accepted=False


async def exercise(conn, run, end, keys, version, parity):
    body={"period":"custom","date_from":(end-timedelta(days=7)).isoformat(),
          "date_to":(end-timedelta(days=1)).isoformat(),"mobile_summary":True,
          "restaurant_keys":keys[:2]}
    async def ok(q=body):
        a,b=await run(q,False),await run(q,True)
        parity(a,b)
        assert a[0]==200 and len(b[4])==2
        return a
    async def blocked(q=body):
        b=await run(q,True)
        assert b[:2]==(503,{"status":"HOLD"})
        # The candidate must not silently retry the original heavy GROUP BY.
        assert not any("GROUP BY 1, 2, 3, sr.restaurant_key" in x.query for x in b[3])

    old=await ok()
    day=end-timedelta(days=2)
    point=keys[0]
    # Different restaurant: unrelated correction cannot invalidate our response.
    await conn.execute("""UPDATE sales_records SET total_amount=total_amount+5
        WHERE id=(SELECT min(id) FROM sales_records WHERE restaurant_key=$1 AND sale_date=$2)""",
        keys[3],day)
    await ok()
    # Masked / incomplete pins cannot be inferred from remaining aggregate rows.
    original=await conn.fetchrow("DELETE FROM model_day_pins WHERE version=$1 AND restaurant_key=$2 AND day=$3 RETURNING *",
                                 version,point,day)
    assert original is not None
    await blocked()
    # Restore the exact captured fixture record, never regenerate the proof.
    await conn.copy_records_to_table("model_day_pins",records=[tuple(original.values())],columns=tuple(original.keys()))
    await ok()
    # Check group completeness: same source generation, truncated model output.
    tx=conn.transaction(); await tx.start()
    # Seed mutation and commit to make it visible to independent reader; capture exact row.
    removed=await conn.fetchrow("""DELETE FROM model_groups WHERE ctid=(
        SELECT ctid FROM model_groups WHERE version=$1 AND restaurant_key=$2 AND day=$3
        AND basis='all' LIMIT 1) RETURNING *""",version,point,day)
    assert removed is not None
    await tx.commit()
    await blocked()
    await conn.copy_records_to_table("model_groups",records=[tuple(removed.values())],columns=tuple(removed.keys()))
    await ok()
    # A roll-back, including its automatically generated revision, leaves old model valid.
    edit="""UPDATE sales_records SET total_amount=total_amount+40
        WHERE id=(SELECT min(id) FROM sales_records WHERE restaurant_key=$1 AND sale_date=$2)"""
    tx=conn.transaction(); await tx.start(); await conn.execute(edit,point,day); await tx.rollback()
    await ok()
    count=await conn.fetchrow("SELECT count(*) AS n,max(id) AS last FROM sales_records")
    assert await conn.execute(edit,point,day)=="UPDATE 1"
    assert count==await conn.fetchrow("SELECT count(*) AS n,max(id) AS last FROM sales_records")
    await blocked()
    fixed=await run(body,False)
    assert fixed[0]==200 and fixed[1]!=old[1]
    # Removal of the LAST row for another complete restaurant/day: stale sales are refused;
    # neither revised zero nor previous value is returned on the candidate path.
    solo={**body,"restaurant_keys":[keys[1]]}
    await ok(solo)
    assert await conn.execute("DELETE FROM sales_records WHERE restaurant_key=$1 AND sale_date=$2",keys[1],day)!="DELETE 0"
    assert not await conn.fetchval("SELECT EXISTS(SELECT FROM sales_records WHERE restaurant_key=$1 AND sale_date=$2)",keys[1],day)
    await blocked(solo)
    await blocked({**body,"restaurant_keys":["empty"]})
    # Prior period is independently fenced, not just the visible week.
    prior={**body,"restaurant_keys":[keys[2]]}
    await ok(prior)
    assert await conn.execute(edit,keys[2],day-timedelta(days=7))=="UPDATE 1"
    await blocked(prior)
    # Modes outside this historical experiment remain on the existing handler.
    for q in ({"period":"1d","mobile_summary":True,"restaurant_keys":[point]},
              {**body,"date_to":end.isoformat()}, {**body,"date_from":body["date_to"]}):
        a,b=await run(q,False),await run(q,True)
        parity(a,b); assert a[0]==200 and b[4]==[]
    remaining={**body,"restaurant_keys":[keys[4]]}
    await ok(remaining)
    await conn.execute("REVOKE SELECT ON model_day_pins FROM fixture_model_reader")
    await blocked(remaining)
    await conn.execute("GRANT SELECT ON model_day_pins TO fixture_model_reader")
    await ok(remaining)
    await conn.execute("UPDATE sales_order_type_settings SET mapping=mapping WHERE id=1")
    await blocked(remaining)
    print("PG17_REGISTERED_HTTP_HISTORY_FENCE_OK parity=full; same-id, prior, missing-pin, "
          "missing-group, delete-last, absent-source=HOLD; rollback, unrelated, cutoff=unchanged",flush=True)
