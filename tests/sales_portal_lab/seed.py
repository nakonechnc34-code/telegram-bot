"""One disposable, socket-only PG17. No application startup, configurable DSN or provider."""
import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import psycopg2
from utils import modular_iiko_kernel as core, modular_sales_kernel as sales


def connect(user, password):
    return psycopg2.connect(host="/var/run/postgresql", dbname="wokker_iiko_kernel_fixture",
                            user=user, password=password, connect_timeout=3)


def publish(cur, *, first_point=1):
    def writer():
        return connect("wokker_iiko_kernel_writer", "synthetic_writer_only")

    def reader():
        return connect("wokker_iiko_kernel_sales", "synthetic_reader_only")

    kernel = core.Kernel(writer, enabled=True, fixture_only=True)
    scopes = []
    for n in range(first_point, 19):
        key = f"f{n:02}"
        pin = (uuid4(), uuid4(), key, hashlib.sha256(key.encode()).hexdigest())
        cur.execute("INSERT INTO wokker_iiko_kernel_lab.account(account,revision,active) VALUES(%s,%s,true)",
                    tuple(map(str, pin[:2])))
        cur.execute("""INSERT INTO wokker_iiko_kernel_lab.plan(account,revision,restaurant,mapping,active)
                       VALUES(%s,%s,%s,%s,true)""", tuple(map(str, pin)))
        scopes.append(sales.Scope(*pin))

    def observe(scope, days):
        now = datetime.now(timezone.utc)
        rows = {}
        for day in days:
            last = now.astimezone(core.CLOCK).hour if day == days[1] else 23
            rows[day] = [
                dict(hour=h, payment=f"P{p}", amount=100*h + 11*p + int(scope.restaurant[1:]),
                     hour_checks=10 if p == 1 else 0, hour_discount=1 if p == 1 else 0, payment_checks=p)
                for h in range(last + 1) for p in range(1, 5)]
        return core.Observation(scope, now, True, rows)

    for scope in scopes:
        src = core.Scope(scope.account, scope.revision, scope.restaurant, scope.mapping)
        assert kernel.run(src, observe) == "published"
    independent = sales.Kernel(reader, scopes=scopes, enabled=True, fixture_only=True, channel_mapping={})
    keys = [s.restaurant for s in scopes]
    return independent.read(keys, keys, [datetime.now(core.CLOCK).date()])["days"][0]


def main():
    if os.getenv("SALES_LAB") != "1" or os.getuid() != 10004:
        raise RuntimeError("fixture refused")
    conn = connect("fixture_admin", "local_fixture_only")
    conn.autocommit = True
    cur = conn.cursor()
    create_schema(cur)
    check = publish(cur)
    assert check["state"] == "fresh"
    load_reports(cur)
    assert str(cur.fetchone()[0]) == check["live"]["turnover"]
    print("PG17, 18 sources, #914 → #917, live", check["live"]["turnover"])
    conn.close()


def create_schema(cur):
    cur.execute(Path("kernel.sql").read_text())
    cur.execute("""
        RESET search_path;
        REVOKE CREATE,TEMP ON DATABASE wokker_iiko_kernel_fixture FROM PUBLIC;
        CREATE ROLE portal_fixture LOGIN PASSWORD 'portal_local_only';
        CREATE TABLE users(user_id bigint PRIMARY KEY, full_name text, position text, login text,
            is_super_admin boolean, is_admin boolean, is_fired boolean, permissions jsonb);
        CREATE TABLE web_sessions(token text PRIMARY KEY, user_id bigint REFERENCES users(user_id),
            last_used_at timestamptz NOT NULL DEFAULT now());
        CREATE TABLE control_guest_identity_history(user_id bigint);
        CREATE TABLE restaurants(key text PRIMARY KEY, name text, force_status text DEFAULT 'open',
            territory_manager_id bigint REFERENCES users(user_id), address text, sort int);
        INSERT INTO users SELECT n,'Synthetic',
            CASE n WHEN 21 THEN 'Территориальный управляющий' WHEN 22 THEN 'Тайный гость'
            WHEN 25 THEN 'Специалист по стандартам' WHEN 26 THEN 'Сотрудник' ELSE 'HR' END,
            'fixture'||n, n=1, true, n=23, jsonb_build_object('sales_access',n<>24)
            FROM generate_series(1,28)n;
        INSERT INTO restaurants(key,name,territory_manager_id)
            SELECT 'f'||lpad(n::text,2,'0'),'Точка '||n,CASE WHEN n<=3 THEN 21 END
            FROM generate_series(1,18)n;
        INSERT INTO restaurants(key,name,force_status) VALUES('office','Офис','open'),('closed','Закрыта','closed');
    """)
    for number in ("002", "004", "036", "040"):
        cur.execute(next(Path("database").glob(number + "_*.sql")).read_text())


def load_reports(cur):
    # Immutable test input. The original renderer gets the same IDs, amounts
    # and timestamp as the separate reader. No historical worker or new DDL in app.
    cur.execute("""
        CREATE TABLE fixture_pin AS SELECT account,revision,restaurant,mapping,business_day,
            generation,digest,observed_at FROM wokker_iiko_kernel_lab.sales_current WHERE business_day=current_date;
        INSERT INTO sales_order_type_settings(id,mapping) VALUES
            (1,'{"P1":"Зал","P2":"Доставка","P3":"Приложение","P4":"Киоск"}');
        INSERT INTO sales_imports(restaurant_key,filename,file_path,status,processed_at,upload_date)
            SELECT restaurant,'fixture','synthetic','completed',observed_at,
                current_date + (substr(restaurant,2)::int * interval '1 minute') FROM fixture_pin;
        INSERT INTO sales_iiko_snapshots(restaurant_key,sale_date,import_id,fingerprint,observed_at)
            SELECT restaurant_key,current_date,id,digest,observed_at FROM sales_imports
            JOIN fixture_pin ON restaurant=restaurant_key;
        INSERT INTO sales_records(import_id,restaurant_key,sale_date,quantity,total_amount,payment_method,extra_data)
            SELECT i.id,restaurant,business_day,NULL,(r->>'amount')::numeric,r->>'payment',
                jsonb_build_object('opening_hour',r->'hour','iiko_hour_checks_contribution',r->'hour_checks',
                    'iiko_hour_discount_contribution',r->'hour_discount','check_count',r->'payment_checks')
            FROM wokker_iiko_kernel_lab.sales_current JOIN sales_imports i ON i.restaurant_key=restaurant
            CROSS JOIN LATERAL jsonb_array_elements(payload) r WHERE business_day=current_date;
        INSERT INTO sales_records(import_id,restaurant_key,sale_date,quantity,total_amount,payment_method,extra_data)
            SELECT i.id,i.restaurant_key,current_date-d,NULL,100*h+11*p+d,'P'||p,
                jsonb_build_object('opening_hour',h,'iiko_hour_checks_contribution',CASE WHEN p=1 THEN 10 ELSE 0 END,
                    'iiko_hour_discount_contribution',CASE WHEN p=1 THEN 1 ELSE 0 END,'check_count',p)
            FROM sales_imports i CROSS JOIN generate_series(1,62)d
                CROSS JOIN generate_series(9,19,2)h CROSS JOIN generate_series(1,4)p;
        GRANT SELECT ON sales_records,sales_imports,sales_daily_summary,restaurants,
            sales_order_type_settings,sales_iiko_snapshots,control_guest_identity_history
            TO portal_fixture,wokker_iiko_kernel_sales;
        GRANT SELECT ON fixture_pin TO wokker_iiko_kernel_sales;
        GRANT SELECT(user_id,full_name,position) ON users TO wokker_iiko_kernel_sales;
        GRANT SELECT ON users TO portal_fixture;
        GRANT SELECT,INSERT,UPDATE,DELETE ON web_sessions TO portal_fixture;
        ANALYZE sales_records;
        SELECT sum(total_amount) FROM sales_records WHERE sale_date=current_date;
    """)


if __name__ == "__main__":
    main()
