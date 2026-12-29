"""Synthetic PG17/TLS/HEAD contracts; no source endpoints or secrets in output."""
import dataclasses
import http.server
import importlib.util
import os
from pathlib import Path
import ssl
import threading
import unittest
from unittest.mock import patch

path=Path(__file__).resolve().parents[1]/"migration_preflight/precheck.py"
spec=importlib.util.spec_from_file_location("precheck",path)
mod=importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class PrecheckTest(unittest.TestCase):
    def test_strict_source_dsn(self):
        env={mod.HOST_ENV:"fixture.pooler.supabase.com",mod.PROJECT_ENV:"a"*20,mod.DB_ENV:"postgres",
            "DATABASE_URL":"postgresql://postgres."+"a"*20+":fixture@fixture.pooler.supabase.com:5432/postgres"}
        with patch.object(mod,"pinned_ca",return_value="/fixture-ca"):
            self.assertEqual(mod.source_target(env).role,"postgres")
            for bad in ({"PGHOST":"localhost"},{"DATABASE_URL":env["DATABASE_URL"].replace(":5432",":6543")},
                {"DATABASE_URL":env["DATABASE_URL"]+"?sslmode=disable"},
                {"DATABASE_URL":env["DATABASE_URL"]+"?hostaddr=127.0.0.1"},
                {mod.DB_ENV:"other"}, {mod.HOST_ENV:"different.pooler.supabase.com"}):
                with self.assertRaises(ValueError):
                    mod.source_target(dict(env,**bad))

    def test_actual_tls_read_only_catalog(self):
        target=mod.Target("localhost",int(os.environ["FIXTURE_PORT"]),"postgres","postgres",
            os.environ["FIXTURE_PW"],os.environ["FIXTURE_CA"],"postgres")
        result=mod.read_catalog(target)
        self.assertTrue(result["backend_tls"] and result["read_only"] and result["scope_qualified"])
        self.assertEqual((result["schemas"],result["managed_schemas"],result["tables"],result["managed_dependencies"]),(9,9,1,0))
        self.assertEqual((result["unknown_non_system_schemas"],result["namespace_owner_mismatches"]),(0,0))
        owner=dataclasses.replace(target,user="fixture_owner",role="fixture_owner")
        owner_result=mod.read_catalog(owner)
        self.assertTrue(owner_result["scope_qualified"] and owner_result["read_only"])
        import psycopg2
        with psycopg2.connect(host=target.host,port=target.port,dbname=target.database,user=target.user,
                password=target.password,sslmode="verify-full",sslrootcert=target.ca) as fixture_admin:
            with fixture_admin.cursor() as cur:
                cur.execute("CREATE SCHEMA synthetic_unreviewed")
                cur.execute("ALTER SCHEMA auth OWNER TO postgres")
            fixture_admin.commit()
            try:
                drift=mod.read_catalog(target)
                self.assertFalse(drift["scope_qualified"])
                self.assertEqual((drift["unknown_non_system_schemas"],drift["namespace_owner_mismatches"]),(1,1))
            finally:
                with fixture_admin.cursor() as cur:
                    cur.execute("DROP SCHEMA synthetic_unreviewed")
                    cur.execute("ALTER SCHEMA auth OWNER TO supabase_fixture")
        fixture_admin.close()
        for bad in (dataclasses.replace(target,ca=os.environ["FIXTURE_WRONG_CA"]),
                    dataclasses.replace(target,host="127.0.0.1"),
                    dataclasses.replace(target,role="wrong")):
            with self.assertRaises(Exception):
                mod.read_catalog(bad)

    def test_https_no_redirect(self):
        path=Path(os.environ["FIXTURE_CA"]).parent
        class Handler(http.server.BaseHTTPRequestHandler):
            calls=0
            status=200
            def do_HEAD(self):
                type(self).calls+=1
                self.send_response(type(self).status)
                if self.status==302:
                    self.send_header("Location","https://no-network.invalid/")
                self.end_headers()
            def log_message(self,*_):
                pass
        server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Handler)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(path/"server.crt",path/"server.key")
        server.socket=ctx.wrap_socket(server.socket,server_side=True)
        worker=threading.Thread(target=server.serve_forever,daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        context=ssl.create_default_context(cafile=str(path/"ca.crt"))
        self.assertTrue(mod.storage_head("localhost",server.server_port,context))
        Handler.status=302
        self.assertFalse(mod.storage_head("localhost",server.server_port,context))
        self.assertEqual(Handler.calls,2)
        with self.assertRaises(ssl.SSLCertVerificationError):
            mod.storage_head("127.0.0.1",server.server_port,context)
        with self.assertRaises(ssl.SSLCertVerificationError):
            mod.storage_head("localhost",server.server_port,ssl.create_default_context(cafile=str(path/"wrong.crt")))
        self.assertEqual(Handler.calls,2)


if __name__=="__main__":
    unittest.main()
