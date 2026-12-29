"""Offline-only process boundary for the Vendor worker; no provider/network imports.

This lab intentionally cannot consume real snapshots or send Telegram. The
production ledger remains authoritative; this SQLite simulation is disposable.
"""
import argparse
import json
from pathlib import Path
import sqlite3
import time

VERSION = 1
MARKER = 'WOKKER_VENDOR_SYNTHETIC_LAB_V1'
STATES = ('pending', 'attempted', 'sent', 'uncertain', 'suppressed')
SCHEMA = '''
CREATE TABLE lab_meta(version INTEGER NOT NULL, marker TEXT NOT NULL);
INSERT INTO lab_meta VALUES (1, 'WOKKER_VENDOR_SYNTHETIC_LAB_V1');
CREATE TABLE observation(id TEXT PRIMARY KEY, state TEXT NOT NULL CHECK(state IN
 ('pending','attempted','sent','uncertain','suppressed')),
 receipt TEXT, CHECK ((state='sent') = (receipt IS NOT NULL)));
CREATE TABLE mock_source(id TEXT PRIMARY KEY);
CREATE TABLE mock_provider(id TEXT PRIMARY KEY);
CREATE TABLE heartbeat(singleton INTEGER PRIMARY KEY CHECK(singleton=1), tick INTEGER NOT NULL);
INSERT INTO heartbeat VALUES(1,0);
'''


def init(path):
    # Never point the lab at an existing DB, or initialize production storage.
    with Path(path).open('xb'):
        pass
    with sqlite3.connect(path) as db:
        db.executescript(SCHEMA)


def connection(path, readonly=False):
    uri = Path(path).resolve().as_uri() + ('?mode=ro' if readonly else '?mode=rw')
    db = sqlite3.connect(uri, uri=True, timeout=5)
    try:
        if db.execute('SELECT version, marker FROM lab_meta').fetchall() != [(VERSION, MARKER)]:
            raise ValueError('unsupported_lab_contract')
        return db
    except BaseException:
        db.close()
        raise


def status(path):
    db = connection(path, True)
    try:
        db.execute('BEGIN')
        states = dict(db.execute('SELECT state,count(*) FROM observation GROUP BY state'))
        tick, = db.execute('SELECT tick FROM heartbeat').fetchone()
        return {'contract_version': VERSION, 'mode': 'synthetic', 'tick': tick,
                'counts': {state: states.get(state, 0) for state in STATES}}
    finally:
        db.close()


def cycle(path, crash_after_claim=False, crash_after_mock_send=False, mock_uncertain=False):
    db = connection(path)
    try:
        with db:
            db.execute('BEGIN IMMEDIATE')
            # Exact stable key; replay never modifies a durable state.
            db.execute("INSERT OR IGNORE INTO observation(id,state) SELECT id,'pending' FROM mock_source")
            row = db.execute("SELECT id FROM observation WHERE state='pending' ORDER BY id LIMIT 1").fetchone()
            if row:
                db.execute("UPDATE observation SET state='attempted' WHERE id=? AND state='pending'", row)
            db.execute('UPDATE heartbeat SET tick=tick+1 WHERE singleton=1')
        if not row:
            return
        if crash_after_claim:
            # Simulated abrupt process exit: no cleanup can imply safe retry.
            import os
            os._exit(71)
        with db:
            # Deliberately separate transaction from claim: models irreversibility.
            db.execute('INSERT INTO mock_provider(id) VALUES (?)', row)
        if crash_after_mock_send:
            import os
            os._exit(72)
        with db:
            if mock_uncertain:
                db.execute("UPDATE observation SET state='uncertain' WHERE id=? AND state='attempted'", row)
            else:
                db.execute("UPDATE observation SET state='sent',receipt='mock-confirmed' WHERE id=? AND state='attempted'", row)
    finally:
        db.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--synthetic-db', type=Path, required=True)
    parser.add_argument('action', choices=['init','status','cycle','run','status-loop'])
    parser.add_argument('--crash-after-claim', action='store_true')
    parser.add_argument('--crash-after-mock-send', action='store_true')
    parser.add_argument('--mock-uncertain', action='store_true')
    args = parser.parse_args(argv)
    if args.action == 'init':
        init(args.synthetic_db)
    elif args.action == 'status':
        print(json.dumps(status(args.synthetic_db), sort_keys=True))
    elif args.action == 'status-loop':
        while True:
            print(json.dumps(status(args.synthetic_db), sort_keys=True), flush=True)
            time.sleep(.05)
    elif args.action == 'cycle':
        cycle(args.synthetic_db, args.crash_after_claim, args.crash_after_mock_send, args.mock_uncertain)
    else:
        if args.crash_after_claim or args.crash_after_mock_send or args.mock_uncertain:
            parser.error('failure switches require cycle')
        while True:
            cycle(args.synthetic_db)
            time.sleep(.05)


if __name__ == '__main__':
    main()
