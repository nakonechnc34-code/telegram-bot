"""One iPhone news delivery pass. No startup hook, config or production I/O.

Use a dedicated connection factory that only has EXECUTE on its DB functions,
with independent transactions per call. Provider I/O is supplied by the caller.
"""
MAX_CANDIDATES = 64


def deliver_one(connect, transmit, after=(0, 0)):
    """Return (last candidate or None, transport result or None).

    When all candidates were stale, the caller can resume at the returned cursor.
    A commit error propagates without provider I/O; no retry is attempted here.
    """
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT news_id,user_id FROM wokker_ios_news_queue.candidates(%s,%s)", after)
        candidates = cur.fetchmany(MAX_CANDIDATES)

    last = None
    for news_id, user_id in candidates:
        last = (news_id, user_id)
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT endpoint,p256dh,auth FROM wokker_ios_news_queue.claim_news(%s,%s)", last)
            target = cur.fetchone()
        # The context must have acknowledged the commit; never transmit inside it.
        if target is not None:
            return last, transmit(*target)
    return last, None


def deliver_if_configured(connect, env, after=(0, 0), *, pool_factory=None):
    """Staging adapter only. No startup or environment selection by itself."""
    # A switched deployment uses the shared admission queue exclusively.
    if env.get("WOKKER_NOTIFICATION_UNIFIED") == "1":
        return None, None
    if env.get("WOKKER_IOS_NEWS_ENROLLMENT") != "1" or env.get("WOKKER_IOS_NEWS_SENDER") != "1":
        return None, None
    from utils.ios_news_transport import build_vapid, new_pool, send_once

    pem = env.get("WOKKER_IOS_NEWS_PRIVATE_PEM")
    subject = env.get("WOKKER_IOS_NEWS_VAPID_SUBJECT")
    if not isinstance(pem, str):
        return None, None
    signer = build_vapid(pem.encode("utf-8"), env.get("WOKKER_IOS_NEWS_PUBLIC_KEY"), subject)
    if signer is None:
        return None, None
    pool = (pool_factory or new_pool)()
    try:
        # The database separately gates active publications and live recipients.
        return deliver_one(connect, lambda *target: send_once(pool, signer, subject, *target), after)
    finally:
        pool.clear()
