"""Fixed-category operational diagnostics without exposing database credentials."""
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch

import psycopg2
from utils import yandex_db


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        yandex_db._diagnostic_last.clear()

    def tearDown(self):
        yandex_db._diagnostic_last.clear()

    def test_configuration_stays_fail_closed(self):
        with patch.object(yandex_db,"configuration",side_effect=yandex_db.Unavailable()):
            with patch.object(yandex_db.logging,"getLogger",return_value=Mock()) as logger:
                with self.assertRaisesRegex(yandex_db.Unavailable,"^Yandex dedicated connection unavailable$"):
                    with yandex_db.get_conn(environ={"WOKKER_YANDEX_SCOPED_DB_ENABLED":"1"}):
                        self.fail("failed configuration must never yield a connection")
        logger.return_value.warning.assert_called_once_with("Yandex DB unavailable phase=%s reason=%s","configuration","unavailable")

    def test_connect_authentication_no_raw_exception(self):
        config=SimpleNamespace(host="host",port=5432,dbname="postgres",username="test",password="TEST_SECRET",ca_file="/test",mode="direct")
        @contextmanager
        def primary():
            @contextmanager
            def cursor(**kwargs):
                yield SimpleNamespace(execute=lambda *args:None)
            yield SimpleNamespace(cursor=cursor)
        def refused(**kwargs):
            raise psycopg2.OperationalError("password authentication failed: TEST_SECRET")
        with patch.object(yandex_db,"configuration",return_value=config),patch.object(yandex_db.witness,"_primary_witness",return_value=1):
            with patch.object(yandex_db.logging,"getLogger",return_value=Mock()) as logger:
                with self.assertRaisesRegex(yandex_db.Unavailable,"^Yandex dedicated connection unavailable$"):
                    with yandex_db.get_conn(environ={},opener=refused,primary_factory=primary):
                        self.fail("failed connection must never yield")
        logger.return_value.warning.assert_called_once_with("Yandex DB unavailable phase=%s reason=%s","connect","authentication")
        self.assertNotIn("TEST_SECRET",str(logger.return_value.warning.call_args))

    def test_diagnostics_fixed_and_rate_limited(self):
        with patch.object(yandex_db.logging,"getLogger",return_value=Mock()) as logger:
            yandex_db._report_failure("connect",psycopg2.OperationalError("certificate verify failed TEST_SECRET"))
            yandex_db._report_failure("connect",psycopg2.OperationalError("certificate verify failed TEST_SECRET"))
            yandex_db._report_failure("untrusted phase TEST_SECRET")
        logger.return_value.warning.assert_called_once_with("Yandex DB unavailable phase=%s reason=%s","connect","tls")
        self.assertNotIn("TEST_SECRET",str(logger.return_value.warning.call_args))


if __name__=="__main__":
    unittest.main()
