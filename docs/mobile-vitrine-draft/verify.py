import os
import time
import unittest
from datetime import datetime, timedelta, timezone
from server import HEADERS, LEASE_MS, START, resolve

class Contract(unittest.TestCase):
    def test_timezone_and_default_off(self):
        for tz in ('Asia/Tokyo','America/New_York','Europe/Moscow'):
            os.environ['TZ'] = tz
            time.tzset()
            self.assertEqual(START, 1797714000000)  # 19 Dec 2026, 21:00 UTC
            moscow = timezone(timedelta(hours=3))
            self.assertEqual(datetime.fromtimestamp(START/1000, moscow).isoformat(),'2026-12-20T00:00:00+03:00')
            self.assertFalse(resolve(START)['enabled'])
    def test_preload_and_optional_end(self):
        self.assertTrue(resolve(START-1500, enabled=True)['enabled'])
        self.assertIsNone(resolve(START, enabled=True)['endsAtMs'])
        stop = START+3
        self.assertEqual(resolve(stop-1,enabled=True,end_ms=stop)['validUntilMs'], stop)
        self.assertFalse(resolve(stop,enabled=True,end_ms=stop)['enabled'])
        self.assertFalse(resolve(START,enabled=True,end_ms=START)['enabled'])
        self.assertFalse(resolve(START,enabled=True,end_ms='bad')['enabled'])
        self.assertEqual(resolve(START)['validUntilMs'], START+LEASE_MS)
        self.assertIn('no-store',HEADERS['Cache-Control'])

if __name__ == '__main__':
    unittest.main()
