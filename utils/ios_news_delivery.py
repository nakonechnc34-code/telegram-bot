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
