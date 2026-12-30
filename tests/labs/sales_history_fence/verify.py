"""Проверка отметок источника на одноразовой PG17; не использует настройки приложения."""
import asyncio
import os
from pathlib import Path

import asyncpg

ROOT = Path(__file__).resolve().parents[3]
DB = "wokker_sales_fence_lab"
HOST = "127.0.0.1"
DAY = "2026-01-11"
PRIOR = "2026-01-10"


async def connect(role):
    return await asyncpg.connect(host=HOST, port=5432, database=DB, user=role,
                                 password="fixture-only", command_timeout=10)


async def denied(fn):
    try:
        await fn
    except asyncpg.InsufficientPrivilegeError:
        return
    raise AssertionError("Ожидался отказ PostgreSQL")


async def day(conn, key="a", when=DAY):
    return await conn.fetchval(
        "SELECT token FROM sales_history_lab.day_revision "
        "WHERE restaurant_key=$1 AND sale_date=$2::text::date", key, when)


async def epoch(conn):
    return await conn.fetchval("SELECT token FROM sales_history_lab.epoch WHERE singleton")


async def main():
    if os.environ.get("WOKKER_FENCE_DISPOSABLE_PG17") != "1":
        raise RuntimeError("HOLD: нужен одноразовый стенд PG17")
    admin = await connect("postgres")
    clients = [admin]
    try:
        assert await admin.fetchval("SELECT current_database()") == DB
        assert 170000 <= int(await admin.fetchval("SHOW server_version_num")) < 180000
        one = await admin.fetchval("SELECT to_regclass('public.sales_records')")
        assert one is None, "HOLD: база не пуста"
        await admin.execute("""
            CREATE ROLE sales_fence_lab_owner NOLOGIN;
            CREATE ROLE fence_source LOGIN PASSWORD 'fixture-only';
            CREATE ROLE fence_pin_reader LOGIN PASSWORD 'fixture-only';
            GRANT CREATE ON DATABASE wokker_sales_fence_lab TO sales_fence_lab_owner;
            GRANT CREATE ON SCHEMA public TO sales_fence_lab_owner;
            SET ROLE sales_fence_lab_owner;
            CREATE TABLE public.restaurants(key text PRIMARY KEY);
            CREATE TABLE public.users(user_id bigint PRIMARY KEY);
        """)
        for file in ("002_create_sales_tables.sql", "004_sales_order_type_settings.sql",
                     "036_sales_iiko_pilot.sql"):
            await admin.execute((ROOT / "database" / file).read_text())
        await admin.execute("""
            INSERT INTO public.restaurants VALUES ('a'),('b');
            INSERT INTO public.sales_imports(restaurant_key,filename,file_path) VALUES ('a','f','f');
            INSERT INTO public.sales_records(import_id,restaurant_key,sale_date,total_amount)
            VALUES (1,'a','2026-01-11',100),(1,'a','2026-01-11',50),(1,'a','2026-01-10',10);
        """)
        await admin.execute(Path(__file__).with_name("fence-fixture.sql").read_text())
        await admin.execute("""
            GRANT SELECT, INSERT, UPDATE, DELETE ON public.sales_records,public.sales_imports,
                public.sales_iiko_snapshots,public.sales_order_type_settings TO fence_source;
            GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO fence_source;
            GRANT USAGE ON SCHEMA sales_history_lab TO fence_pin_reader;
            GRANT SELECT ON sales_history_lab.day_revision,sales_history_lab.epoch TO fence_pin_reader;
            RESET ROLE;
        """)
        writer = await connect("fence_source"); clients.append(writer)
        second = await connect("fence_source"); clients.append(second)
        reader = await connect("fence_pin_reader"); clients.append(reader)
        await denied(writer.execute("DELETE FROM sales_history_lab.day_revision"))
        await denied(reader.fetch("SELECT total_amount FROM public.sales_records"))
        await denied(reader.execute("DELETE FROM sales_history_lab.day_revision"))
        assert await admin.fetchval("""
            SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public'
            AND c.relname IN ('sales_records','sales_iiko_snapshots','sales_order_type_settings')
            AND t.tgname LIKE 'history_%' AND t.tgenabled='A'
        """) == 9
        entered = await day(reader); old_prior = await day(reader, when=PRIOR)
        assert entered and old_prior and await day(reader, "b") is None
        old_epoch = await epoch(reader)

        # Исправление суммы без смены id/числа строк. Пин и данные меняются атомарно.
        tx = writer.transaction(); await tx.start()
        await writer.execute("UPDATE public.sales_records SET total_amount=101 WHERE id=1")
        assert await day(reader) == entered
        await tx.rollback()
        assert await day(reader) == entered
        await writer.execute("UPDATE public.sales_records SET total_amount=101 WHERE id=1")
        edited = await day(reader)
        assert edited != entered and await day(reader, when=PRIOR) == old_prior
        assert await epoch(reader) == old_epoch

        # Два независимых писателя меняют РАЗНЫЕ записи одного дня.
        # Оба коммита должны обесценить предыдущее поколение.
        async with reader.transaction(isolation="repeatable_read", readonly=True):
            assert await day(reader) == edited
            tx = writer.transaction(); await tx.start()
            await writer.execute("UPDATE public.sales_records SET total_amount=102 WHERE id=1")
            tx2 = second.transaction(); await tx2.start()
            waiter = asyncio.create_task(second.execute(
                "UPDATE public.sales_records SET total_amount=51 WHERE id=2"))
            try:
                for _ in range(100):
                    if await admin.fetchval("SELECT $1::integer=ANY(pg_blocking_pids($2::integer))",
                                            writer.get_server_pid(), second.get_server_pid()):
                        break
                    await asyncio.sleep(.02)
                else:
                    raise AssertionError("Не подтверждена конкуренция за один point/day")
                assert await day(admin) == edited
                await tx.commit()
                await waiter
                committed_first = await day(admin)
                assert committed_first != edited
                await tx2.commit()
                assert await day(admin) != committed_first
            finally:
                if not waiter.done():
                    waiter.cancel()
                    await asyncio.gather(waiter, return_exceptions=True)
            assert await day(reader) == edited
        assert await day(reader) != edited

        # Отдельная транзакция фиксирует обе стороны переноса даты и ресторана.
        orig = await day(reader)
        await writer.execute("UPDATE public.sales_records SET restaurant_key='b',sale_date='2026-01-10' WHERE id=2")
        assert await day(reader) != orig
        assert await day(reader, "b", PRIOR) is not None
        assert await day(reader, when=PRIOR) == old_prior

        # Смена происхождения строки без изменения продаж.
        old = await day(reader)
        await writer.execute("INSERT INTO public.sales_iiko_snapshots(restaurant_key,sale_date,import_id,fingerprint) "
                             "VALUES('a','2026-01-11',1,'synthetic')")
        assert await day(reader) != old
        old = await day(reader)
        await writer.execute("UPDATE public.sales_iiko_snapshots SET fingerprint='correction'")
        assert await day(reader) != old
        p1, p2 = await day(reader), await day(reader, "b", PRIOR)
        await writer.execute("DELETE FROM public.sales_imports WHERE id=1")
        assert await day(reader) != p1 and await day(reader, "b", PRIOR) != p2
        assert await admin.fetchval("SELECT count(*) FROM public.sales_records") == 0
        assert await admin.fetchval("SELECT import_id FROM public.sales_iiko_snapshots") is None
        assert await day(reader, "unknown") is None  # не является достоверным нулём

        # Смена сопоставления затрагивает все дни; TRUNCATE не публикует старые данные.
        await writer.execute("INSERT INTO public.sales_order_type_settings(id,mapping) VALUES(1,'{}')")
        mapped = await epoch(reader); assert mapped != old_epoch
        await admin.execute("TRUNCATE public.sales_records")
        assert await epoch(reader) != mapped
        await admin.execute("REVOKE SELECT ON sales_history_lab.day_revision FROM fence_pin_reader")
        await denied(day(reader))
        print("PG17_HISTORY_FENCE_OK: corrections, rollback, concurrent writers, moves, "
              "cascades, source lineage, mapping, truncate and reader revocation", flush=True)
    finally:
        for c in reversed(clients):
            await c.close()


if __name__ == "__main__":
    asyncio.run(main())
