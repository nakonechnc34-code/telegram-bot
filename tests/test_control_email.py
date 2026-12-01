"""Email delivery tests use fake SMTP only; no external mail is sent."""
import asyncio
import hashlib
import json
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
import smtplib

import pytest
from routes import control, control_email as mail


def rule(email="audit@example.com",scope="all",restaurant_key="",manager_id="",category="all"):
    return dict(email=email,scope=scope,restaurant_key=restaurant_key,manager_id=manager_id,category=category)


def payload(rules=None,**extra):
    return dict(enabled=True,resubmit=True,revision=0,acknowledged=True,
                rules=[rule()] if rules is None else rules)|extra


@pytest.mark.parametrize("body",[
    payload(acknowledged=False),payload(enabled="true"),payload(revision=True),payload([]),
    payload([rule("bad\r\nBcc: other@example.com")]),payload([rule("a..b@example.com")]),
    payload([rule(scope="restaurant")]),payload([rule(scope="territory",manager_id="0")]),
    payload([rule(category="unknown")]),payload([rule("x@bad..com")]),
])
def test_bad_rules(body):
    with pytest.raises(ValueError):
        mail.validate_settings(body)


def test_rules_normalize_deduplicate():
    assert mail.validate_settings(payload([rule("audit@EXAMPLE.COM"),rule()]))==[rule()]


@pytest.mark.parametrize("user",[
    None,{"user_id":1,"is_super_admin":True,"control_client_kind":"mobile"},
    {"user_id":1,"position":"УС","permissions":{"control_access":True},"control_client_kind":"desktop"},
    {"user_id":1,"is_super_admin":True,"is_fired":True,"control_client_kind":"desktop"},
])
def test_settings_api_denies_before_database(monkeypatch,user):
    monkeypatch.setattr(control,"control_user",AsyncMock(return_value=user))
    pool=Mock(side_effect=AssertionError("unauthorized database access"))
    monkeypatch.setattr(mail.db,"get_pool",pool)
    request=SimpleNamespace(app={},json=AsyncMock(return_value=payload()))
    assert asyncio.run(mail.get_settings(request)).status==403
    assert asyncio.run(mail.save_settings(request)).status==403
    pool.assert_not_called()


def sample_report():
    return dict(id="42",title="Аудит <script>",restaurant_name="Океания",completed_at="2026-12-01T22:00:00+00:00",
                score=92,summary={"passed":46,"failed":4},critical_count=0)


def test_single_named_pdf_and_escaped_html():
    pdf=b"%PDF-1.4\n%%EOF"
    msg=mail.make_message(sample_report(),pdf,"audit@example.com","sender@example.com",
                          {"id":5,"report_revision":2,"resubmitted":True})
    assert msg["To"]=="audit@example.com"
    assert msg["Message-ID"]=="<control-report-5@wokkeruser.ru>"
    assert "92%" in msg["Subject"]
    parts=list(msg.iter_attachments())
    assert len(parts)==1 and parts[0].get_content_type()=="application/pdf"
    assert parts[0].get_payload(decode=True)==pdf
    assert parts[0].get_filename()=="WOKKER — Океания — Аудит  script — 2026-12-02 — 42.pdf"
    body=msg.get_body(preferencelist=("html",)).get_content()
    assert "&lt;script&gt;" in body and "<script>" not in body
    assert "https://wokkeruser.ru/control/operational#id=42" in body
    with pytest.raises(ValueError):
        mail.make_message(sample_report(),b"not pdf","audit@example.com","sender@example.com",
                          {"id":5,"report_revision":2,"resubmitted":True})


@pytest.mark.parametrize("error,expected",[
    (None,("sent",None)),
    (smtplib.SMTPDataError(451,b"temporary"),("retry","smtp_rejected")),
    (smtplib.SMTPDataError(550,b"permanent"),("failed","smtp_rejected")),
    (TimeoutError(),("unknown","smtp_acceptance_unknown")),
])
def test_tls_smtp_acceptance(monkeypatch,error,expected):
    client=Mock()
    client.send_message.return_value={}
    client.send_message.side_effect=error
    constructor=Mock(return_value=client)
    monkeypatch.setattr(mail.smtplib,"SMTP_SSL",constructor)
    config=("smtp.example.com",465,"sender","test-only","sender@example.com","ssl")
    assert mail.send_mail(config,Mock(),"audit@example.com")==expected
    client.login.assert_called_once_with("sender","test-only")
    assert client.send_message.call_args.kwargs["to_addrs"]==["audit@example.com"]
    assert constructor.call_args.kwargs["context"].check_hostname
    client.close.assert_called_once()


def test_connection_error_retry(monkeypatch):
    monkeypatch.setattr(mail.smtplib,"SMTP_SSL",Mock(side_effect=OSError()))
    assert mail.send_mail(("smtp.example.com",465,"sender","test-only","sender@example.com","ssl"),
                          Mock(),"audit@example.com")==("retry","smtp_connection")


def test_postgres_email_outbox_lifecycle():
    import asyncpg
    dsn=os.getenv("CONTROL_TEST_DSN")
    if not dsn: pytest.skip("CONTROL_TEST_DSN is not configured")

    async def run():
        conn=await asyncpg.connect(dsn)
        tx=conn.transaction()
        await tx.start()
        class Single:
            @asynccontextmanager
            async def acquire(self):
                yield conn
        try:
            await conn.execute("INSERT INTO restaurants(key,name) VALUES ('email-ci-a','Email CI A'),('email-ci-b','Email CI B')")
            await conn.execute("""INSERT INTO users(user_id,full_name,login,position,restaurant_key,is_super_admin,permissions)
                VALUES (986001,'CI admin','email-ci-admin','Администратор','email-ci-a',TRUE,'{}'),
                (986002,'CI TU','email-ci-tu','Территориальный управляющий','email-ci-a',FALSE,'{"control_access":true}')""")
            await conn.execute("UPDATE restaurants SET territory_manager_id=986002 WHERE key='email-ci-a'")
            token="e"*64
            await conn.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,986001,'desktop')",
                               hashlib.sha256(token.encode()).hexdigest())
            template=await conn.fetchval("INSERT INTO control_templates(title,created_by) VALUES ('CI email',986001) RETURNING id")
            definition={"title":"CI email","category":"audit","sections":[{"title":"Кухня","questions":[{"text":"Чистота","type":"yes_no_na","weight":1}]}]}
            version=await conn.fetchval("INSERT INTO control_template_versions(template_id,version,definition) VALUES($1,1,$2::jsonb) RETURNING id",template,json.dumps(definition))
            async def new(key):
                return await conn.fetchval("""INSERT INTO control_checks(restaurant_key,version_id,assigned_by,due_at)
                  VALUES($1,$2,986001,NOW()+random()*INTERVAL '1 day') RETURNING id""",key,version)
            async def complete(cid):
                await conn.execute("""UPDATE control_checks SET completed_at=NOW(),completed_by=986001,
                    answers='{"0:0":"yes"}'::jsonb,score=100,report_state='active' WHERE id=$1""",cid)
            async def settings(body):
                return await mail.save_settings(SimpleNamespace(app={},path="/api/control/email/settings/save",
                    headers={"Authorization":"Bearer "+token},json=AsyncMock(return_value=body)))
            async def jobs(cid):
                return await conn.fetch("SELECT recipient,status,report_revision,resubmitted FROM control_email_outbox WHERE check_id=$1 ORDER BY recipient,report_revision",cid)
            cfg=("smtp.example.com",465,"sender","test-only","sender@example.com","ssl")
            with patch.object(mail.db,"get_pool",return_value=Single()):
                before=await new("email-ci-a")
                await complete(before)
                assert not await jobs(before)
                rules=[rule("audit@example.com",scope="restaurant",restaurant_key="email-ci-a",category="audit"),
                       rule("audit@example.com",scope="territory",manager_id="986002"),
                       rule("other@example.com",scope="restaurant",restaurant_key="email-ci-b"),
                       rule("wrong@example.com",scope="all",category="checklist")]
                response=await settings(payload(rules))
                assert response.status==200,response.body
                assert (await settings(payload(rules))).status==409
                cid=await new("email-ci-a")
                await complete(cid)
                assert [(j["recipient"],j["status"]) for j in await jobs(cid)]==[("audit@example.com","pending")]
                with patch.object(mail,"send_mail",return_value=("sent",None)) as smtp:
                    assert await mail.process_one({},cfg)
                    assert smtp.call_count==1
                    msg=smtp.call_args.args[1]
                    assert str(msg["To"])=="audit@example.com"
                    assert len(list(msg.iter_attachments()))==1
                assert (await jobs(cid))[0]["status"]=="sent"
                await complete(cid)
                assert len(await jobs(cid))==1
                await conn.execute("UPDATE control_checks SET completed_at=NULL,report_state='rework',report_revision=1 WHERE id=$1",cid)
                await conn.execute("UPDATE control_checks SET report_revision=2 WHERE id=$1",cid)
                await complete(cid)
                assert len(await jobs(cid))==2 and (await jobs(cid))[-1]["resubmitted"]
                with patch.object(mail,"send_mail",return_value=("retry","smtp_rejected")) as smtp:
                    assert await mail.process_one({},cfg)
                    assert smtp.call_count==1
                assert (await jobs(cid))[-1]["status"]=="retry"
                await conn.execute("UPDATE control_email_outbox SET next_attempt_at=NOW() WHERE check_id=$1 AND status='retry'",cid)
                assert (await settings(payload(rules,enabled=False,revision=1))).status==200
                with patch.object(mail,"send_mail") as smtp:
                    assert not await mail.process_one({},cfg)
                    smtp.assert_not_called()
                assert (await jobs(cid))[-1]["status"]=="cancelled"
                assert (await settings(payload(rules,enabled=True,revision=2))).status==200
                assert not await mail.process_one({},cfg)
                assert not await jobs(before)
        finally:
            await tx.rollback()
            await conn.close()
    asyncio.run(run())
