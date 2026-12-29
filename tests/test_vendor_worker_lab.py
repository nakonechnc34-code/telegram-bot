import json
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import unittest

from scripts import vendor_worker_lab as lab


class VendorWorkerIsolation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'lab.db'
        self.cmd = [sys.executable, '-m', 'scripts.vendor_worker_lab', '--synthetic-db', str(self.db)]
        subprocess.run(self.cmd + ['init'], check=True)

    def seed(self, *ids):
        with sqlite3.connect(self.db) as db:
            db.executemany('INSERT INTO mock_source VALUES(?)', [(x,) for x in ids])

    def counts(self):
        return json.loads(subprocess.check_output(self.cmd + ['status']))['counts']

    def provider(self):
        with sqlite3.connect(self.db) as db:
            return db.execute('SELECT id FROM mock_provider ORDER BY id').fetchall()

    def wait(self, times=100):
        for _ in range(times):
            if self.counts()['sent'] >= 1:
                return
            time.sleep(.03)
        self.fail('worker did not advance')

    def test_core_stop_restart_and_no_replay(self):
        # Simulated core has only the versioned read-only status consumer.
        core = subprocess.Popen(self.cmd + ['status-loop'], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(json.loads(core.stdout.readline())['counts']['sent'], 0)
        finally:
            core.terminate(); core.wait(timeout=5); core.stdout.close()
        worker = subprocess.Popen(self.cmd + ['run'])
        try:
            self.seed('mock-order-1')
            # No core process exists while the independent worker processes it.
            self.wait()
            core = subprocess.Popen(self.cmd + ['status-loop'], stdout=subprocess.PIPE, text=True)
            try:
                result=json.loads(core.stdout.readline())
                self.assertEqual(result['contract_version'],1)
                self.assertEqual(result['counts']['sent'],1)
            finally:
                core.terminate(); core.wait(timeout=5); core.stdout.close()
        finally:
            worker.terminate(); worker.wait(timeout=5)
        subprocess.run(self.cmd + ['cycle'], check=True)
        self.assertEqual(self.provider(), [('mock-order-1',)])

    def test_two_workers_atomic_claim(self):
        self.seed('mock-order-1','mock-order-2')
        a = subprocess.Popen(self.cmd + ['cycle'])
        b = subprocess.Popen(self.cmd + ['cycle'])
        self.assertEqual(a.wait(timeout=5),0)
        self.assertEqual(b.wait(timeout=5),0)
        self.assertEqual(self.counts()['sent'],2)
        self.assertEqual(self.provider(), [('mock-order-1',),('mock-order-2',)])

    def test_crash_after_claim_no_retry_and_new_work_advances(self):
        self.seed('mock-1','mock-2')
        self.assertEqual(subprocess.run(self.cmd + ['cycle','--crash-after-claim']).returncode,71)
        subprocess.run(self.cmd + ['cycle'],check=True)
        subprocess.run(self.cmd + ['cycle'],check=True)
        self.assertEqual(self.counts()['attempted'],1)
        self.assertEqual(self.provider(), [('mock-2',)])

    def test_crash_after_mock_dispatch_cannot_be_retried_or_promoted(self):
        self.seed('mock-1')
        self.assertEqual(subprocess.run(self.cmd + ['cycle','--crash-after-mock-send']).returncode,72)
        subprocess.run(self.cmd + ['cycle'],check=True)
        self.assertEqual(self.counts()['attempted'],1)
        self.assertEqual(self.counts()['sent'],0)
        self.assertEqual(self.provider(), [('mock-1',)])

    def test_unknown_remains_unknown_and_suppressed_not_replayed(self):
        self.seed('mock-1','mock-2')
        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO observation VALUES('mock-2','suppressed',NULL)")
        subprocess.run(self.cmd + ['cycle','--mock-uncertain'],check=True)
        subprocess.run(self.cmd + ['cycle'],check=True)
        result=self.counts(); self.assertEqual((result['uncertain'],result['suppressed'],result['sent']),(1,1,0))
        self.assertEqual(self.provider(), [('mock-1',)])

    def test_incompatible_contract_and_no_initialization_over_existing_db(self):
        with self.assertRaises(FileExistsError): lab.init(self.db)
        with sqlite3.connect(self.db) as db: db.execute('UPDATE lab_meta SET version=2')
        with self.assertRaises(ValueError): lab.status(self.db)
        with self.assertRaises(ValueError): lab.cycle(self.db)
