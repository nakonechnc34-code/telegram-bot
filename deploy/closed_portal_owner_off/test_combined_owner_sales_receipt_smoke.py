"""Closed synthetic sequence: no real socket, credentials, or source data."""
import unittest
import json
from urllib.parse import parse_qs
import combined_owner_sales_receipt_smoke as s
def preview():
    dates=[]
    for d in range(2):
        pts=[dict(key=str(i),coverage="UNKNOWN_NO_ROWS" if d==0 and i<6 else "PRESENT",turnover=None if d==0 and i<6 else "10.00") for i in range(14)]
        u=sum(x["coverage"]=="UNKNOWN_NO_ROWS" for x in pts)
        dates.append(dict(day=str(d),points=pts,present=14-u,unknown=u,turnover=None if u else "140.00"))
    return dict(metrics_qualified=False,publication_allowed=False,checks=None,discounts=None,channels=None,days=dates)
class Fixture:
    def __init__(self):self.logged=False;self.logins=0;self.logouts=0;self.calls=[];self.fail=False
    def send(self,method,path,body=None,cookie=None,ctype=None):
        self.calls.append((method,path))
        if path=="/api/portal/login":
            self.logins+=1;self.logged=True
            return 200,[("set-cookie",s.COOKIE+"="+"a"*43+"; Path=/; Secure; HttpOnly; SameSite=Lax")],b'{"ok":true}'
        if not self.logged or cookie!="a"*43:return 401,[],b"{}"
        if path=="/api/portal/logout":
            self.logouts+=1;self.logged=False;return 200,[],b'{"ok":true}'
        if path=="/api/portal/session":return 200,[],b'{"ok":true}'
        if path=="/api/portal/workspace":return 200,[],json.dumps({"workdesk_role":"owner","connected_modules":{"sales":"/sales"}}).encode()
        if path=="/api/portal/launch":
            return (303,[("location","/sales/mobile")],b"") if parse_qs(body.decode())=={"destination":["/sales"]} else (404,[],b"")
        if path=="/sales":return 303,[("location","/sales/mobile")],b""
        if path=="/sales/mobile":return 200,[],"Закрытая проверка. Нет подтверждённых данных".encode()
        if path=="/api/portal/closed/sales/history":return 503,[],b"{}"
        if path=="/api/portal/closed/sales/revenue-preview":
            v=preview()
            if self.fail:v["days"][0]["points"][0]["turnover"]="0.00"
            return 200,[],json.dumps(v).encode()
        raise AssertionError(path)
class Tests(unittest.TestCase):
    def test_one_login_normal_native_tile_logout(self):
        f=Fixture();self.assertEqual(s.smoke("fixture","fixture",ask=f.send),(14,22,6))
        self.assertEqual((f.logins,f.logouts),(1,1))
        self.assertFalse(f.logged)
    def test_unknown_zero_failure_still_logout(self):
        f=Fixture();f.fail=True
        with self.assertRaises(Exception):s.smoke("fixture","fixture",ask=f.send)
        self.assertEqual((f.logins,f.logouts),(1,1));self.assertFalse(f.logged)
    def test_failed_preflight_never_posts_and_identifies_route(self):
        calls=[]
        def send(method,path,**kwargs):
            calls.append((method,path))
            return (404 if path=="/sales" else 401),[],b"{}"
        with self.assertRaisesRegex(s.Hold,"/sales HTTP 404"):
            s.smoke("fixture","never-transmitted",ask=send)
        self.assertEqual(calls,[("GET","/api/portal/session"),("GET","/sales")])
    def test_exact_anonymous_redirect_only_to_static_root(self):
        def send(method,path):
            if path=="/sales/mobile":return 303,[("Location","/")],b""
            if path=="/":return 200,[],b'<form id="login" method="post" action="/api/portal/login"><section id="workspace" hidden>'
            return 401,[],b"{}"
        s.preauth(send)
        for h,b in (([("Location","/other")],b""),([("Location","/"),("Set-Cookie","foo=bar")],b""),([("Location","/")],b"leak")):
            with self.assertRaises(s.Hold):s.preauth(lambda method,path:(303,h,b) if path=="/sales/mobile" else send(method,path))
        with self.assertRaises(s.Hold):s.preauth(lambda method,path:(200,[],b'{"turnover":1}') if path=="/" else send(method,path))
    def test_empty_and_oversize_never_post(self):
        for value,marker in (("","EMPTY"),("x"*17000,"TOO_LARGE")):
            calls=[]
            def send(method,path,**kwargs):
                calls.append(method);return 401,[],b"{}"
            with self.assertRaisesRegex(s.Hold,marker):s.smoke("fixture",value,ask=send)
            self.assertNotIn("POST",calls)
    def test_numeric_unexpected_http_and_transport(self):
        for status in (400,500,503):
            def send(method,path,**kwargs):return (status if method=="POST" else 401),[],b"DONT_PRINT_RESPONSE"
            with self.assertRaisesRegex(s.Hold,"HTTP_"+str(status)+"_NO_RETRY"):s.smoke("fixture","dummy",ask=send)
        for exc,marker in ((TimeoutError(),"TIMEOUT"),(ConnectionError(),"EXCEPTION")):
            def send(method,path,**kwargs):
                if method=="POST":raise exc
                return 401,[],b"{}"
            with self.assertRaisesRegex(s.Hold,"TRANSPORT_"+marker):s.smoke("fixture","dummy",ask=send)
    def test_no_retry_bad_login(self):
        f=Fixture()
        with self.assertRaises(Exception):
            s.smoke("fixture","bad",ask=lambda *a,**k:(401,[],b'{}'))
if __name__=="__main__":unittest.main()
