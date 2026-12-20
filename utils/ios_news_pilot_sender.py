"""One reviewed iPhone pilot attempt only; never invoked at app startup."""
from utils.ios_news_pilot_origin import PRODUCTION_HOST, configured_host
from utils.ios_news_transport import build_vapid, new_pool, send_once

_DB_IDENTITY = ("wokker_ios_pilot", "wokker_ios_pilot_sender")


def send_pilot(connect, env, *, pool_factory=new_pool):
    host = configured_host(env)
    if (not host or host == PRODUCTION_HOST or env.get("WOKKER_IOS_NEWS_STAGING") != "1"
            or env.get("WOKKER_IOS_NEWS_ENROLLMENT") != "1"
            or env.get("WOKKER_IOS_NEWS_SENDER") != "1"):
        return None
    private = env.get("WOKKER_IOS_NEWS_PRIVATE_PEM")
    subject = env.get("WOKKER_IOS_NEWS_VAPID_SUBJECT")
    if not isinstance(private, str):
        return None
    signer = build_vapid(private.encode("utf-8"), env.get("WOKKER_IOS_NEWS_PUBLIC_KEY"), subject)
    if signer is None:
        return None
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT current_database(), session_user::text")
        if cur.fetchone() != _DB_IDENTITY:
            return None
        cur.execute("SELECT endpoint,p256dh,auth FROM wokker_ios_news_queue.claim_pilot()")
        target = cur.fetchone()
    # If commit acknowledgement was lost, this path is never reached.
    if target is None:
        return None
    pool = pool_factory()
    try:
        return send_once(pool, signer, subject, *target)
    finally:
        pool.clear()
