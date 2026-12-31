"""OFF-by-default private owner pilot. Explicit mount only; no legacy fallback.

Connection factories must use separate least-privilege local PG roles. The
operator is responsible for the independently verified policy and role gate.
No database credential, provider, or listener is constructed here.
"""
from contextlib import closing
import os
import secrets
from psycopg2.extras import RealDictCursor
from config import SESSION_TTL_DAYS

class NativeOwnerPilot:
    def __init__(self, login_connection, session_connection):
        self._login_conn = login_connection
        self._session_conn = session_connection

    @staticmethod
    def allowed():
        # No implicit OFF based on missing data. Explicit frozen mode and
        # exact campaign flag required. Dedicated campaign pool is not bypassed.
        return (os.getenv("WOKKER_NATIVE_OWNER_PILOT") == "1"
                and os.getenv("WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN") == "0"
                and os.getenv("WOKKER_EMPLOYEE_AUTH_POOL_ENABLED") == "0"
                and os.getenv("WOKKER_EMPLOYEE_AUTH_DIRECT_ENABLED") == "0")

    def login_user(self, login):
        if not self.allowed():
            return None
        with closing(self._login_conn()) as c, c, c.cursor(cursor_factory=RealDictCursor) as q:
            q.execute("SELECT user_id,password_hash FROM central_pilot.auth_owner WHERE lower(login)=lower(%s)",(login,))
            return q.fetchone()

    def rotate(self, uid, verifier, previous, secret, mobile=False):
        if not self.allowed():
            return None
        from routes.portal_session import _session_db_key
        cookie=("m." if mobile else "")+secrets.token_urlsafe(32)
        key=_session_db_key(cookie,secret)
        with closing(self._login_conn()) as c, c, c.cursor(cursor_factory=RealDictCursor) as q:
            q.execute("SELECT password_hash FROM central_pilot.auth_owner WHERE user_id=%s FOR UPDATE",(uid,))
            row=q.fetchone()
            if not row or row["password_hash"] != verifier or not self.allowed():
                return None
            q.execute("INSERT INTO central_pilot.web_sessions(token,user_id,last_used_at) VALUES(%s,%s,pg_catalog.now())",(key,uid))
            if previous:
                q.execute("DELETE FROM central_pilot.web_sessions WHERE token=%s",(previous,))
        return cookie

    def session_user(self, key):
        if not self.allowed():
            return None
        with closing(self._session_conn()) as c, c, c.cursor(cursor_factory=RealDictCursor) as q:
            q.execute("""UPDATE central_pilot.web_sessions s SET last_used_at=pg_catalog.now()
                FROM central_pilot.session_owner u WHERE s.token=%s AND s.user_id=u.user_id
                   AND s.last_used_at >= pg_catalog.now() - (%s * interval '1 day')
                RETURNING s.user_id""",(key,SESSION_TTL_DAYS))
            row=q.fetchone()
            if not row:
                return None
            q.execute("SELECT * FROM central_pilot.session_owner WHERE user_id=%s",(row["user_id"],))
            return q.fetchone()

    def logout(self, key):
        # Revocation remains possible if the pilot policy becomes HOLD.
        with closing(self._session_conn()) as c,c,c.cursor() as q:
            q.execute("DELETE FROM central_pilot.web_sessions WHERE token=%s",(key,))
