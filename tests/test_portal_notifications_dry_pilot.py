"""Schedule-only dry pilot. No production import, network sender, route, or subscription."""
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from uuid import uuid4

import psycopg2
from psycopg2.extensions import parse_dsn
from psycopg2.extras import RealDictCursor
import pytest

from routes.portal_access import role_for
from utils.portal_policy import Role
from utils.sales_restaurant_status import active_sql

ROOT = Path(__file__).resolve().parents[1]
LOCK_COPY = {"title": "Wokker", "body": "Новое рабочее уведомление"}
DAY = date(2026, 12, 12)
# Enumerate the approved store roles, never the catch-all Role.OTHER.
_COOKS = frozenset({"повар горячего цеха", "повар холодного цеха", "жарщик", "холодный цех"})


@dataclass(frozen=True)
class ScheduleEvent:
    point: str
    day: date
    revision: int


@dataclass(frozen=True)
class FakeInstallation:
    identifier: str
    fixture_web_session: str


class DryPilot:
    """Fixture-owned state; candidate generation cannot send and delivery never exits RAM."""
    def __init__(self, cursor, installations):
        self.cursor = cursor
        self.installations = tuple(installations)
        self.delivered_keys = set()
        self.sink = []

    def eligible(self, event, installation):
        # Read the current user, session, event and point. Do not refresh the
        # user's session or select actor/shifts/notes at any stage.
        self.cursor.execute(f"""
            SELECT u.position, u.is_super_admin, u.is_fired, u.office_employee,
                   (u.restaurant_key=r.key OR (r.key=ANY(u.additional_restaurant_keys)
                       AND home.territory_manager_id IS NOT NULL
                       AND home.territory_manager_id=r.territory_manager_id
                       AND {active_sql('home.force_status')}
                       AND lower(btrim(home.key)) <> 'office'
                       AND lower(btrim(home.name)) <> 'офис')) AS assigned
            FROM schedule_day_history h JOIN restaurants r ON r.key=h.restaurant_key
            JOIN fixture_publications pub USING (restaurant_key,work_date,revision)
            JOIN web_sessions s ON s.token=%s
            JOIN users u ON u.user_id=s.user_id
            LEFT JOIN restaurants home ON home.key=u.restaurant_key
            WHERE (h.restaurant_key,h.work_date,h.revision)=(%s,%s,%s)
              AND s.last_used_at > NOW() - INTERVAL '1 day'
              AND pub.published_at BETWEEN NOW() - INTERVAL '15 minutes' AND NOW()
              AND {active_sql('r.force_status')}
              AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
        """, (installation.fixture_web_session, event.point, event.day, event.revision))
        user = self.cursor.fetchone()
        if not user or user["is_fired"] or user["office_employee"] or not user["assigned"]:
            return False
        role = role_for(user["position"], user["is_super_admin"] is True)
        position = " ".join((user["position"] or "").casefold().split())
        return role in {Role.EMPLOYEE, Role.MANAGER} or (role == Role.OTHER and position in _COOKS)

    def plan(self):
        # The real journal does not distinguish editing from publication. Only
        # this synthetic explicit transition can enqueue a test candidate.
        self.cursor.execute("""
            SELECT restaurant_key,work_date,revision FROM fixture_publications
            WHERE published_at BETWEEN NOW() - INTERVAL '15 minutes' AND NOW()
            ORDER BY restaurant_key,work_date,revision
        """)
        events = [ScheduleEvent(row["restaurant_key"], row["work_date"], row["revision"])
                  for row in self.cursor.fetchall()]
        return [(event, installation) for event in events for installation in self.installations
                if self.eligible(event, installation)]

    def deliver(self, pending):
        for event, installation in pending:
            key = event, installation.identifier
            if key in self.delivered_keys or not self.eligible(event, installation):
                continue
            self.sink.append((installation.identifier, dict(LOCK_COPY)))
            self.delivered_keys.add(key)


@pytest.fixture
def isolated_schedule():
    dsn = os.getenv("PORTAL_TEST_DSN")
    if not dsn:
        pytest.skip("isolated PostgreSQL fixture not configured")
    parsed = parse_dsn(dsn)
    if parsed.get("host") != "127.0.0.1" or parsed.get("dbname") != "portal_test":
        pytest.fail("the dry pilot accepts only the disposable loopback portal_test database")
    conn = psycopg2.connect(dsn)
    schema = "notify_dry_" + uuid4().hex
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(f'CREATE SCHEMA "{schema}"')
            cur.execute(f'SET LOCAL search_path TO "{schema}"')
            cur.execute("""
                CREATE TABLE positions (id int PRIMARY KEY);
                CREATE TABLE users (user_id bigint PRIMARY KEY, position text, restaurant_key text,
                    office_employee bool NOT NULL DEFAULT false, is_super_admin bool DEFAULT false,
                    is_fired bool DEFAULT false);
                CREATE TABLE restaurants (key text PRIMARY KEY, name text NOT NULL,
                    territory_manager_id bigint REFERENCES users(user_id), force_status text);
                CREATE TABLE web_sessions (token text PRIMARY KEY, user_id bigint REFERENCES users(user_id),
                    last_used_at timestamptz NOT NULL DEFAULT NOW());
                INSERT INTO users (user_id,position,restaurant_key) VALUES
                    (1,'Повар холодного цеха','a'),(2,'Повар горячего цеха','a'),
                    (3,'Управляющий сменой','a'),(4,'Сотрудник','b'),(5,'Управляющий сменой','b'),
                    (6,'Повар горячего цеха','a2'),(7,'Повар холодного цеха','b'),
                    (8,'Территориальный управляющий','a'),(9,'HR','a'),(10,'Руководитель проекта','b'),
                    (11,'Тайный гость','a'),(12,'Аудитор','b'),(13,'Сотрудник','a'),
                    (14,'Повар холодного цеха','a'),(15,'Сотрудник','a2'),(16,'Сотрудник','closed'),
                    (17,'Сотрудник','office'),(18,'Сотрудник','a'),(19,'Повар горячего цеха','a');
                UPDATE users SET is_fired=TRUE WHERE user_id=13;
                UPDATE users SET office_employee=TRUE WHERE user_id=18;
                UPDATE users SET is_super_admin=TRUE WHERE user_id=19;
                INSERT INTO restaurants (key,name,territory_manager_id,force_status) VALUES
                    ('a','Синтетическая точка А',8,'open'),('a2','Соседняя точка А',8,'open'),
                    ('b','Синтетическая точка Б',9,'open'),
                    ('closed','Закрыта',8,'closed'),('office','Офис',8,'open');
                INSERT INTO web_sessions (token,user_id) SELECT 'fixture-' || user_id,user_id FROM users;
                UPDATE web_sessions SET last_used_at=NOW()-INTERVAL '2 days' WHERE user_id=14;
            """)
            for migration in ("043_schedule.sql", "058_mobile_staff_assignment.sql"):
                cur.execute((ROOT / "database" / migration).read_text(encoding="utf-8"))
            cur.execute("""
                UPDATE users SET additional_restaurant_keys=ARRAY['a'] WHERE user_id IN (6,7);
                INSERT INTO schedule_day_history(restaurant_key,work_date,revision,shifts,actor_id)
                SELECT key,%s,1,'[{"fixture_sensitive":"not transport content"}]',11 FROM restaurants;
                -- These later revisions represent draft/approval/another edit, without a publication.
                INSERT INTO schedule_day_history(restaurant_key,work_date,revision,shifts,actor_id)
                SELECT 'a',%s,revision,'[]',11 FROM generate_series(2,4) revision;
                -- Test-only evidence; never a migration or a production event.
                CREATE TABLE fixture_publications(restaurant_key text,work_date date,revision int,
                    published_at timestamptz NOT NULL DEFAULT NOW(),
                    PRIMARY KEY(restaurant_key,work_date,revision),
                    FOREIGN KEY(restaurant_key,work_date,revision)
                    REFERENCES schedule_day_history(restaurant_key,work_date,revision));
            """, (DAY, DAY))
            installations = [FakeInstallation("installation-" + str(i), "fixture-" + str(i))
                             for i in range(1, 20)]
            yield DryPilot(cur, installations)
    finally:
        # Even the schema and immutable event fixtures are never committed.
        conn.rollback()
        conn.close()


def _fake_publish(pilot):
    pilot.cursor.execute("""
        INSERT INTO fixture_publications(restaurant_key,work_date,revision)
        SELECT restaurant_key,work_date,revision FROM schedule_day_history
        WHERE revision=1 AND restaurant_key IN ('a','b','office','closed');
        INSERT INTO fixture_publications(restaurant_key,work_date,revision,published_at)
        SELECT restaurant_key,work_date,revision,NOW()-INTERVAL '1 hour' FROM schedule_day_history
        WHERE revision=1 AND restaurant_key='a2';
    """)


def test_schedule_dry_pilot_requires_publication_and_sends_only_generic_copy(isolated_schedule):
    pilot = isolated_schedule
    assert pilot.plan() == []  # Existing schedule writes alone are not publication.
    _fake_publish(pilot)
    candidates = pilot.plan()
    assert pilot.sink == []
    assert {(event.point, binding.identifier) for event, binding in candidates} == {
        ("a", "installation-1"), ("a", "installation-2"),
        ("a", "installation-3"), ("a", "installation-6"),
        ("b", "installation-4"), ("b", "installation-5"), ("b", "installation-7"),
    }
    assert len(candidates) == 7 and all(event.revision == 1 for event, _ in candidates)
    pilot.deliver(candidates)
    pilot.deliver(candidates)
    pilot.deliver(pilot.plan())
    assert len(pilot.sink) == 7
    assert all(notification == {"title": "Wokker", "body": "Новое рабочее уведомление"}
               for _, notification in pilot.sink)


def test_schedule_dry_pilot_rechecks_logout_role_activity_and_assignment(isolated_schedule):
    pilot = isolated_schedule
    _fake_publish(pilot)
    pending = pilot.plan()
    assert len(pending) == 7
    pilot.cursor.execute("""
        DELETE FROM web_sessions WHERE user_id=1;
        INSERT INTO web_sessions(token,user_id) VALUES ('replacement',1);
        UPDATE users SET position='Руководитель проекта' WHERE user_id=2;
        UPDATE users SET is_fired=TRUE WHERE user_id=3;
        UPDATE users SET additional_restaurant_keys=ARRAY[]::text[] WHERE user_id=6;
        DELETE FROM fixture_publications WHERE restaurant_key='b';
    """)
    pilot.deliver(pending)
    assert pilot.sink == []
    assert pilot.plan() == []
