"""Read the latest durable work events, with the same scope as their modules."""
from psycopg2.extras import RealDictCursor

from db import get_conn
from utils.sales_restaurant_status import active_sql

# Restrict every branch independently. Do not select comments, pay, checklist contents,
# mystery-guest checks, or identities.
_SOURCES = {
    "schedule": ("schedule_day_history h", "h.restaurant_key", "h.created_at",
                 "'schedule_updated'", "TRUE"),
    "time": ("timesheet_approval_history h", "h.restaurant_key", "h.created_at",
             "h.new_status", "h.new_status IN ('tu_approved','pending','approved','returned')"),
    "orders": ("procurement_orders h", "h.restaurant_key", "h.submitted_at",
               "'order_submitted'", "TRUE"),
    "control": ("control_checks h JOIN control_template_versions v ON v.id=h.version_id",
                "h.restaurant_key", "h.completed_at", "'control_completed'",
                "h.guest_id IS NULL AND h.report_state='active' "
                "AND v.definition->>'category' IN ('audit','checklist')"),
}

_LABELS = {
    "schedule_updated": "Расписание обновлено",
    "tu_approved": "Табель согласован ТУ",
    "pending": "Табель отправлен на согласование",
    "approved": "Табель утверждён",
    "returned": "Табель возвращён на доработку",
    "order_submitted": "Заказ отправлен",
    "control_completed": "Проверка завершена",
}


def recent_workdesk_events(user_id, network, modules):
    events = []
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        for module, (source, key, time, event, predicate) in _SOURCES.items():
            if module not in modules:
                continue
            cur.execute(f"""SELECT r.name AS restaurant,{time} AS happened,{event} AS event
                            FROM {source} JOIN restaurants r ON r.key={key}
                            WHERE ({predicate}) AND {active_sql('r.force_status')}
                              AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
                              AND (%s OR r.territory_manager_id=%s)
                              AND {time} >= NOW() - INTERVAL '14 days'
                            ORDER BY {time} DESC,r.key LIMIT 8""", (network, user_id))
            for row in cur.fetchall():
                events.append({"module": module, "restaurant": row["restaurant"],
                               "time": row["happened"].isoformat(), "title": _LABELS[row["event"]],
                               "action": row["event"] == ("pending" if network else "returned")})
    return sorted(events, key=lambda x: x["time"], reverse=True)[:8]
