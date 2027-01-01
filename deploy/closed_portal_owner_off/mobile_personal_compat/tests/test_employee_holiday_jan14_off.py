import os
import sys
from types import SimpleNamespace
from datetime import datetime,timezone
from pathlib import Path
import unittest
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from routes import portal_holiday
from routes.portal_holiday import mobile_vitrine_enabled,configured_mobile_end,resolve
from routes.portal_desktop_holiday import with_desktop_holiday,desktop_holiday_window
from deploy.closed_portal_owner_off.private_employee_launcher import FLAGS, HOST
END=int(datetime(2027,1,14,21,tzinfo=timezone.utc).timestamp()*1000)
class Holiday(unittest.TestCase):
    def test_existing_desktop_art_exact_end(self):
        src=Path("frontend/portal-pilot.html").read_bytes()
        with patch.dict(os.environ,FLAGS,clear=True):
            self.assertEqual(desktop_holiday_window(END-1)[1],END)
            with patch("routes.portal_desktop_holiday.time.time_ns",return_value=(END-1)*1000000):
                page,active=with_desktop_holiday(src)
                self.assertTrue(active);self.assertIn(b"wokker-desktop-holiday",page)
            with patch("routes.portal_desktop_holiday.time.time_ns",return_value=END*1000000):
                self.assertEqual(with_desktop_holiday(src),(src,False))
    def test_existing_mobile_end_and_invalid_setting(self):
        with patch.dict(os.environ,FLAGS,clear=True):
            self.assertEqual(configured_mobile_end(),(True,END))
            self.assertTrue(mobile_vitrine_enabled(END-1))
            self.assertTrue(mobile_vitrine_enabled(END-1,android=True))
            self.assertFalse(mobile_vitrine_enabled(END))
            self.assertFalse(resolve(END,enabled=mobile_vitrine_enabled(END),end_ms=END)["enabled"])
            os.environ["WOKKER_MOBILE_VITRINE_END_UTC"]="invalid"
            self.assertFalse(mobile_vitrine_enabled(END-1))
        with patch.dict(os.environ,{"WOKKER_MOBILE_VITRINE_ENABLED":"1"},clear=True):
            self.assertTrue(mobile_vitrine_enabled(END))


class AndroidVitrineLeaseTest(unittest.IsolatedAsyncioTestCase):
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

            # Keep this presentation-only fixture independent of the auth database.
            host_check = SimpleNamespace(is_portal_host=lambda request: request.host.lower() == HOST)
            with (
                patch.dict(sys.modules, {"routes.portal_session": host_check}),
                patch.dict(os.environ, env),
                patch.object(portal_holiday.time, "time_ns") as clock,
            ):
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

if __name__=="__main__":unittest.main()
