"""Synthetic endpoints only; no provider credentials or real business data."""
import hashlib
import os
from pathlib import Path

import psycopg2
import pytest
from psycopg2.extras import RealDictCursor
from utils import dedicated_direct_pg as helper
from utils import iiko_review_connection as review
from utils import iiko_shared_admission as gate
from utils import yandex_db as yandex


def settings(ca_file, digest):
    return {review.URL_KEY:"postgresql://fixture:ci-only@db.fixture.test:5432/direct_test?sslmode=verify-full",
            review.MODE_KEY:"direct-custom",review.CA_KEY:ca_file,review.ROLE_KEY:"fixture",
            review.HOST_PIN:"db.fixture.test",review.DB_PIN:"direct_test",review.CA_PIN:digest}


@pytest.mark.parametrize("changes",[
    {review.MODE_KEY:"direct"}, {review.HOST_PIN:"wrong.fixture.test"},
    {review.DB_PIN:"other"}, {review.CA_PIN:"0"}, {review.HOST_PIN:"127.0.0.1"},
    {review.URL_KEY:"postgresql://fixture:ci-only@db.fixture.test:5432/direct_test"},
    {review.URL_KEY:"postgresql://fixture.suffix:ci-only@db.fixture.test:5432/direct_test?sslmode=verify-full"},
])
def test_review_rejects_bad_endpoint(changes):
    cfg=settings("/fixture/ca.crt","0"*64)
    cfg.update(changes)
    with pytest.raises(review.InvalidConfiguration):
        review.configuration(cfg)


def test_yandex_pins_are_independent():
    cfg={yandex._ENABLED:"1",yandex.ROLE_KEY:yandex._ROLE,
         yandex.URL_KEY:"postgresql://wokker_yandex_runtime:ci-only@db.fixture.test:5432/direct_test?sslmode=verify-full",
         yandex.MODE_KEY:"direct-custom",yandex.CA_KEY:"/fixture/ca.crt",
         yandex.HOST_PIN:"db.fixture.test",yandex.DB_PIN:"direct_test",yandex.CA_PIN:"0"*64}
    assert yandex.configuration(cfg).role==yandex._ROLE
    with pytest.raises(yandex.Unavailable):
        yandex.configuration(dict(cfg,**{yandex.HOST_PIN:"wrong.fixture.test"}))
    with pytest.raises(yandex.Unavailable):
        yandex.configuration(dict(cfg,**{yandex._ENABLED:"0"}))


def test_pinned_ca_snapshot_and_refusal(monkeypatch,tmp_path):
    for name in tuple(os.environ):
        if name.startswith("PG"):
            monkeypatch.delenv(name)
    source=tmp_path/"ca.pem"
    source.write_bytes(b"synthetic ca")
    digest=hashlib.sha256(source.read_bytes()).hexdigest()
    config=review.configuration(settings(str(source),digest))
    with helper.pinned_ca(config.ca_file,config.ca_sha256) as path:
        source.write_bytes(b"changed")
        assert Path(path).read_bytes()==b"synthetic ca"
    assert not Path(path).exists()
    with pytest.raises(helper.TransportUnqualified):
        with helper.pinned_ca(config.ca_file,config.ca_sha256):
            pytest.fail("unbundled bytes accepted")
    monkeypatch.setenv("PGHOSTADDR","127.0.0.2")
    with pytest.raises(helper.TransportUnqualified):
        with helper.pinned_ca(str(source),hashlib.sha256(source.read_bytes()).hexdigest()):
            pytest.fail("ambient override accepted")


def test_gate_direct_requires_explicit_pins(monkeypatch):
    cfg={"host":"db.fixture.test","port":"5432","dbname":"direct_test","user":gate.ROLE,
         "password":"ci-only","sslmode":"verify-full","sslrootcert":"/fixture/ca.crt"}
    for key in (gate.POOLER_HOST,gate.POOLER_PROJECT,gate.ca.FILE_ENV,gate.CREATOR_MODE,
                gate.DIRECT_FLAG,gate.HOST_PIN,gate.DB_PIN,gate.CA_PIN):
        monkeypatch.delenv(key,raising=False)
    assert gate._custom_pins(cfg) is None
    assert not gate._dsn_role_matches(cfg)
    with pytest.raises(gate.AdmissionBlocked):
        gate.Store(psycopg2.extensions.make_dsn(**cfg),cfg["dbname"],None,None)
    monkeypatch.setenv(gate.HOST_PIN,cfg["host"])
    with pytest.raises(ValueError):
        gate._custom_pins(cfg)
    monkeypatch.setenv(gate.DIRECT_FLAG,"1")
    monkeypatch.setenv(gate.DB_PIN,cfg["dbname"])
    monkeypatch.setenv(gate.CA_PIN,"0"*64)
    assert gate._custom_pins(cfg)==(cfg["host"],cfg["dbname"],"0"*64)
    for change in ({"hostaddr":"127.0.0.1"},{"service":"service"},{"user":"postgres"},{"port":"6543"}):
        with pytest.raises(ValueError):
            gate._custom_pins(dict(cfg,**change))
    monkeypatch.setenv(gate.CREATOR_MODE,"1")
    with pytest.raises(ValueError):
        gate._custom_pins(cfg)


@pytest.mark.skipif(not os.getenv("WOKKER_DIRECT_FIXTURE_CA"),reason="requires disposable TLS PG fixture")
def test_actual_tls_and_plaintext_backend(monkeypatch):
    for key in tuple(os.environ):
        if key.startswith("PG"):
            monkeypatch.delenv(key)
    path=os.getenv("WOKKER_DIRECT_FIXTURE_CA")
    config=review.configuration(settings(path,hashlib.sha256(Path(path).read_bytes()).hexdigest()))
    monkeypatch.setattr(review,"_failed_until",0.)
    with review._open(config,read_only=True,serializable=False,opener=None) as cur:
        cur.execute("SELECT current_database() AS name")
        assert cur.fetchone()["name"]=="direct_test"
    # Synthetic opener deliberately bypasses TLS, emulating unencrypted backend.
    def insecure(**kw):
        kw["sslmode"]="disable"
        return psycopg2.connect(**kw)
    with pytest.raises(review.DedicatedUnavailable):
        with review._open(config,read_only=True,serializable=False,opener=insecure):
            pytest.fail("plaintext backend accepted")
    with psycopg2.connect(host="db.fixture.test",port=5432,dbname="direct_test",
                          user="fixture",password="ci-only",sslmode="verify-full",
                          sslrootcert=path,gssencmode="disable") as conn:
        with conn.cursor() as cur:
            helper.require_backend_tls(cur)

    # The same explicitly pinned route is exercised via the shared gate's
    # actual constructor and connector, without provisioning a source grant.
    admin=psycopg2.connect(host="db.fixture.test",port=5432,dbname="direct_test",
        user="fixture",password="ci-only",sslmode="verify-full",sslrootcert=path)
    admin.autocommit=True
    try:
        with admin.cursor() as cur:
            cur.execute("CREATE ROLE wokker_iiko_gate_runtime LOGIN PASSWORD 'ci-only'")
        for key,value in ((gate.DIRECT_FLAG,"1"),(gate.HOST_PIN,"db.fixture.test"),
                          (gate.DB_PIN,"direct_test"),(gate.CA_PIN,config.ca_sha256)):
            monkeypatch.setenv(key,value)
        dsn=psycopg2.extensions.make_dsn(host="db.fixture.test",port=5432,dbname="direct_test",
            user=gate.ROLE,password="ci-only",sslmode="verify-full",sslrootcert=path)
        store=gate.Store(dsn,"direct_test",None,None)
        conn=store._connect()
        try:
            with conn.cursor() as cur:
                helper.require_backend_tls(cur)
                cur.execute("SELECT current_user")
                assert cur.fetchone()==(gate.ROLE,)
        finally:
            conn.close()
        monkeypatch.setenv(gate.HOST_PIN,"wrong.fixture.test")
        with pytest.raises(ValueError):
            store._connect()
    finally:
        with admin.cursor() as cur:
            cur.execute("DROP ROLE IF EXISTS wokker_iiko_gate_runtime")
        admin.close()
