"""HTTP regression for the installed Android v16 holiday lease contract."""
from datetime import datetime, timezone
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import portal_holiday


class AndroidVitrineLeaseTest(IsolatedAsyncioTestCase):
    async def test_v16_gets_legacy_envelope_with_server_cutoff(self):
        app = web.Application()
        app.router.add_get("/api/portal/mobile/vitrine", portal_holiday.mobile_vitrine_policy)
        app.router.add_get("/api/portal/mobile/iphone-vitrine", portal_holiday.iphone_vitrine_policy)
        end = "2027-01-14T21:00:00Z"
        cutoff = int(datetime.strptime(end, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()) * 1000
        env = {
            "WOKKER_MOBILE_VITRINE_ENABLED": "1",
            "WOKKER_MOBILE_VITRINE_END_UTC": end,
            "WOKKER_ANDROID_VITRINE_PAUSED": "0",
        }
        async with TestClient(TestServer(app)) as client:
            async def get(suffix="vitrine", host="wokkeruser.ru"):
                return await client.get("/api/portal/mobile/" + suffix, headers={"Host": host})

            with patch.dict("os.environ", env), patch.object(portal_holiday.time, "time_ns") as clock:
                clock.return_value = (cutoff - 30_000) * 1_000_000
                response = await get()
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers["Cache-Control"], "no-store, private")
                self.assertEqual(await response.json(), {
                    "version": 1,
                    "enabled": True,
                    "theme": "wokker-winter-2026-vitrine-v1",
                    "startsAtMs": 1797714000000,
                    "serverNowMs": cutoff - 30_000,
                    "endsAtMs": None,
                    "validUntilMs": cutoff,
                })
                iphone = await (await get("iphone-vitrine")).json()
                self.assertEqual(iphone["startsAtMs"], portal_holiday.WEB_START)
                self.assertEqual(iphone["endsAtMs"], cutoff)
                self.assertEqual(iphone["validUntilMs"], cutoff)
                with patch.dict("os.environ", {"WOKKER_ANDROID_VITRINE_PAUSED": "1"}):
                    self.assertIs((await (await get()).json())["enabled"], False)
                    self.assertIs((await (await get("iphone-vitrine")).json())["enabled"], True)
                clock.return_value = cutoff * 1_000_000
                self.assertIs((await (await get()).json())["enabled"], False)
                self.assertIs((await (await get("iphone-vitrine")).json())["enabled"], False)
                self.assertEqual((await get(host="other.invalid")).status, 404)
