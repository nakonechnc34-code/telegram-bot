from contextlib import contextmanager
import os
from pathlib import Path
from uuid import uuid4

import pytest

from utils import wokker_notification_delivery as delivery
from utils.wokker_notification_delivery import ProviderOutcome


def test_retry_classifier_requires_validated_exact_quota_rejection():
    assert delivery.classify_provider_reply(429, "RESOURCE_EXHAUSTED") is ProviderOutcome.UNCERTAIN
    assert delivery.classify_provider_reply(503, "UNAVAILABLE", validated_fcm_error=True) is ProviderOutcome.UNCERTAIN
    assert delivery.classify_provider_reply() is ProviderOutcome.UNCERTAIN
    assert delivery.classify_provider_reply(429, "RESOURCE_EXHAUSTED", validated_fcm_error=True) is (
        ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION
    )
    assert delivery.classify_provider_reply(200) is ProviderOutcome.UNCERTAIN
    assert delivery.classify_provider_reply(200, validated_accepted=True) is ProviderOutcome.ACCEPTED
    assert delivery.classify_provider_reply(404, "NOT_FOUND", validated_fcm_error=True) is ProviderOutcome.REJECTED


@pytest.fixture
def isolated_delivery_db():
    dsn=os.getenv("WOKKER_WORK_CI_DSN")
    if dsn != "postgresql://ci:ci@127.0.0.1:5432/wokker_work_ci":
        pytest.skip("requires dedicated disposable work notifications PostgreSQL service")
    import psycopg2
    from psycopg2 import sql
    schema=sql.Identifier("delivery_"+uuid4().hex)
    @contextmanager
    def open_tx():
        db=psycopg2.connect(dsn)
        try:
            with db, db.cursor() as cur:
                cur.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(schema))
                yield cur
        finally:
            db.close()
    with open_tx() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        cur.execute(Path("docs/sql/wokker-notification-outbox-draft.sql").read_text())
        cur.execute(Path("docs/sql/wokker-notification-delivery-draft.sql").read_text())
    try:
        yield open_tx
    finally:
        with open_tx() as cur:
            cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


def _stage(cur, event_id, account):
    cur.execute("INSERT INTO wokker_notification_outbox (id,kind,occurrence) VALUES (%s,'news.published',%s)",
                (event_id,f"news:{event_id}"))
    cur.execute("INSERT INTO wokker_notification_recipient_claims (outbox_id,user_id) VALUES (%s,%s)",
                (event_id,account))
    assert delivery.stage(cur,event_id,account)
    assert not delivery.stage(cur,event_id,account)


def _expire_lease(cur, lease):
    cur.execute("UPDATE wokker_notification_deliveries SET lease_until=now()-interval '1 second' WHERE outbox_id=%s",
                (lease.outbox_id,))


def _state(cur,event_id):
    cur.execute("SELECT state,attempts FROM wokker_notification_deliveries WHERE outbox_id=%s",(event_id,))
    return cur.fetchone()


def test_pg_fencing_restart_and_no_replay_after_network_boundary(isolated_delivery_db):
    tx=isolated_delivery_db
    with tx() as cur:
        _stage(cur,1,77)
    with tx() as cur:
        [first]=delivery.acquire(cur)
        with tx() as second_connection:
            assert delivery.acquire(second_connection) == []  # SKIP LOCKED, no double claim.
    with tx() as cur:
        _expire_lease(cur,first)
        assert delivery.recover_expired(cur)==1
    with tx() as cur:
        [second]=delivery.acquire(cur)
        assert second.generation>first.generation
        assert not delivery.authorize_send(cur,first,live_authorized=True)
        assert _state(cur,1)==("leased",0)
        assert delivery.authorize_send(cur,second,live_authorized=True)
    # Simulated process loss after committing permission to send; no outcome can be proven.
    with tx() as cur:
        _expire_lease(cur,second)
        assert delivery.recover_expired(cur)==1
    with tx() as cur:
        assert _state(cur,1)==("uncertain",1)
        assert delivery.finish(cur,second,ProviderOutcome.ACCEPTED) is None
        assert delivery.acquire(cur)==[]
        assert not delivery.stage(cur,1,77)


def test_pg_retry_budget_deadline_and_authorization_revocation(isolated_delivery_db):
    tx=isolated_delivery_db
    with tx() as cur:
        _stage(cur,2,77)
        [lease]=delivery.acquire(cur)
        assert not delivery.authorize_send(cur,lease,live_authorized=False)
    with tx() as cur:
        assert _state(cur,2)==("suppressed",0)
        _stage(cur,3,77)
        _stage(cur,4,77)
        first,second=sorted(delivery.acquire(cur),key=lambda l:l.outbox_id)
        assert delivery.authorize_send(cur,first,live_authorized=True)
        assert delivery.authorize_send(cur,second,live_authorized=True)
        cur.execute("UPDATE wokker_notification_deliveries SET expires_at=now()+interval '40 seconds' WHERE outbox_id=4")
    with tx() as cur:
        assert delivery.finish(cur,first,ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION)=="ready"
        assert delivery.finish(cur,second,ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION)=="rejected"
        assert delivery.acquire(cur)==[]  # Enforces defer-until, not immediate retry.
        assert _state(cur,3)==("ready",1)
        assert _state(cur,4)==("rejected",1)
    for expected_attempt in (2,3):
        with tx() as cur:
            cur.execute("UPDATE wokker_notification_deliveries SET eligible_at=now()-interval '1 second' WHERE outbox_id=3")
            [retry]=delivery.acquire(cur)
            assert delivery.authorize_send(cur,retry,live_authorized=True)
            assert _state(cur,3)==("sending",expected_attempt)
        with tx() as cur:
            assert delivery.finish(cur,retry,ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION)==(
                "ready" if expected_attempt<3 else "rejected"
            )
    with tx() as cur:
        assert delivery.acquire(cur)==[]
        _stage(cur,5,77)
        [unknown]=delivery.acquire(cur)
        assert delivery.authorize_send(cur,unknown,live_authorized=True)
    with tx() as cur:
        assert delivery.finish(cur,unknown,ProviderOutcome.UNCERTAIN)=="uncertain"
        assert delivery.acquire(cur)==[]
        assert _state(cur,5)==("uncertain",1)
