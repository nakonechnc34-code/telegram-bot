"""STAGED ONLY: atomic V2 full-witness storage from signed source candidate.

No runtime import, mTLS endpoint, source/VPS request, V1 ACK or external
delivery. Tested only against isolated synthetic source and PostgreSQL17.
"""
from datetime import timedelta, timezone
import hashlib

from psycopg2.extras import RealDictCursor
from labs import vendor_v2_protocol as v2
from labs import vendor_v2_source_contract as source

MOSCOW=timezone(timedelta(hours=3))
PACKET_FIELDS={"version","owner_id","generation","source_scope","route_map_sha","source_pins","source_snapshot_sha",
               "partial_proof_sha","proof_epoch","observed_at","expires_at","window","visible_total","witnesses"}
WITNESS_FIELDS={"review_hash","restaurant_key","route_key","revision","display_group_day","rating",
                "witness_sha","short_order_ref","classification","marker"}
MARKER_FIELDS={"first_seen","checked_at","proof_state","reason","proof_sha"}
REASONS=("layout_unverified","comment_changed","scan_budget","proof_budget")


def _marker(item,display,at,now):
    if item is None:return None
    if type(item) is not dict or set(item)!=MARKER_FIELDS or not v2.valid_hash(item["proof_sha"]):raise v2.Reject
    first=v2.stamp(item["first_seen"]);checked=v2.stamp(item["checked_at"]);state=item["proof_state"];reason=item["reason"]
    if (display!=at.astimezone(MOSCOW).date() or first.astimezone(MOSCOW).date()!=display
            or not first<=checked<=at<=now or now-checked>timedelta(minutes=5)
            or state not in ("visible","absent","unverified")
            or (state=="unverified" and reason not in REASONS)
            or (state in ("visible","absent") and reason is not None)):raise v2.Reject
    return first,checked,item["proof_sha"],state,reason


def ingest_full(db,packet,signature,sign_key,seal,seal_sig,seal_key,now):
    """Atomic durable V2 storage ACK only; no provider delivery implication."""
    if type(packet) is not dict or set(packet)!=PACKET_FIELDS or type(packet["witnesses"]) is not list:
        raise v2.Reject
    rows=packet["witnesses"]
    if type(packet["visible_total"]) is not int or len(rows)!=packet["visible_total"] or not 1<=len(rows)<=v2.MAX_ROWS:
        raise v2.Reject
    v2.verify(sign_key,"vendor-v2-source-contract-lab",packet,signature)
    sha=v2.digest(packet)
    with db,db.cursor(cursor_factory=RealDictCursor) as cur:
        control,routes,legacy,_=v2.scope(cur,seal,seal_sig,seal_key,now)
        cur.execute("SELECT * FROM "+v2.PREFIX+"source_authority WHERE singleton")
        authority=cur.fetchone()
        cur.execute("SELECT restaurant_key,route_key,revision::text AS revision FROM "+v2.PREFIX+"source_route ORDER BY restaurant_key")
        route_map={x["restaurant_key"]:{"route_key":x["route_key"],"revision":x["revision"]} for x in cur.fetchall()}
        at=v2.stamp(packet["observed_at"]);expires=v2.stamp(packet["expires_at"])
        hi=at.astimezone(MOSCOW).date()
        if (not authority or len(route_map)!=14 or source.route_manifest(route_map,route_map)!=authority["route_map_sha"]
                or any(k["route_key"] not in routes or routes[k["route_key"]]["revision"]!=k["revision"] for k in route_map.values())
                or hashlib.sha256(sign_key).hexdigest()!=authority["sign_key_sha"]
                or packet["version"]!="vendor-v2-source-contract-lab" or packet["owner_id"]!=control["owner_id"]
                or packet["generation"]!=str(control["generation"]) or packet["source_scope"]!=control["scope_sha"]
                or packet["route_map_sha"]!=authority["route_map_sha"] or packet["proof_epoch"]!=str(authority["proof_epoch"])
                or packet["source_pins"]!=[str(authority[k]) for k in ("source_generation","source_binding","source_mapping")]
                or not v2.valid_hash(packet["source_snapshot_sha"]) or not v2.valid_hash(packet["partial_proof_sha"])
                or packet["window"]!=[(hi-timedelta(days=1)).isoformat(),hi.isoformat()]
                or not control["boundary"]<at<=now<expires<=min(at+timedelta(minutes=5),control["until_at"])):
            raise v2.Reject
        # The direct #719 synthetic contract and full source mode cannot mix.
        cur.execute("SELECT 1 FROM "+v2.PREFIX+"storage_receipt s LEFT JOIN "+v2.PREFIX+"full_source_receipt f USING(snapshot_sha) WHERE f.snapshot_sha IS NULL LIMIT 1")
        if cur.fetchone():raise v2.Reject
        cur.execute("SELECT 1 FROM "+v2.PREFIX+"full_source_receipt WHERE snapshot_sha=%s",(sha,))
        if cur.fetchone():return ("ACK_STORAGE_V2",sha)
        cur.execute("SELECT count(*) AS n,max(observed_at) AS latest FROM "+v2.PREFIX+"storage_receipt")
        last=cur.fetchone()
        if last["n"]>=v2.MAX_RECEIPTS or (last["latest"] is not None and at<=last["latest"]):raise v2.Reject
        cur.execute("SELECT 1 FROM "+v2.PREFIX+"full_source_receipt WHERE source_snapshot_sha=%s",(packet["source_snapshot_sha"],))
        if cur.fetchone():raise v2.Reject
        seen=[];legacy_matches=0;qual_count=0;new_witness=[];new_obs=[];full_presence=[];presence=[]
        for x in rows:
            if type(x) is not dict or set(x)!=WITNESS_FIELDS:raise v2.Reject
            ident=x["review_hash"];restaurant=x["restaurant_key"]
            route=route_map.get(restaurant) if type(restaurant) is str else None
            if (not v2.valid_hash(ident) or not route or x["route_key"]!=route["route_key"] or x["revision"]!=route["revision"]
                    or type(x["rating"]) is not int or not 1<=x["rating"]<=5
                    or not v2.valid_hash(x["short_order_ref"]) or x["display_group_day"] not in packet["window"]):
                raise v2.Reject
            display=v2.day(x["display_group_day"]);rating=x["rating"]
            witness=source.witness_sha(ident,restaurant,route,rating,x["display_group_day"])
            if witness!=x["witness_sha"]:raise v2.Reject
            seen.append(ident)
            cur.execute("SELECT restaurant_key,route_key,revision::text AS revision,rating,display_day,witness_sha,short_order_ref FROM "+v2.PREFIX+"source_witness WHERE review_hash=%s",(ident,))
            old=cur.fetchone()
            if ident in legacy:
                if old or legacy[ident]!=witness or x["classification"]!="legacy_match" or x["marker"] is not None:raise v2.Reject
                legacy_matches+=1;continue # no legacy row copied into V2
            fixed=(restaurant,route["route_key"],route["revision"],rating,display,witness,x["short_order_ref"])
            if old and tuple(old.values())!=fixed:raise v2.Reject
            marker=_marker(x["marker"],display,at,now)
            qualified_marker=marker is not None and marker[0]>control["boundary"]
            expected="known_v2" if old else ("new_marker" if qualified_marker else "unqualified_witness")
            if x["classification"]!=expected:raise v2.Reject
            if not old:new_witness.append((ident,*fixed,sha,at))
            cur.execute("SELECT route_key,revision::text AS revision,rating,display_day,first_seen FROM "+v2.PREFIX+"observation WHERE review_hash=%s",(ident,))
            qualified=cur.fetchone()
            if qualified:
                if not old or tuple(qualified.values())[:4]!=(route["route_key"],route["revision"],rating,display):raise v2.Reject
                if marker is not None and marker[0]!=qualified["first_seen"]:raise v2.Reject
            elif qualified_marker:
                # The only first_seen here is actual verified marker, never
                # source observation time, display group or guessed value.
                new_obs.append((ident,route["route_key"],route["revision"],rating,display,marker[0]))
            if qualified or qualified_marker:
                qual_count+=1
                if marker is not None:
                    presence.append((sha,ident,marker[2],marker[3],marker[1]))
            full_presence.append((sha,ident,expected,*(marker or (None,None,None,None,None))))
        if seen!=sorted(set(seen)):raise v2.Reject
        unqualified=len(rows)-legacy_matches-qual_count
        if unqualified<0 or len(full_presence)+legacy_matches!=len(rows):raise v2.Reject
        cur.execute("SELECT count(*) AS n FROM "+v2.PREFIX+"source_witness")
        if cur.fetchone()["n"]+len(new_witness)>v2.MAX_IDENTITIES:raise v2.Reject
        cur.execute("INSERT INTO "+v2.PREFIX+"storage_receipt VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (sha,control["owner_id"],str(control["generation"]),control["scope_sha"],control["route_sha"],at,expires,len(rows),legacy_matches))
        cur.execute("INSERT INTO "+v2.PREFIX+"full_source_receipt VALUES(%s,%s,%s,%s,%s,%s)",
                    (sha,packet["source_snapshot_sha"],packet["partial_proof_sha"],legacy_matches,qual_count,unqualified))
        cur.executemany("INSERT INTO "+v2.PREFIX+"source_witness VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",new_witness)
        cur.executemany("INSERT INTO "+v2.PREFIX+"source_presence VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",full_presence)
        cur.executemany("INSERT INTO "+v2.PREFIX+"observation VALUES(%s,%s,%s,%s,%s,%s)",new_obs)
        cur.executemany("INSERT INTO "+v2.PREFIX+"presence VALUES(%s,%s,%s,%s,%s)",presence)
    return ("ACK_STORAGE_V2",sha)
