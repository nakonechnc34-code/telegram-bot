"""Read-only WOKKER backend role preflight; run ONLY in the authorized actual app runtime.
Never prints DATABASE_URL, passwords, database names, employee data or exceptions."""
import json
import logging
import sys
logging.disable(logging.CRITICAL)

from pathlib import Path
SQL=(Path(__file__).with_name("backend_role.sql")).read_text(encoding="utf-8")

def main():
    try:
        # Same configured synchronous pool as schedule_roster and same-point review.
        from db import get_conn, close_pool
        try:
            with get_conn() as db, db.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute("SET LOCAL statement_timeout = '2s'")
                cur.execute(SQL)
                fields=[col.name for col in cur.description]
                values=cur.fetchone()
                if not values or cur.fetchone() is not None:
                    print("ROLE_PROBE_UNAVAILABLE")
                    return 1
                print(json.dumps(dict(zip(fields,values)),ensure_ascii=True))
        finally:
            close_pool()
        return 0
    except Exception:
        print("ROLE_PROBE_UNAVAILABLE")
        return 1
if __name__=="__main__":
    sys.exit(main())
