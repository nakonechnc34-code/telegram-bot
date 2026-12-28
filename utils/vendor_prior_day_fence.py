"""Prior-day irreversible claim fence; active when table exists, even flags OFF."""
TABLE="wokker_vendor_reviews.order_observation_prior_day_claim"

def guard(cur,ident):
    from utils import vendor_observation_transport as obs
    cur.execute("SELECT to_regclass(%s) AS relation",(TABLE,))
    if cur.fetchone()["relation"]:
        cur.execute("SELECT 1 FROM "+TABLE+" WHERE observation_hash=%s",(ident,))
        if cur.fetchone():raise obs.Reject
