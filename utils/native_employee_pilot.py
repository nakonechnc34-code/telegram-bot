"""OFF-by-default native existing-employee auth, no legacy DB fallback.

Only two separately reviewed local function-only connection factories.
The existing portal HTTP handlers retain password verification/Host/origin/
cookie/rate limit; no passwords copied, issued or reset here.
"""
from contextlib import closing
import os
import secrets
from psycopg2.extras import RealDictCursor

_DISABLED=("WOKKER_NATIVE_OWNER_PILOT","WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN",
 "WOKKER_EMPLOYEE_AUTH_POOL_ENABLED","WOKKER_EMPLOYEE_AUTH_DIRECT_ENABLED",
 "WOKKER_EMPLOYEE_FIRST_LOGIN","WOKKER_EMPLOYEE_DELEGATED_RESETS","WOKKER_EMPLOYEE_BROWSER_CHALLENGE")

class NativeEmployeePilot:
    def __init__(self,login_connection,session_connection):
        self._login_conn=login_connection
        self._session_conn=session_connection

    @staticmethod
    def allowed():
        return os.getenv("WOKKER_NATIVE_EMPLOYEE_PILOT")=="1" and all(os.getenv(k)=="0" for k in _DISABLED)

    def login_user(self,login):
        if not self.allowed():return None
        with closing(self._login_conn()) as c,c,c.cursor(cursor_factory=RealDictCursor) as q:
            q.execute("SELECT user_id,password_hash FROM central_employee.login_lookup(%s)",(login,))
            rows=q.fetchall()
            return rows[0] if len(rows)==1 and self.allowed() else None

    def rotate(self,uid,verifier,previous,secret,mobile=False):
        if not self.allowed():return None
        from routes.portal_session import _session_db_key
        cookie=("m." if mobile else "")+secrets.token_urlsafe(32)
        key=_session_db_key(cookie,secret)
        with closing(self._login_conn()) as c,c,c.cursor() as q:
            q.execute("SELECT central_employee.rotate_session(%s,%s,%s,%s)",(uid,verifier,previous,key))
            if q.fetchone()!=(True,):return None
            if not self.allowed():
                c.rollback()
                return None
        return cookie

    def session_user(self,key):
        if not self.allowed():return None
        with closing(self._session_conn()) as c,c,c.cursor(cursor_factory=RealDictCursor) as q:
            q.execute("SELECT * FROM central_employee.resolve_session(%s)",(key,))
            rows=q.fetchall()
            if len(rows)!=1 or not self.allowed():
                c.rollback()
                return None
            return rows[0]

    def logout(self,key):
        # Even if policy becomes HOLD, revoke exact new employee session.
        with closing(self._session_conn()) as c,c,c.cursor() as q:
            q.execute("SELECT central_employee.logout_session(%s)",(key,))
