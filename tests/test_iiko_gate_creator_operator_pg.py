"""Isolated PG16/17 same-owner ADMIN-only gate rehearsal, no provider or live secrets."""
import os
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg2
from psycopg2 import sql
from psycopg2.extensions import parse_dsn
import pytest

from utils import iiko_shared_admission as admission
from utils.iiko_shared_admission_core import Authority,METHODS

DSN=os.getenv("STOPLIST_DRAFT_TEST_DSN")
pytestmark=pytest.mark.skipif(not DSN or os.getenv("STOPLIST_DRAFT_TEST_ISOLATED")!="1",
                              reason="isolated PostgreSQL gate provisioning only")
OWNER=admission.OWNER
RUNTIME=admission.ROLE
ROLES=("postgres",OWNER,RUNTIME,"anon","authenticated","service_role")
PASSWORDS={"postgres":"fixture_creator_password","wokker_iiko_gate_runtime":"fixture_runtime_password"}
MIGRATION=Path(__file__).resolve().parents[1]/"docs/sql/iiko-shared-admission-review-only.sql"
KEY="fixture-only-common-company-key"
BINDING="fixture-only-binding-not-production-12345"
SALES={"appId":"fixture-sales-app","clientSecret":"fixture-sales-secret","apiKey":KEY}
ROSTER={"appId":"fixture-roster-app","clientSecret":"fixture-roster-secret","apiKey":KEY}
SOURCE="a"*64
PLAN="b"*64


@contextmanager
def connection(role=None):
    cfg=parse_dsn(DSN)
    assert cfg.get("host") in ("127.0.0.1","localhost") and cfg.get("dbname")=="stoplists_draft_test" and cfg.get("user")=="stoplists_fixture"
    if role is not None:
        cfg={**cfg,"user":role,"password":PASSWORDS[role]}
    db=psycopg2.connect(**cfg)
    try:
        with db:yield db
    finally:
        db.close()


def install(db,a,rev):
    with db.cursor() as cur:
        assert db.get_dsn_parameters()["user"]=="postgres"
        cur.execute("""CREATE ROLE wokker_iiko_gate_owner NOLOGIN NOINHERIT;
            CREATE ROLE wokker_iiko_gate_runtime LOGIN NOINHERIT PASSWORD 'fixture_runtime_password';
            GRANT wokker_iiko_gate_owner TO postgres WITH ADMIN FALSE, INHERIT FALSE, SET TRUE GRANTED BY postgres;
            GRANT CREATE ON DATABASE stoplists_draft_test TO wokker_iiko_gate_owner;
            SET LOCAL ROLE wokker_iiko_gate_owner;
            ALTER DEFAULT PRIVILEGES GRANT ALL ON TABLES TO anon,authenticated,service_role;
            ALTER DEFAULT PRIVILEGES GRANT ALL ON SCHEMAS TO anon,authenticated,service_role;
            RESET ROLE;""")
        cur.execute(MIGRATION.read_text())
        cur.execute("SET LOCAL ROLE wokker_iiko_gate_owner")
        # Synthetic known grant only. Actual installer must leave active FALSE
        # until separately approved all-caller cutover and never use this data.
        cur.execute("""INSERT INTO wokker_iiko_admission.account
            (account,revision,active,credential_fingerprint,owner_verified,shared_verified,
             account_seconds,bucket_seconds,lease_seconds,ledger_limit,creator_admin_only,
             company_key_verified,company_key_fingerprint,roster_credential_fingerprint,
             cloud_credential_fingerprint,cloud_plan_fingerprint,cloud_owner_verified)
            VALUES(%s,%s,TRUE,%s,TRUE,TRUE,2,30,30,10000,TRUE,TRUE,%s,%s,%s,%s,TRUE)""",
            (str(a),str(rev),admission.credential_fingerprint(SALES,BINDING),
             admission.company_key_fingerprint(KEY,BINDING),admission.credential_fingerprint(ROSTER,BINDING),SOURCE,PLAN))
        for bucket in set(METHODS.values()):
            cur.execute("INSERT INTO wokker_iiko_admission.method(account,bucket) VALUES(%s,%s)",(str(a),bucket))
        cur.execute("""RESET ROLE;
            REVOKE CREATE ON DATABASE stoplists_draft_test FROM wokker_iiko_gate_owner;
            REVOKE wokker_iiko_gate_owner FROM postgres GRANTED BY postgres;""")


@pytest.fixture
def created(monkeypatch):
    a,rev=uuid4(),uuid4()
    try:
        with connection() as db,db.cursor() as cur:
            cur.execute("SELECT count(*) FROM pg_roles WHERE rolname=ANY(%s)",(list(ROLES),))
            assert cur.fetchone()==(0,)
            cur.execute("""CREATE ROLE postgres LOGIN CREATEROLE CREATEDB BYPASSRLS NOINHERIT PASSWORD 'fixture_creator_password';
                CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN;
                ALTER DATABASE stoplists_draft_test OWNER TO postgres;""")
        with connection("postgres") as db,db.cursor() as cur:
            cur.execute("""CREATE TABLE public.fixture_legacy_gate_secret(value text);
                INSERT INTO public.fixture_legacy_gate_secret VALUES('synthetic private data');
                CREATE SCHEMA fixture_legacy_private;
                CREATE TABLE fixture_legacy_private.rows(value text);""")
        with pytest.raises(RuntimeError,match="fixture rollback"),connection("postgres") as db:
            install(db,a,rev)
            raise RuntimeError("fixture rollback")
        with connection() as db,db.cursor() as cur:
            cur.execute("""SELECT to_regnamespace('wokker_iiko_admission') IS NULL,
                count(*) FROM pg_roles WHERE rolname IN ('wokker_iiko_gate_owner','wokker_iiko_gate_runtime')""")
            assert cur.fetchone()==(True,0)
        with connection("postgres") as db:
            install(db,a,rev)
        with connection() as db,db.cursor() as cur:
            cur.execute("""SELECT r.rolname,m.admin_option,m.inherit_option,m.set_option,m.grantor=10
                FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
                JOIN pg_roles u ON u.oid=m.member WHERE r.rolname IN (%s,%s)
                  AND u.rolname='postgres' ORDER BY r.rolname""",(OWNER,RUNTIME))
            assert cur.fetchall()==[(OWNER,True,False,False,True),(RUNTIME,True,False,False,True)]
            cur.execute("SELECT has_database_privilege(%s,current_database(),'CREATE'),has_database_privilege(%s,current_database(),'CREATE')",(OWNER,RUNTIME))
            assert cur.fetchone()==(False,False)
        cfg=parse_dsn(DSN)
        local=f"host=127.0.0.1 port=5432 dbname={cfg['dbname']} user={RUNTIME} password=fixture_runtime_password"
        tls=local+" sslmode=verify-full"
        original=psycopg2.connect
        monkeypatch.setattr(admission.psycopg2,"connect",
            lambda *args,**kwargs:original(local,*args[1:],**kwargs) if args and args[0]==tls else original(*args,**kwargs))
        monkeypatch.setenv(admission.FLAG,"1")
        monkeypatch.setenv("WOKKER_IIKO_STOPLIST_CLOUD_READ","0")
        monkeypatch.setenv(admission.COMPANY_MODE,"1")
        authority=Authority(a,rev,False,True,True)
        def store(fp=SOURCE):
            return admission.Store(tls,cfg["dbname"],authority,fp,cloud_plan=PLAN,
                lane="stoplists",company_key=admission.company_key_fingerprint(KEY,BINDING))
        yield store
    finally:
        with connection() as db,db.cursor() as cur:
            cur.execute("ALTER DATABASE stoplists_draft_test OWNER TO stoplists_fixture")
            cur.execute("SELECT rolname FROM pg_roles WHERE rolname=ANY(%s)",(list(ROLES),))
            present=[x[0] for x in cur.fetchall()]
            if present:
                # PG17 can fail DROP OWNED BY multiple roles when one role has
                # synthetic default grants to another role in the same list.
                if OWNER in present and all(r in present for r in ("anon","authenticated","service_role")):
                    cur.execute("ALTER DEFAULT PRIVILEGES FOR ROLE wokker_iiko_gate_owner REVOKE ALL ON TABLES FROM anon,authenticated,service_role")
                    cur.execute("ALTER DEFAULT PRIVILEGES FOR ROLE wokker_iiko_gate_owner REVOKE ALL ON SCHEMAS FROM anon,authenticated,service_role")
                names=sql.SQL(",").join(map(sql.Identifier,present))
                cur.execute(sql.SQL("DROP OWNED BY {}").format(names))

                cur.execute(sql.SQL("DROP ROLE {}").format(names))


def test_opt_in_creator_mode_separate_runtime_and_checked_rotation(created,monkeypatch):
    # Strict default does not silently accept the new membership shape.
    with pytest.raises(admission.AdmissionBlocked,match="role_unqualified"):
        created().inspect_cloud_grant_off()
    monkeypatch.setenv(admission.CREATOR_MODE,"1")
    assert created().inspect_cloud_grant_off()=="grant_matches"
    with pytest.raises(psycopg2.errors.InsufficientPrivilege),connection("postgres") as db,db.cursor() as cur:
        cur.execute("SELECT * FROM wokker_iiko_admission.account")
    for stmt in ("SELECT * FROM public.fixture_legacy_gate_secret",
                 "SELECT * FROM fixture_legacy_private.rows",
                 "UPDATE wokker_iiko_admission.account SET company_key_verified=FALSE"):
        with pytest.raises(psycopg2.errors.InsufficientPrivilege),connection(RUNTIME) as db,db.cursor() as cur:
            cur.execute(stmt)

    def rotate(db,value,clean=True):
        with db.cursor() as cur:
            cur.execute("GRANT wokker_iiko_gate_owner TO postgres WITH ADMIN FALSE, INHERIT FALSE, SET TRUE GRANTED BY postgres; SET LOCAL ROLE wokker_iiko_gate_owner")
            cur.execute("UPDATE wokker_iiko_admission.account SET cloud_credential_fingerprint=%s WHERE owner IS NULL AND NOT held",(value,))
            assert cur.rowcount==1
            cur.execute("RESET ROLE")
            if clean:
                cur.execute("REVOKE wokker_iiko_gate_owner FROM postgres GRANTED BY postgres")
    with pytest.raises(RuntimeError),connection("postgres") as db:
        rotate(db,"c"*64)
        raise RuntimeError("fixture rollback")
    assert created().inspect_cloud_grant_off()=="grant_matches"
    with connection("postgres") as db:
        rotate(db,"c"*64)
    with pytest.raises(admission.AdmissionBlocked,match="cloud_scope_unqualified"):
        created().inspect_cloud_grant_off()
    assert created("c"*64).inspect_cloud_grant_off()=="grant_matches"
    # A committed outstanding SET grant is a fail-closed misconfiguration.
    with connection("postgres") as db:
        rotate(db,"c"*64,clean=False)
    with pytest.raises(admission.AdmissionBlocked):
        created("c"*64).inspect_cloud_grant_off()
    with connection("postgres") as db,db.cursor() as cur:
        cur.execute("REVOKE wokker_iiko_gate_owner FROM postgres GRANTED BY postgres")
        cur.execute("GRANT SELECT ON fixture_legacy_private.rows TO wokker_iiko_gate_runtime")
    with pytest.raises(admission.AdmissionBlocked,match="legacy_acl_unqualified"):
        created("c"*64).inspect_cloud_grant_off()
    with connection("postgres") as db,db.cursor() as cur:
        cur.execute("REVOKE SELECT ON fixture_legacy_private.rows FROM wokker_iiko_gate_runtime")
        cur.execute("CREATE FUNCTION public.fixture_gate_definer() RETURNS integer LANGUAGE sql SECURITY DEFINER AS 'SELECT 1'")
    with pytest.raises(admission.AdmissionBlocked,match="legacy_acl_unqualified"):
        created("c"*64).inspect_cloud_grant_off()
    with connection("postgres") as db,db.cursor() as cur:
        cur.execute("DROP FUNCTION public.fixture_gate_definer()")
    assert created("c"*64).inspect_cloud_grant_off()=="grant_matches"


def install_fixture_stat_extension(cur):
    # Actual extension catalog membership, not a forged pg_depend row or
    # stand-in view. No extension view contents are read in this test.
    cur.execute("""CREATE SCHEMA extensions;
        REVOKE ALL ON SCHEMA extensions FROM PUBLIC;
        CREATE EXTENSION pg_stat_statements WITH SCHEMA extensions;
        GRANT SELECT ON extensions.pg_stat_statements,extensions.pg_stat_statements_info TO PUBLIC;
        GRANT SELECT ON extensions.pg_stat_statements TO anon;""")


def test_exact_extension_metadata_runtime_access_drift(created,monkeypatch):
    monkeypatch.setenv(admission.CREATOR_MODE,"1")
    try:
        with connection() as db,db.cursor() as cur:
            install_fixture_stat_extension(cur)
        assert created().inspect_cloud_grant_off()=="grant_matches"
        monkeypatch.setenv("WOKKER_IIKO_STOPLIST_CLOUD_READ","1")
        with created().transaction():
            pass
        for grant,revoke in (
            ("GRANT USAGE ON SCHEMA extensions TO wokker_iiko_gate_runtime",
             "REVOKE USAGE ON SCHEMA extensions FROM wokker_iiko_gate_runtime"),
            ("GRANT USAGE ON SCHEMA extensions TO wokker_iiko_gate_owner",
             "REVOKE USAGE ON SCHEMA extensions FROM wokker_iiko_gate_owner"),
            ("GRANT SELECT ON extensions.pg_stat_statements TO wokker_iiko_gate_owner",
             "REVOKE SELECT ON extensions.pg_stat_statements FROM wokker_iiko_gate_owner"),
            ("GRANT SELECT(queryid) ON extensions.pg_stat_statements TO wokker_iiko_gate_runtime",
             "REVOKE SELECT(queryid) ON extensions.pg_stat_statements FROM wokker_iiko_gate_runtime"),
            ("GRANT USAGE ON SCHEMA extensions TO PUBLIC","REVOKE USAGE ON SCHEMA extensions FROM PUBLIC"),
        ):
            with connection() as db,db.cursor() as cur:
                cur.execute(grant)
            with pytest.raises(admission.AdmissionBlocked,match="legacy_acl_unqualified"),created().transaction():
                pytest.fail("extension ACL drift must block before a permit")
            with connection() as db,db.cursor() as cur:
                cur.execute(revoke)
            monkeypatch.setenv("WOKKER_IIKO_STOPLIST_CLOUD_READ","0")
            assert created().inspect_cloud_grant_off()=="grant_matches"
            monkeypatch.setenv("WOKKER_IIKO_STOPLIST_CLOUD_READ","1")
    finally:
        with connection() as db,db.cursor() as cur:
            cur.execute("DROP EXTENSION IF EXISTS pg_stat_statements; DROP SCHEMA IF EXISTS extensions")


def test_off_common_gate_checks_both_exact_lanes_without_env_switch(created,monkeypatch):
    monkeypatch.setenv(admission.FLAG,"0")
    monkeypatch.setenv(admission.COMPANY_MODE,"0")
    monkeypatch.setenv(admission.CREATOR_MODE,"0")
    stop=created()
    def sales(fp):
        return admission.Store(stop.dsn,stop.database,stop.authority,fp,lane="sales",company_key=stop.company_key)
    with pytest.raises(admission.AdmissionBlocked,match="account_unqualified"):
        stop._inspect_grant_off(inspection_modes=(True,True),second_store=sales("f"*64))
    assert stop._inspect_grant_off(inspection_modes=(True,True),
        second_store=sales(admission.credential_fingerprint(SALES,BINDING)))=="grant_matches"
    assert not admission.enabled() and not admission.company_key_mode()
    assert os.getenv(admission.CREATOR_MODE)=="0"
    with pytest.raises(admission.AdmissionBlocked,match="admission_off"),stop.transaction():
        pytest.fail("OFF inspection must not grant runtime access")


def test_exact_session_pooler_username_no_transaction_or_ssl_fallback(monkeypatch):
    project="abcdefghijklmnopqrst"
    host="aws-7-eu-west-1.pooler.supabase.com"
    monkeypatch.setenv(admission.POOLER_HOST,host)
    monkeypatch.setenv(admission.POOLER_PROJECT,project)
    authority=Authority(uuid4(),uuid4(),False,True,True)
    base=f"host={host} port=5432 dbname=postgres user={RUNTIME}.{project} sslmode=verify-full sslrootcert=/fixture/ca.crt"
    admission.Store(base,"postgres",authority,SOURCE)
    for wrong in (base.replace("5432","6543"),base.replace(project,"z"*20),
                  base.replace(host,"evil.example"),base.replace("verify-full","require"),
                  base.replace(" sslrootcert=/fixture/ca.crt",""),
                  base+" hostaddr=127.0.0.1",base.replace(RUNTIME+"."+project,RUNTIME)):
        with pytest.raises(admission.AdmissionBlocked,match="store_unqualified"):
            admission.Store(wrong,"postgres",authority,SOURCE)

def test_owner_common_preflight_exact_credential_and_plan(created,monkeypatch):
    from datetime import datetime,timezone,timedelta
    import json
    from utils import iiko_stoplists_cloud as cloud,iiko_stoplists_owner_preflight as owner
    st=created()
    org,group=str(uuid4()),str(uuid4())
    raw=json.dumps({"organizations":[[org,"fixture-city"]],"groups":[[org,group]],
        "valid_until":(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()})
    fp,pfp=cloud.fingerprints_v2(ROSTER,raw,BINDING)
    with connection() as db,db.cursor() as cur:
        cur.execute("""UPDATE wokker_iiko_admission.account
            SET cloud_credential_fingerprint=%s,cloud_plan_fingerprint=%s,cloud_reuses_roster_verified=TRUE""",(fp,pfp))
    for k,v in ((admission.FLAG,"0"),(admission.COMPANY_MODE,"0"),(admission.CREATOR_MODE,"0"),
        (cloud.AUTH_MODE_ENV,"v2"),(cloud.REUSE_ROSTER_ENV,"1"),(cloud.PLAN_ENV,raw),(owner.SELECTION_ENV,'["fixture-city"]'),
        ("WOKKER_IIKO_SHARED_ADMISSION_SCOPE",str(st.authority.account)),
        ("WOKKER_IIKO_SHARED_ADMISSION_REVISION",str(st.authority.revision)),
        ("WOKKER_IIKO_SHARED_ADMISSION_BINDING_KEY",BINDING),
        ("WOKKER_IIKO_SHARED_ADMISSION_DSN",st.dsn),("WOKKER_IIKO_SHARED_ADMISSION_DB",st.database)):
        monkeypatch.setenv(k,v)
    for k,v in SALES.items():monkeypatch.setenv(admission._CREDENTIALS[k],v)
    for k,v in ROSTER.items():monkeypatch.setenv(admission._ROSTER_CREDENTIALS[k],v)
    result=owner.common_grant_off()
    assert result=={"status":"grant_matches","both_lanes_verified":True,"provider_calls":0,"publication_allowed":False}
    monkeypatch.setenv(admission._CREDENTIALS["clientSecret"],"fixture-wrong-sales")
    result=owner.common_grant_off()
    assert result["status"]=="account_unqualified" and not result["both_lanes_verified"]
    assert not admission.enabled() and not admission.company_key_mode()

def test_operator_tls_preflight_refuses_unapproved_dsn_without_connect(tmp_path,monkeypatch):
    from hashlib import sha256
    from utils import iiko_stoplists_owner_preflight as owner
    from utils import iiko_stoplists_cloud as cloud
    for name in (admission.FLAG,admission.COMPANY_MODE,admission.CREATOR_MODE,cloud.FLAG):monkeypatch.setenv(name,"0")
    project="abcdefghijklmnopqrst"
    host="aws-7-eu-west-1.pooler.supabase.com"
    cert=tmp_path/"fixture-ca.crt"
    cert.write_bytes(b"fixture certificate bytes")
    for k,v in ((admission.POOLER_PROJECT,project),(admission.POOLER_HOST,host),
        ("WOKKER_IIKO_SHARED_ADMISSION_CA_FILE",str(cert)),
        ("WOKKER_IIKO_SHARED_ADMISSION_CA_SHA256",sha256(cert.read_bytes()).hexdigest()),
        ("WOKKER_IIKO_SHARED_ADMISSION_DB","postgres")):monkeypatch.setenv(k,v)
    calls=[]
    def reject_connect(*a,**kw):
        calls.append(True)
        raise ValueError("fixture-only")
    monkeypatch.setattr(admission.psycopg2,"connect",reject_connect)
    base=f"host={host} port=5432 dbname=postgres user=postgres.{project} sslmode=verify-full sslrootcert={cert}"
    for wrong in (base.replace("verify-full","require"),base.replace("5432","6543"),
                  base.replace(host,"evil.example"),base.replace(project,"z"*20)):
        assert not owner.operator_transport_off(wrong)["dsn_matches"]
    assert not calls
    monkeypatch.setenv("WOKKER_IIKO_SHARED_ADMISSION_CA_SHA256","f"*64)
    result=owner.operator_transport_off(base)
    assert result["dsn_matches"] and not result["ca_matches"] and not calls
    monkeypatch.setenv("WOKKER_IIKO_SHARED_ADMISSION_CA_SHA256",sha256(cert.read_bytes()).hexdigest())
    result=owner.operator_transport_off(base)
    assert result["dsn_matches"] and result["ca_matches"] and not result["tls_verified"] and calls==[True]
    assert set(result)=={"dsn_matches","ca_matches","tls_verified","operator_role_verified","provider_calls","publication_allowed"}

def test_staged_nologin_and_once_transition_real_pg(monkeypatch,tmp_path):
    from utils import iiko_gate_provision_once as provision
    stage=Path(__file__).resolve().parents[1]/"docs/sql/iiko-shared-admission-stage-review-only.sql"
    assert provision._STAGE_FINGERPRINT in stage.read_text()
    assert MIGRATION.read_text() in stage.read_text()
    a,rev=uuid4(),uuid4()
    password="fixture_only_runtime_password_32_or_more"
    try:
        with connection() as db,db.cursor() as cur:
            cur.execute("SELECT count(*) FROM pg_roles WHERE rolname=ANY(%s)",(list(ROLES),))
            assert cur.fetchone()==(0,)
            cur.execute("""CREATE ROLE postgres LOGIN CREATEROLE CREATEDB BYPASSRLS NOINHERIT PASSWORD 'fixture_creator_password';
                CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN;
                ALTER DATABASE stoplists_draft_test OWNER TO postgres;""")
        with connection("postgres") as db,db.cursor() as cur:
            cur.execute("CREATE TABLE public.fixture_stage_legacy(value text); GRANT SELECT ON public.fixture_stage_legacy TO PUBLIC")
        with pytest.raises(psycopg2.Error),connection("postgres") as db,db.cursor() as cur:
            cur.execute(stage.read_text())
        with connection() as db,db.cursor() as cur:
            cur.execute("SELECT to_regnamespace('wokker_iiko_admission') IS NULL,count(*) FROM pg_roles WHERE rolname IN (%s,%s)",(OWNER,RUNTIME))
            assert cur.fetchone()==(True,0)
        with connection("postgres") as db,db.cursor() as cur:
            cur.execute("REVOKE ALL ON public.fixture_stage_legacy FROM PUBLIC")
        with connection() as db,db.cursor() as cur:
            cur.execute("""CREATE SCHEMA extensions; REVOKE ALL ON SCHEMA extensions FROM PUBLIC;
                CREATE VIEW extensions.pg_stat_statements AS SELECT 1 AS fixture;
                GRANT SELECT ON extensions.pg_stat_statements TO PUBLIC""")
        with pytest.raises(psycopg2.Error,match="stage_acl_unqualified"),connection("postgres") as db,db.cursor() as cur:
            cur.execute(stage.read_text())
        with connection() as db,db.cursor() as cur:
            cur.execute("SELECT to_regnamespace('wokker_iiko_admission') IS NULL,count(*) FROM pg_roles WHERE rolname IN (%s,%s)",(OWNER,RUNTIME))
            assert cur.fetchone()==(True,0)
            cur.execute("DROP VIEW extensions.pg_stat_statements; DROP SCHEMA extensions")
            install_fixture_stat_extension(cur)
            cur.execute("GRANT USAGE ON SCHEMA extensions TO PUBLIC")
        with pytest.raises(psycopg2.Error,match="stage_acl_unqualified"),connection("postgres") as db,db.cursor() as cur:
            cur.execute(stage.read_text())
        with connection() as db,db.cursor() as cur:
            cur.execute("SELECT to_regnamespace('wokker_iiko_admission') IS NULL,count(*) FROM pg_roles WHERE rolname IN (%s,%s)",(OWNER,RUNTIME))
            assert cur.fetchone()==(True,0)
            cur.execute("REVOKE USAGE ON SCHEMA extensions FROM PUBLIC")
        with connection("postgres") as db,db.cursor() as cur:
            cur.execute(stage.read_text())
        with connection() as db,db.cursor() as cur:
            cur.execute("SELECT rolname,rolcanlogin FROM pg_roles WHERE rolname IN (%s,%s) ORDER BY rolname",(OWNER,RUNTIME))
            assert cur.fetchall()==[(OWNER,False),(RUNTIME,False)]
            cur.execute("SELECT count(*) FROM wokker_iiko_admission.account")
            assert cur.fetchone()==(0,)
        local=f"host=127.0.0.1 port=5432 dbname=stoplists_draft_test user={RUNTIME} password={password} sslmode=verify-full"
        st=admission.Store(local,"stoplists_draft_test",Authority(a,rev,False,True,True),SOURCE,cloud_plan=PLAN,
            lane="stoplists",company_key=admission.company_key_fingerprint(KEY,BINDING),
            reused_roster=admission.credential_fingerprint(ROSTER,BINDING))
        args=(st,admission.credential_fingerprint(SALES,BINDING),password,(2,30,30,10000))
        with pytest.raises(RuntimeError,match="fixture rollback"),connection("postgres") as db,db.cursor() as cur:
            provision._transition(cur,*args)
            raise RuntimeError("fixture rollback")
        with connection() as db,db.cursor() as cur:
            cur.execute("SELECT rolcanlogin FROM pg_roles WHERE rolname=%s",(RUNTIME,))
            assert cur.fetchone()==(False,)
            cur.execute("SELECT count(*) FROM wokker_iiko_admission.account")
            assert cur.fetchone()==(0,)
        with connection("postgres") as db,db.cursor() as cur:
            provision._transition(cur,*args)
        with connection() as db,db.cursor() as cur:
            cur.execute("SELECT active,cloud_reuses_roster_verified FROM wokker_iiko_admission.account")
            assert cur.fetchall()==[(False,True)]
            cur.execute("SELECT count(*) FROM wokker_iiko_admission.method")
            assert cur.fetchone()==(len(set(METHODS.values())),)
        cfg=parse_dsn(DSN)
        cfg.update(user=RUNTIME,password=password)
        runtime=psycopg2.connect(**cfg)
        try:
            with runtime,runtime.cursor() as cur:
                cur.execute("SELECT current_user,session_user")
                assert cur.fetchone()==(RUNTIME,RUNTIME)
                monkeypatch.setenv(admission.COMPANY_MODE,"0")
                monkeypatch.setenv(admission.CREATOR_MODE,"0")
                st._verify(cur,lock_account=False,inspection_modes=(True,True))
        finally:
            runtime.close()
        with pytest.raises(ValueError),connection("postgres") as db,db.cursor() as cur:
            provision._transition(cur,*args)
        attempt=uuid4()
        provision._reserve(attempt,tmp_path)
        with pytest.raises(FileExistsError):provision._reserve(attempt,tmp_path)
        marker=next(tmp_path.iterdir())
        assert password not in marker.read_text()
    finally:
        with connection() as db,db.cursor() as cur:
            cur.execute("DROP EXTENSION IF EXISTS pg_stat_statements; DROP SCHEMA IF EXISTS extensions CASCADE")
            cur.execute("ALTER DATABASE stoplists_draft_test OWNER TO stoplists_fixture")
            cur.execute("SELECT rolname FROM pg_roles WHERE rolname=ANY(%s)",(list(ROLES),))
            present=[x[0] for x in cur.fetchall()]
            if present:
                names=sql.SQL(",").join(map(sql.Identifier,present))
                cur.execute(sql.SQL("DROP OWNED BY {}").format(names))
                cur.execute(sql.SQL("DROP ROLE {}").format(names))


def test_provision_default_off_and_expired_no_attempt(monkeypatch):
    from utils import iiko_gate_provision_once as provision
    from datetime import datetime,timezone,timedelta
    for name in (admission.FLAG,admission.COMPANY_MODE,admission.CREATOR_MODE):monkeypatch.setenv(name,"0")
    monkeypatch.delenv(provision.FLAG,raising=False)
    assert provision.run_once("not-a-dsn")=="off"
    monkeypatch.setenv(provision.FLAG,str(uuid4()))
    monkeypatch.setenv(provision.UNTIL,(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat())
    assert provision.run_once("not-a-dsn")=="unqualified"

def test_provision_plan_approval_exact_bytes(monkeypatch):
    from hashlib import sha256
    from utils import iiko_gate_provision_once as provision,iiko_stoplists_cloud as cloud
    raw='{"fixture":true}'
    monkeypatch.setenv(cloud.PLAN_ENV,raw)
    monkeypatch.setenv(provision.PLAN_APPROVAL,sha256(raw.encode()).hexdigest())
    assert provision._approved_plan_hash()==sha256(raw.encode()).hexdigest()
    monkeypatch.setenv(cloud.PLAN_ENV,raw+" ")
    with pytest.raises(ValueError):provision._approved_plan_hash()

def test_derived_operator_dsn_same_project_no_fallback(monkeypatch,tmp_path):
    from utils import iiko_gate_provision_once as provision,iiko_stoplists_cloud as cloud
    from hashlib import sha256
    cert=tmp_path/"fixture-ca.crt"
    cert.write_bytes(b"fixture certificate bytes")
    project="abcdefghijklmnopqrst"
    host="aws-7-eu-west-1.pooler.supabase.com"
    for k,v in ((admission.POOLER_PROJECT,project),(admission.POOLER_HOST,host),
        ("WOKKER_IIKO_SHARED_ADMISSION_CA_FILE",str(cert)),
        ("WOKKER_IIKO_SHARED_ADMISSION_CA_SHA256",sha256(cert.read_bytes()).hexdigest()),
        ("WOKKER_IIKO_SHARED_ADMISSION_DB","postgres"),(admission.FLAG,"0"),(admission.COMPANY_MODE,"0"),
        (admission.CREATOR_MODE,"0"),(cloud.FLAG,"0")):monkeypatch.setenv(k,v)
    legacy=f"host={host} port=6543 dbname=postgres user=postgres.{project} password=fixture_secret sslmode=require"
    monkeypatch.setenv("DATABASE_URL",legacy)
    derived=provision._derive_operator_dsn(legacy)
    cfg=parse_dsn(derived)
    assert cfg=={"host":host,"port":"5432","dbname":"postgres","user":"postgres."+project,
                 "password":"fixture_secret","sslmode":"verify-full","sslrootcert":str(cert)}
    assert os.getenv("DATABASE_URL")==legacy
    for wrong in (legacy.replace(host,"evil.example"),legacy.replace(project,"z"*20),
                  legacy.replace("postgres."+project,RUNTIME+"."+project),legacy.replace("dbname=postgres","dbname=other"),
                  legacy.replace("6543","1111"),legacy.replace(host,host+",evil.example"),
                  legacy+" hostaddr=127.0.0.1",legacy+" options='-c role=other'",legacy+" service=other",
                  legacy+" passfile=/fixture/passfile"):
        with pytest.raises(ValueError):provision._derive_operator_dsn(wrong)
        assert not provision.derived_operator_transport_off(wrong)["dsn_matches"]
    calls=[]
    def proof(value):
        assert parse_dsn(value)==cfg
        calls.append(True)
        return {"dsn_matches":True,"ca_matches":True,"tls_verified":False,
                "operator_role_verified":False,"provider_calls":0,"publication_allowed":False}
    monkeypatch.setattr(provision.owner,"operator_transport_off",proof)
    result=provision.derived_operator_transport_off(legacy)
    assert result=={"dsn_matches":True,"ca_matches":True,"tls_verified":False,
                   "operator_role_verified":False,"provider_calls":0,"publication_allowed":False}
    assert "fixture_secret" not in str(result) and os.getenv("DATABASE_URL")==legacy and calls==[True]
    monkeypatch.setenv(admission.FLAG,"1")
    assert not provision.derived_operator_transport_off(legacy)["dsn_matches"] and calls==[True]

def test_exact_official_bundled_ca_selector_and_runtime_dsn(monkeypatch):
    from hashlib import sha256
    import ssl
    from utils import iiko_supabase_ca as ca
    monkeypatch.setenv(ca.FILE_ENV,ca.BUNDLE_SELECTOR)
    monkeypatch.setenv(ca.HASH_ENV,ca.BUNDLE_SHA256)
    path=Path(ca.validated_path())
    assert path.name=="supabase-prod-ca-2021.crt"
    assert sha256(path.read_bytes()).hexdigest()==ca.BUNDLE_SHA256
    assert sha256(ssl.PEM_cert_to_DER_cert(path.read_text())).hexdigest()=="807025ad50d4ed219d2c9c7d299c004f824eb00cf7f65afef607d07b72e6cafa"
    project="abcdefghijklmnopqrst"
    host="aws-7-eu-west-1.pooler.supabase.com"
    monkeypatch.setenv(admission.POOLER_HOST,host)
    monkeypatch.setenv(admission.POOLER_PROJECT,project)
    authority=Authority(uuid4(),uuid4(),False,True,True)
    base=f"host={host} port=5432 dbname=postgres user={RUNTIME}.{project} sslmode=verify-full sslrootcert=bundled"
    runtime=admission.Store(base,"postgres",authority,SOURCE)
    assert parse_dsn(runtime.dsn)["sslrootcert"]==str(path)
    monkeypatch.setenv(ca.HASH_ENV,"a"*64)
    with pytest.raises(ValueError):ca.validated_path()
    with pytest.raises(admission.AdmissionBlocked,match="store_unqualified"):admission.Store(base,"postgres",authority,SOURCE)
    monkeypatch.delenv(ca.FILE_ENV)
    with pytest.raises(admission.AdmissionBlocked,match="store_unqualified"):admission.Store(base,"postgres",authority,SOURCE)
    monkeypatch.setenv(ca.FILE_ENV,"bundled-near-match")
    with pytest.raises(ValueError):ca.validated_path()

def test_detailed_derived_operator_tls_reason_stages(monkeypatch,tmp_path):
    from hashlib import sha256
    from types import SimpleNamespace
    from utils import iiko_gate_provision_once as provision,iiko_stoplists_cloud as cloud
    cert=tmp_path/"fixture-ca.crt"
    cert.write_bytes(b"fixture certificate bytes")
    project="abcdefghijklmnopqrst"
    host="aws-7-eu-west-1.pooler.supabase.com"
    for k,v in ((admission.POOLER_PROJECT,project),(admission.POOLER_HOST,host),
        ("WOKKER_IIKO_SHARED_ADMISSION_CA_FILE",str(cert)),
        ("WOKKER_IIKO_SHARED_ADMISSION_CA_SHA256",sha256(cert.read_bytes()).hexdigest()),
        ("WOKKER_IIKO_SHARED_ADMISSION_DB","postgres"),(admission.FLAG,"0"),(admission.COMPANY_MODE,"0"),
        (admission.CREATOR_MODE,"0"),(cloud.FLAG,"0")):monkeypatch.setenv(k,v)
    legacy=f"host={host} port=6543 dbname=postgres user=postgres.{project} password=fixture_secret sslmode=require"
    calls=[]
    def connect(*args,**kwargs):
        calls.append(True)
        raise ValueError("private fixture_secret error must not escape")
    monkeypatch.setattr(admission.psycopg2,"connect",connect)
    def result(dsn=legacy):
        value=provision.derived_operator_transport_off(dsn,detailed=True)
        assert set(value)=={"dsn_matches","ca_matches","tls_verified","operator_role_verified","provider_calls","publication_allowed","reason"}
        assert value["provider_calls"]==0 and value["publication_allowed"] is False
        assert "fixture_secret" not in str(value) and host not in str(value)
        return value
    assert result("not-a-dsn")["reason"]=="legacy_dsn_unparseable"
    assert result(legacy.replace(host,"evil.example"))["reason"]=="legacy_endpoint_unqualified"
    assert result(legacy.replace(" password=fixture_secret",""))["reason"]=="legacy_credential_unqualified"
    assert result(legacy+" hostaddr=127.0.0.1")["reason"]=="legacy_parameters_unqualified"
    monkeypatch.setenv("WOKKER_IIKO_SHARED_ADMISSION_CA_SHA256","f"*64)
    assert result()["reason"]=="ca_unqualified"
    assert calls==[]
    monkeypatch.setenv("WOKKER_IIKO_SHARED_ADMISSION_CA_SHA256",sha256(cert.read_bytes()).hexdigest())
    r=result()
    assert r["reason"]=="connection_unavailable" and r["dsn_matches"] and r["ca_matches"] and not r["tls_verified"]
    assert calls==[True]
    class Fake:
        def __init__(self,client=True,backend=True,role=True,readonly="on"):
            self.info=SimpleNamespace(ssl_in_use=client)
            self.backend,self.role,self.readonly=backend,role,readonly
            self.query=""
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def close(self):pass
        def set_session(self,**kwargs):assert kwargs["readonly"] is True
        def cursor(self):return self
        def execute(self,query,*args):self.query=query
        def fetchone(self):
            if "transaction_read_only" in self.query:return (self.readonly,)
            if "pg_stat_ssl" in self.query:return (self.backend,)
            if "current_user" in self.query:return (self.role,)
            raise AssertionError("unexpected diagnostic query")
    for fake,reason in ((Fake(client=False),"client_tls_unqualified"),
                        (Fake(readonly="off"),"readonly_unqualified"),
                        (Fake(backend=False),"backend_tls_false"),
                        (Fake(backend=None),"backend_tls_unqualified"),
                        (Fake(role=False),"role_unqualified"),
                        (Fake(),"verified")):
        monkeypatch.setattr(admission.psycopg2,"connect",lambda *a,**kw:fake)
        r=result()
        assert r["reason"]==reason
        assert r["operator_role_verified"] is (reason=="verified")
        if reason=="backend_tls_false":assert r["dsn_matches"] and r["ca_matches"] and not r["tls_verified"]
        if reason=="role_unqualified":assert r["tls_verified"] and not r["operator_role_verified"]
    monkeypatch.setenv(admission.FLAG,"1")
    assert result()["reason"]=="flags_not_off"
