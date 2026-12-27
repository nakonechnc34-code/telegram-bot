"""Offline design model only; no imports from production, network, or real data.

SQLite tests an abstract durability contract, not production PostgreSQL/mTLS.
The model is deliberately not callable by an application or scheduler.
"""
import hashlib
import json
import sqlite3

import pytest


class Reject(Exception):
    pass


def key(n):
    return hashlib.sha256(("synthetic:" + str(n)).encode()).hexdigest()


ROUTES = {"a": "pin-a", "b": "pin-b"}
OWNER, GENERATION, SCOPE, BOUNDARY = 11, 2, "synthetic-complete-scope", 100
MAX_ROWS, MAX_RECORDS = 12, 8


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def open_lab(path, init=False):
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys=ON")
    if init:
        db.executescript("""
        CREATE TABLE legacy(id TEXT PRIMARY KEY, route TEXT, state TEXT, receipt TEXT);
        INSERT INTO legacy VALUES('old_unknown','a','unconfirmed','v1-private-receipt');
        INSERT INTO legacy VALUES('old_pending','a','pending','v1-private-receipt');
        INSERT INTO legacy VALUES('old_sent','b','sent','v1-sent-receipt');
        CREATE TRIGGER legacy_no_update BEFORE UPDATE ON legacy BEGIN SELECT RAISE(ABORT,'legacy immutable'); END;
        CREATE TRIGGER legacy_no_delete BEFORE DELETE ON legacy BEGIN SELECT RAISE(ABORT,'legacy immutable'); END;
        CREATE TRIGGER legacy_no_insert BEFORE INSERT ON legacy BEGIN SELECT RAISE(ABORT,'legacy immutable'); END;
        CREATE TABLE storage(digest TEXT PRIMARY KEY, generation INTEGER, observed INTEGER UNIQUE,
          matched_legacy INTEGER, total INTEGER);
        CREATE TABLE queue(id TEXT PRIMARY KEY, route TEXT, pin TEXT, rating INTEGER, first_seen INTEGER,
          state TEXT CHECK(state IN ('pending','attempted','unconfirmed','sent')));
        CREATE TABLE presence(snapshot TEXT REFERENCES storage(digest), id TEXT REFERENCES queue(id),
          proof TEXT, PRIMARY KEY(snapshot,id));
        CREATE TABLE claim(id TEXT PRIMARY KEY REFERENCES queue(id), snapshot TEXT REFERENCES storage(digest),
          route TEXT, proof TEXT, at INTEGER);
        CREATE TABLE delivered(id TEXT PRIMARY KEY REFERENCES claim(id), route TEXT, message_id INTEGER CHECK(message_id>0));
        """)
        db.commit()
    return db


def row(id, route, *, first=101, rating=5, proof="absent"):
    return {"id": id, "route": route, "pin": ROUTES[route], "rating": rating, "first": first, "proof": proof}


def snapshot(rows, when=110, **overrides):
    return {"version": 2, "generation": GENERATION, "owner": OWNER, "scope": SCOPE,
            "complete": True, "observed": when, "rows": rows, **overrides}


def ingest(db, s, now, *, source_authorized=True):
    """Atomic V2 storage; the V1 receipt is never ACKed, copied or rewritten."""
    if (not source_authorized or s["version"] != 2 or s["generation"] != GENERATION
            or s["owner"] != OWNER or s["scope"] != SCOPE or s["complete"] is not True
            or not BOUNDARY < s["observed"] <= now <= s["observed"] + 300
            or not 1 <= len(s["rows"]) <= MAX_ROWS):
        raise Reject
    raw = digest(s)
    with db:
        if db.execute("SELECT 1 FROM storage WHERE digest=?", (raw,)).fetchone():
            return ("ACK_STORAGE_V2", raw)
        latest = db.execute("SELECT max(observed) FROM storage").fetchone()[0]
        if latest is not None and s["observed"] <= latest:
            raise Reject
        new, matched, seen = [], 0, set()
        for x in s["rows"]:
            ident = x["id"]
            if (ident in seen or x["route"] not in ROUTES or ROUTES[x["route"]] != x["pin"]
                    or type(x["rating"]) is not int or not 1 <= x["rating"] <= 5
                    or type(x["first"]) is not int or x["first"] > s["observed"]
                    or x["proof"] not in ("visible", "absent", "unverified")):
                raise Reject
            seen.add(ident)
            legacy = db.execute("SELECT route FROM legacy WHERE id=?", (ident,)).fetchone()
            if legacy:
                if legacy[0] != x["route"]:
                    raise Reject
                # A known V1 identity is only an aggregate collision match.
                matched += 1
                continue
            existing = db.execute("SELECT route,pin,rating,first_seen FROM queue WHERE id=?", (ident,)).fetchone()
            witness = (x["route"], x["pin"], x["rating"], x["first"])
            if existing and existing != witness:
                raise Reject
            if not existing:
                if x["first"] <= BOUNDARY:
                    raise Reject
                new.append((ident, *witness))
        n = db.execute("SELECT count(*) FROM queue").fetchone()[0]
        if n + len(new) > MAX_RECORDS:
            raise Reject
        db.executemany("INSERT INTO queue VALUES(?,?,?,?,?,'pending')", new)
        db.execute("INSERT INTO storage VALUES(?,?,?,?,?)", (raw, GENERATION, s["observed"], matched, len(seen)))
        db.executemany("INSERT INTO presence VALUES(?,?,?)",
                       [(raw, x["id"], x["proof"]) for x in s["rows"]
                        if db.execute("SELECT 1 FROM queue WHERE id=?", (x["id"],)).fetchone()])
    # Only the committed full storage receipt can return this V2 ACK.
    return ("ACK_STORAGE_V2", raw)


def claim(db, storage_sha, ident, route, now, *, lease_until=600, route_authorized=True,
          provider_healthy=True, route_health_proven=True, policy_approved=True):
    """Independent route only; an unresolved or untransferred V1 lane stays blocked."""
    if (not policy_approved or not route_authorized or not provider_healthy
            or not route_health_proven or route not in ROUTES or lease_until <= now + 75):
        raise Reject
    with db:
        newest = db.execute("SELECT digest,observed FROM storage ORDER BY observed DESC LIMIT 1").fetchone()
        if not newest or newest[0] != storage_sha or not newest[1] <= now <= newest[1] + 225:
            raise Reject
        if db.execute("SELECT 1 FROM legacy WHERE route=? AND state IN ('pending','attempted','unconfirmed')", (route,)).fetchone():
            raise Reject
        if db.execute("SELECT 1 FROM queue WHERE route=? AND state IN ('attempted','unconfirmed')", (route,)).fetchone():
            raise Reject
        x = db.execute("""SELECT q.route,q.pin,q.state,p.proof FROM queue q JOIN presence p
                         ON q.id=p.id WHERE q.id=? AND p.snapshot=?""", (ident, storage_sha)).fetchone()
        if not x or x[:3] != (route, ROUTES[route], "pending") or x[3] not in ("visible", "absent"):
            raise Reject
        proof = digest([storage_sha, ident, route, ROUTES[route], x[3]])
        db.execute("INSERT INTO claim VALUES(?,?,?,?,?)", (ident, storage_sha, route, proof, now))
        assert db.execute("UPDATE queue SET state='attempted' WHERE id=? AND state='pending'", (ident,)).rowcount == 1
    return proof


def finish(db, ident, proof, receipt):
    """A synthetic provider outcome, not a provider call; no retry or repair."""
    with db:
        x = db.execute("SELECT snapshot,route,proof FROM claim WHERE id=?", (ident,)).fetchone()
        state = db.execute("SELECT state FROM queue WHERE id=?", (ident,)).fetchone()
        if not x or x[2] != proof or state != ("attempted",):
            raise Reject
        exact = (type(receipt) is dict and set(receipt) == {"route", "message_id", "proof"}
                 and receipt["route"] == x[1] and receipt["proof"] == proof
                 and type(receipt["message_id"]) is int and receipt["message_id"] > 0)
        if exact:
            db.execute("INSERT INTO delivered VALUES(?,?,?)", (ident, x[1], receipt["message_id"]))
        db.execute("UPDATE queue SET state=? WHERE id=?", ("sent" if exact else "unconfirmed", ident))


def test_old_unknown_unchanged_storage_ack_and_independent_lane(tmp_path):
    db = open_lab(tmp_path / "lab.db", True)
    legacy_before = db.execute("SELECT * FROM legacy ORDER BY id").fetchall()
    data = snapshot([row("old_unknown", "a", first=1), row("old_sent", "b", first=1),
                     row(key(1), "a"), row(key(2), "b")])
    ack = ingest(db, data, 110)
    assert ack == ingest(db, data, 110)
    assert db.execute("SELECT matched_legacy,total FROM storage").fetchone() == (2, 4)
    assert db.execute("SELECT count(*) FROM queue").fetchone() == (2,)
    assert db.execute("SELECT count(*) FROM delivered").fetchone() == (0,)
    with pytest.raises(Reject):
        claim(db, ack[1], key(1), "a", 111)
    proof = claim(db, ack[1], key(2), "b", 111)
    finish(db, key(2), proof, {"route": "b", "message_id": 42, "proof": proof})
    with pytest.raises(Reject):
        claim(db, ack[1], key(2), "b", 112)
    assert db.execute("SELECT * FROM delivered").fetchall() == [(key(2), "b", 42)]
    assert db.execute("SELECT * FROM legacy ORDER BY id").fetchall() == legacy_before
    assert db.execute("SELECT state FROM queue WHERE id=?", (key(1),)).fetchone() == ("pending",)
    db.close()


def test_crash_after_claim_keeps_unknown_and_no_replay(tmp_path):
    path = tmp_path / "lab.db"
    db = open_lab(path, True)
    a = ingest(db, snapshot([row(key(1), "b")]), 110)
    proof = claim(db, a[1], key(1), "b", 111)
    db.close()  # uncertain crash between provider call and durable provider response
    db = open_lab(path)
    new = ingest(db, snapshot([row(key(1), "b"), row(key(2), "b", first=120)], 130), 130)
    assert new[0] == "ACK_STORAGE_V2" and new != a
    assert db.execute("SELECT state FROM queue WHERE id=?", (key(1),)).fetchone() == ("attempted",)
    assert db.execute("SELECT count(*) FROM delivered").fetchone() == (0,)
    for ident in (key(1), key(2)):
        with pytest.raises(Reject):
            claim(db, new[1], ident, "b", 131)
    # A wrong-route response is not a valid provider receipt; no sent state.
    finish(db, key(1), proof, {"route": "a", "message_id": 42, "proof": proof})
    assert db.execute("SELECT state FROM queue WHERE id=?", (key(1),)).fetchone() == ("unconfirmed",)
    with pytest.raises(Reject):
        finish(db, key(1), proof, {"route": "b", "message_id": 42, "proof": proof})
    assert db.execute("SELECT count(*) FROM delivered").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM claim").fetchone() == (1,)
    db.close()


def test_scope_monotonic_capacity_presence_and_permission_fail_closed(tmp_path):
    db = open_lab(tmp_path / "lab.db", True)
    first = row(key(1), "b")
    ack = ingest(db, snapshot([first]), 110)
    for value, stamp in [
        (snapshot([first], complete=False), 110),
        (snapshot([first], generation=3), 110),
        (snapshot([first], owner=12), 110),
        (snapshot([first], scope="other"), 110),
        (snapshot([first], version=1), 110),
        (snapshot([first], 109), 110),
        (snapshot([row(key(1), "b", rating=4)], 120), 120),
        (snapshot([row(key(2), "b", first=90)], 120), 120),
        (snapshot([row(key(i), "b") for i in range(2, 11)], 120), 120),
    ]:
        with pytest.raises(Reject):
            ingest(db, value, stamp)
    with pytest.raises(Reject):
        ingest(db, snapshot([first], 120), 120, source_authorized=False)
    assert db.execute("SELECT count(*) FROM storage").fetchone() == (1,)
    assert db.execute("SELECT count(*) FROM queue").fetchone() == (1,)
    for kw in [{"provider_healthy": False}, {"route_health_proven": False},
               {"route_authorized": False}, {"policy_approved": False}, {"lease_until": 180}]:
        with pytest.raises(Reject):
            claim(db, ack[1], key(1), "b", 111, **kw)
    with pytest.raises(Reject):
        claim(db, ack[1], key(1), "b", 336)
    # Missing current presence or unverified comment is not eligible.
    new = ingest(db, snapshot([row(key(2), "b", proof="unverified")], 120), 120)
    for ident in (key(1), key(2)):
        with pytest.raises(Reject):
            claim(db, new[1], ident, "b", 121)
    assert db.execute("SELECT count(*) FROM claim").fetchone() == (0,)
    db.close()
