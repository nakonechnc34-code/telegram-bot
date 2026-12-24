"""Private source-health transaction/claim contract. Not wired to app or Telegram.

Caller MUST authenticate exact scoped collector and use dedicated verified
Yandex DB runtime; never shared DATABASE_URL. Cursor must be RealDictCursor.
No automatic DDL, no network, no secrets or raw source data. Each terminal
attempt is committed before the caller may send the fixed message; if crash,
timeout or target change, do not replay. Existing #577 source gates/target
remain authoritative. Caller must verify current owner and private Admin-only topic
through existing control-plane checks, not user-provided request booleans.
"""
from uuid import UUID,uuid4
from dataclasses import dataclass

ERRORS={
    "source_unverified":"Не подтверждены данные или разрешение источника. Проверьте подключение в админ-панели.",
    "source_activity_blocked":"Источник ограничил доступ. Восстановите доступ вручную в обычном браузере.",
    "source_timeout":"Источник не ответил вовремя. Последний успешный снимок сохранён.",
    "incomplete":"Данные источника неполные. Последний успешный снимок сохранён.",
    "re_auth_required":"Нужна повторная авторизация. Откройте источник и восстановите доступ вручную.",
}
VALID=frozenset(ERRORS)|{"stopped","baseline_required","ready"}
SOURCE={"vendor":"Яндекс Еда","maps":"Яндекс Карты"}
LOCKS=(572440190,572440191,572440199)


def _uuid(value):
    try:return str(UUID(str(value)))
    except (ValueError,TypeError,AttributeError):raise ValueError("invalid_health_proof") from None


def _lock(cur):
    for lock in LOCKS:cur.execute("SELECT pg_advisory_xact_lock(%s)",(lock,))


def _binding(cur,owner_id,revision):
    cur.execute("""SELECT b.owner_id,b.revision,b.chat_id,b.topic_id,b.test_state,b.test_receipt,
        h.enabled,h.revision AS health_binding,h.epoch AS health_epoch
        FROM wokker_vendor_reviews.binding b
        LEFT JOIN wokker_yandex_health.settings h ON h.singleton
        WHERE b.singleton AND b.owner_id=%s AND b.revision=%s FOR UPDATE OF b""",(owner_id,revision))
    return cur.fetchone()


def _credential(cur,owner_id,source,revision,generation,credential_id):
    cur.execute("""SELECT 1 FROM wokker_yandex_collector.credential
        WHERE credential_id=%s AND owner_id=%s AND scope=%s AND binding_revision=%s
        AND source_proof_generation=%s AND revoked_at IS NULL
        AND expires_at>clock_timestamp() FOR SHARE""",
        (credential_id,owner_id,source+"_reviews",revision,generation))
    return cur.fetchone() is not None


def _target(b):
    return (b and b["enabled"] is True and b["health_epoch"] is not None and str(b["health_binding"])==str(b["revision"])
        and b["test_state"]=="sent" and type(b["test_receipt"]) is int and b["test_receipt"]>0
        and type(b["chat_id"]) is int and b["chat_id"]<0 and type(b["topic_id"]) is int and b["topic_id"]>1)


def configure(cur,owner_id,revision,enabled,verify_owner,verify_admin_private):
    """Explicit owner-only control-plane action, no sends; not HTTP handler."""
    if type(owner_id) is not int or owner_id<=0 or type(enabled) is not bool:raise ValueError("invalid_health_proof")
    revision=_uuid(revision);_lock(cur)
    if verify_owner(cur,owner_id) is not True:raise PermissionError("health_owner_required")
    b=_binding(cur,owner_id,revision)
    if not b:raise PermissionError("health_binding_required")
    if enabled and (b["test_state"]!="sent" or not b["test_receipt"]
        or verify_admin_private(b["chat_id"],b["topic_id"]) is not True):
        raise PermissionError("health_private_admin_target_required")
    cur.execute("""INSERT INTO wokker_yandex_health.settings(singleton,revision,enabled,epoch)
        VALUES(true,%s,%s,%s) ON CONFLICT(singleton) DO UPDATE SET revision=EXCLUDED.revision,enabled=EXCLUDED.enabled,epoch=EXCLUDED.epoch""",
        (revision,enabled,str(uuid4())))
    # Opt-in and target changes never enqueue prior status.


@dataclass(frozen=True)
class Claim:
    attempt_id:str
    source:str
    owner_id:int
    revision:str
    generation:str
    credential_id:str
    health_epoch:str
    chat_id:int
    topic_id:int
    state:str

    def message(self):
        return "⚠ "+SOURCE[self.source]+"\n"+ERRORS[self.state]


def record(cur,source,state,owner_id,revision,generation,credential_id,verify_owner,enabled=False):
    """Authenticated scoped health state + atomic at-most-one claim.
    Source failure revokes only the corresponding active source epoch and
    suppresses old pending; historical/ratings snapshots aren't deleted.
    Separate health opt-in controls claims, not source interruption.
    """
    if enabled is not True:return None
    if source not in SOURCE or state not in VALID or type(owner_id) is not int or owner_id<=0:
        raise ValueError("invalid_health_proof")
    revision=_uuid(revision);generation=_uuid(generation);credential_id=_uuid(credential_id)
    _lock(cur)
    if verify_owner(cur,owner_id) is not True:raise PermissionError("health_owner_required")
    b=_binding(cur,owner_id,revision)
    if not b or not _credential(cur,owner_id,source,revision,generation,credential_id):
        raise PermissionError("health_proof_required")
    cur.execute("""SELECT source,epoch,proof_generation,enabled_at,baseline_at
        FROM wokker_vendor_reviews.source_status WHERE source=%s AND binding_revision=%s FOR UPDATE""",(source,revision))
    ss=cur.fetchone()
    if ss and ss["proof_generation"] is not None and str(ss["proof_generation"])!=generation:
        raise PermissionError("health_proof_required")
    # Do NOT accept a collector reporting healthy to clear an existing
    # failed source. Only exact current explicit re-arm plus real baseline.
    if state=="ready" and (not ss or not ss["enabled_at"] or not ss["baseline_at"]
        or str(ss["proof_generation"])!=generation):
        raise PermissionError("health_rearm_required")
    if state=="baseline_required" and (not ss or not ss["enabled_at"]
        or str(ss["proof_generation"])!=generation):
        raise PermissionError("health_rearm_required")
    cur.execute("""SELECT state,owner_id,revision,generation,last_attempted_at,
        (last_attempted_at IS NULL OR last_attempted_at<=clock_timestamp()-interval '15 minutes') AS cooldown
        FROM wokker_yandex_health.status WHERE source=%s FOR UPDATE""",(source,))
    prior=cur.fetchone()
    same=(prior and prior["state"]==state and prior["owner_id"]==owner_id and str(prior["revision"])==revision
          and str(prior["generation"])==generation)
    if (state in ERRORS or state=="stopped") and ss and str(ss["proof_generation"])==generation:
        # Immediate source-specific fail closed under the existing review
        # locks; preserve last_checked/count as last known good telemetry.
        cur.execute("""UPDATE wokker_vendor_reviews.source_status
            SET enabled_at=NULL,baseline_at=NULL,proof_generation=NULL
            WHERE source=%s AND binding_revision=%s""",(source,revision))
        cur.execute("""UPDATE wokker_vendor_reviews.seen SET state='suppressed',visible_order_number=NULL
            WHERE source=%s AND revision=%s AND state='pending'""",(source,revision))
    if same:return None
    cur.execute("""INSERT INTO wokker_yandex_health.status(source,state,owner_id,revision,generation,changed_at)
        VALUES(%s,%s,%s,%s,%s,clock_timestamp()) ON CONFLICT(source) DO UPDATE
        SET state=EXCLUDED.state,owner_id=EXCLUDED.owner_id,revision=EXCLUDED.revision,
            generation=EXCLUDED.generation,changed_at=EXCLUDED.changed_at""",(source,state,owner_id,revision,generation))
    if state not in ERRORS or not _target(b) or (prior and prior["cooldown"] is not True):
        return None
    # Once committed, this attempt must NEVER be retried, even when send
    # was never reached. Cap transition frequency across configuration changes.
    attempt=str(uuid4())
    cur.execute("""INSERT INTO wokker_yandex_health.attempt
        (attempt_id,source,state,owner_id,revision,generation,credential_id,health_epoch,outcome)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,'attempted')""",(attempt,source,state,owner_id,revision,generation,credential_id,str(b["health_epoch"])))
    cur.execute("UPDATE wokker_yandex_health.status SET last_attempted_at=clock_timestamp() WHERE source=%s",(source,))
    return Claim(attempt,source,owner_id,revision,generation,credential_id,str(b["health_epoch"]),b["chat_id"],b["topic_id"],state)


def recheck(cur,claim,verify_owner,verify_admin_private,enabled=False):
    """Recheck right before provider send using same dedicated connection.
    Caller commits this transition before the bounded transport call;
    delivery_guard() subsequently rechecks under the same ordered locks.
    """
    if enabled is not True or not isinstance(claim,Claim):return False
    _lock(cur)
    if verify_owner(cur,claim.owner_id) is not True:return False
    b=_binding(cur,claim.owner_id,claim.revision)
    if (not _target(b) or str(b["health_epoch"])!=claim.health_epoch or b["chat_id"]!=claim.chat_id or b["topic_id"]!=claim.topic_id
        or verify_admin_private(claim.chat_id,claim.topic_id) is not True
        or not _credential(cur,claim.owner_id,claim.source,claim.revision,claim.generation,claim.credential_id)):return False
    cur.execute("""SELECT 1 FROM wokker_yandex_health.attempt a JOIN wokker_yandex_health.status s ON s.source=a.source
        WHERE a.attempt_id=%s AND a.outcome='attempted' AND a.source=%s AND a.state=%s
        AND a.owner_id=%s AND a.revision=%s AND a.generation=%s AND a.credential_id=%s AND a.health_epoch=%s
        AND s.state=a.state AND s.owner_id=a.owner_id AND s.revision=a.revision AND s.generation=a.generation
        AND a.attempted_at>clock_timestamp()-interval '2 minutes' FOR UPDATE OF a""",
        (claim.attempt_id,claim.source,claim.state,claim.owner_id,claim.revision,claim.generation,claim.credential_id,claim.health_epoch))
    if not cur.fetchone():return False
    # Durably claim provider invocation separately before external call.
    # Integration must commit this transition, then perform a third
    # current-target check under the same ordered locks. No claim may
    # be serialized/recovered after process exit.
    cur.execute("UPDATE wokker_yandex_health.attempt SET outcome='sending' WHERE attempt_id=%s AND outcome='attempted'",(claim.attempt_id,))
    return cur.rowcount==1


def finish(cur,claim,outcome):
    """Terminal outcome only; sending/unconfirmed rows are never retried."""
    if not isinstance(claim,Claim) or outcome not in ("sent","unconfirmed","suppressed"):raise ValueError("invalid_health_outcome")
    _lock(cur)
    cur.execute("""UPDATE wokker_yandex_health.attempt SET outcome=%s
       WHERE attempt_id=%s AND outcome IN ('attempted','sending')""",(outcome,claim.attempt_id))
    return cur.rowcount==1


def delivery_guard(cur,claim,verify_owner,verify_admin_private,enabled=False):
    """Call only from the same live claimant after committed recheck().
    Hold this transaction's ordered locks until the single transport
    invocation and terminal finish; never reconstruct claims after restart.
    """
    if enabled is not True or not isinstance(claim,Claim):return False
    _lock(cur)
    if verify_owner(cur,claim.owner_id) is not True:return False
    b=_binding(cur,claim.owner_id,claim.revision)
    if (not _target(b) or str(b["health_epoch"])!=claim.health_epoch or b["chat_id"]!=claim.chat_id or b["topic_id"]!=claim.topic_id
        or verify_admin_private(claim.chat_id,claim.topic_id) is not True
        or not _credential(cur,claim.owner_id,claim.source,claim.revision,claim.generation,claim.credential_id)):return False
    cur.execute("""SELECT 1 FROM wokker_yandex_health.attempt a JOIN wokker_yandex_health.status s ON s.source=a.source
        WHERE a.attempt_id=%s AND a.outcome='sending' AND a.source=%s AND a.state=%s
        AND a.owner_id=%s AND a.revision=%s AND a.generation=%s AND a.credential_id=%s AND a.health_epoch=%s
        AND s.state=a.state AND s.owner_id=a.owner_id AND s.revision=a.revision AND s.generation=a.generation
        AND a.attempted_at>clock_timestamp()-interval '2 minutes' FOR UPDATE OF a""",
        (claim.attempt_id,claim.source,claim.state,claim.owner_id,claim.revision,claim.generation,claim.credential_id,claim.health_epoch))
    return cur.fetchone() is not None
