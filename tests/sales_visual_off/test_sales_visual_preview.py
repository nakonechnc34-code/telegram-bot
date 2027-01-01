"""Original desktop/mobile Sales visual — synthetic scoped data only."""
import copy
from datetime import datetime,timedelta
from pathlib import Path
import sys
import unittest
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"deploy/closed_portal_owner_off"))
import sales_visual_preview as v

def fixture():
    now=datetime.now(ZoneInfo("Europe/Moscow"))
    days=[(now.date()-timedelta(days=1)).isoformat(),now.date().isoformat()]
    names={"a":"Точка Альфа","b":"Точка <img src=x onerror=alert(1)>"}
    def point(k,value):return dict(key=k,name=names[k],coverage="PRESENT" if value is not None else "UNKNOWN_NO_ROWS",turnover=value)
    return dict(source="SYNTHETIC SCOPED",observed_at=now.isoformat(),stale=True,metrics_qualified=False,checks=None,discounts=None,channels=None,publication_allowed=False,
       days=[dict(day=days[0],points=[point("a","90.00"),point("b","0.00")],present=2,unknown=0,turnover="90.00"),
             dict(day=days[1],points=[point("a","100.00"),point("b",None)],present=1,unknown=1,turnover=None)])
class Visual(unittest.TestCase):
    def test_exact_old_shell_css_no_old_js_or_login(self):
        for mobile in (False,True):
            h=v.render(fixture(),mobile)
            for css in (["sales-mobile.css"] if mobile else ["sales.css","sales-v47.css"]):
                self.assertIn(v.asset(css),h)
            self.assertNotIn('src="/sales.js',h);self.assertNotIn('src="/sales/mobile/app.js',h)
            self.assertNotIn('id="sales-login-form"',h);self.assertNotIn('fonts.googleapis.com',h)
            self.assertIn("Нет полного итога",h);self.assertIn("Подтверждено 100,00 ₽",h)
            self.assertIn("&lt;img src=x onerror=alert(1)&gt;",h)
            self.assertIn("Каналы",h)
            self.assertIn("connect-src 'none'",v.HEADERS["Content-Security-Policy"])
            self.assertIn("script-src 'sha256-",v.HEADERS["Content-Security-Policy"])
        self.assertIn('class="sales-v2-dashboard v47-overview"',v.render(fixture()))
        self.assertIn('class="card hero"',v.render(fixture(),True))
    def test_unknown_not_coerced_and_schema_fails_closed(self):
        for change in (
            lambda d:d.update(metrics_qualified=True),
            lambda d:d.update(checks=4),
            lambda d:d["days"][1]["points"][1].update(turnover="0.00"),
            lambda d:d["days"][1].update(turnover="100.00"),
            lambda d:d["days"][1]["points"][1].update(key="unscoped")):
            d=copy.deepcopy(fixture());change(d)
            with self.assertRaises((ValueError,TypeError,KeyError)):v.render(d)
if __name__=="__main__":unittest.main()
