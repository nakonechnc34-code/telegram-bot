import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"deploy/closed_portal_owner_off"))
import sales_original_frontend as f
class Tests(unittest.TestCase):
    def test_exact_assets_and_documents(self):
        f.validate_assets()
        desktop=f.document()
        self.assertEqual(desktop.replace('<meta name="wokker-portal" content="sales">\n','',1).replace('<script src="'+f.GUARD_PATH+'"></script>\n    ','',1),f.original("sales.html").decode())
        mobile=f.document(True)
        self.assertEqual(mobile.replace('<script defer src="'+f.GUARD_PATH+'"></script>\n  ','',1),f.original("sales-mobile.html").decode())
        self.assertIn("script-src 'self' 'unsafe-hashes'",f.HEADERS["Content-Security-Policy"])
        self.assertNotIn("script-src 'self' 'unsafe-inline'",f.HEADERS["Content-Security-Policy"])
        for path,(name,mime,q) in f.STATIC_ASSETS.items():
            r=f.asset(path,q);self.assertEqual(r.status,200)
            self.assertEqual(r.body,f.original(name) if name else f.guard())
            self.assertEqual(f.asset(path,q+"x").status,404)
        self.assertEqual(f.asset("/api/sales/login","").status,404)
    def test_lower_assurance_banner(self):
        for mobile in (False,True):
            raw=f.page(mobile,"LOCAL_RESTORED_PRIOR_REPORT_ONLY",True).text
            self.assertIn("исходные квитанции недоступны",raw);self.assertIn("/sales/revenue-preview",raw)
            self.assertNotIn("sales-history-source-notice",f.page(mobile).text)
if __name__=="__main__":unittest.main()
