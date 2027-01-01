import os
from datetime import datetime,timezone
from pathlib import Path
import unittest
from unittest.mock import patch
from routes.portal_holiday import mobile_vitrine_enabled,configured_mobile_end,resolve
from routes.portal_desktop_holiday import with_desktop_holiday,desktop_holiday_window
from deploy.closed_portal_owner_off.private_employee_launcher import FLAGS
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
if __name__=="__main__":unittest.main()
