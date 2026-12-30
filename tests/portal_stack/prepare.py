"""Extend #930 with real plan/rating schemas and synthetic historical facts."""
import os
from pathlib import Path
from psycopg2.extras import RealDictCursor


def seed(cur):
    os.environ.update(DATABASE_URL="unused", ADMIN_PASSWORD="unused")
    from utils.iiko_rating_worker import fingerprint
    from compact import compact
    for number in ("023", "041", "044", "045", "046", "051"):
        cur.execute(next(Path("database").glob(number + "_sales_*.sql")).read_text())
    cur.execute("""
        UPDATE users SET login='lab'||lpad(user_id::text,2,'0'), password_hash=(SELECT password_hash FROM users WHERE user_id=1)
        WHERE user_id IN (2,3,4,21,24,25);
        CREATE TABLE restaurant_integrations AS
          SELECT key restaurant_key, name iiko_name, key iiko_code FROM restaurants WHERE key LIKE 'f%';
        INSERT INTO sales_order_type_settings(id,mapping) VALUES (1,'{"P1":"Зал"}')
            ON CONFLICT(id) DO UPDATE SET mapping=EXCLUDED.mapping;
        INSERT INTO sales_daily_plans(restaurant_key,plan_date,amount,updated_by)
            SELECT restaurant_key,current_date-n,10000+n,1 FROM restaurant_integrations,generate_series(0,30)n;
        INSERT INTO sales_hall_daily_plans SELECT * FROM sales_daily_plans;
        INSERT INTO sales_rating_goal_versions(effective_from,topping,updated_by) VALUES(current_date-30,20,1);
        INSERT INTO sales_rating_product_settings(category,product_ids,updated_by)
            VALUES('topping',ARRAY[gen_random_uuid()],1) RETURNING product_ids[1]::text;
    """)
    groups = {"topping": {cur.fetchone()[0]}}
    cur.execute("SELECT restaurant_key,iiko_name FROM restaurant_integrations")
    for key, name in cur.fetchall():
        version = fingerprint({"iiko_name": name, "iiko_code": key}, {"P1": "Зал"}, groups)
        cur.execute("""INSERT INTO sales_rating_daily_facts(restaurant_key,sale_date,fingerprint,quantities)
              SELECT %s,current_date-n,%s,jsonb_build_object('topping',n+1) FROM generate_series(0,29)n""",
                    (key, version))
    # Independent #922 reconciliation over the same completed-day facts.
    with cur.connection.cursor(cursor_factory=RealDictCursor) as check:
        check.execute("""SELECT restaurant_key,sale_date AS day,payment_method,
            (extra_data->>'opening_hour')::int AS hour, total_amount AS sales, 1 row_count,
            1 iiko_rows, 1 independent_rows, (extra_data->>'iiko_hour_checks_contribution')::int independent_checks,
            (extra_data->>'check_count')::int payment_checks, 1 payment_check_rows,
            (extra_data->>'iiko_hour_checks_contribution')::int checks, 1 check_rows,
            (extra_data->>'iiko_hour_discount_contribution')::int discounts, 1 discount_rows,
            0 guest_rows, NULL guests FROM sales_records WHERE sale_date=current_date-1""")
        rows = [dict(r) for r in check]
        model = compact(rows)
        assert len(model) == 72 and sum(r["sales"] for r in rows) == sum(r["sales"] for r in model)
    cur.execute(Path("setup.sql").read_text())
    cur.execute(Path("fence.sql").read_text())
    cur.execute("""
        RESET ROLE;
        GRANT USAGE ON SCHEMA sales_history_lab TO wokker_iiko_kernel_sales;
        GRANT SELECT ON sales_history_lab.epoch,sales_history_lab.day_revision TO wokker_iiko_kernel_sales;
        GRANT SELECT ON restaurant_integrations,sales_rating_daily_facts,sales_rating_product_settings,
          sales_rating_goal_versions,sales_daily_plans,sales_hall_daily_plans
          TO portal_fixture,wokker_iiko_kernel_sales;
        DO $$ DECLARE rel text; BEGIN
          FOREACH rel IN ARRAY ARRAY['restaurants','users','sales_imports','sales_daily_summary',
              'control_guest_identity_history','fixture_pin','restaurant_integrations',
              'sales_rating_daily_facts','sales_rating_product_settings','sales_rating_goal_versions',
              'sales_daily_plans','sales_hall_daily_plans','sales_records','sales_iiko_snapshots'] LOOP
            EXECUTE format('CREATE TRIGGER stack_epoch AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE
              ON public.%I FOR EACH STATEMENT EXECUTE FUNCTION sales_history_lab.bump_epoch()',rel);
          END LOOP;
        END $$;
    """)
    print("PG17 18 points / 181 days, #922 reconciliation OK")
