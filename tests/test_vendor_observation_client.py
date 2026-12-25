import json
import unittest
from unittest.mock import patch
from utils.vendor_observation_client import ObservationTransport,TransportError,NoRedirect,BASE,dispatch_body

class Response:
    status=200
    def __init__(self,data):self.data=json.dumps(data).encode()
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,n):return self.data[:n]

class ClientTests(unittest.TestCase):
    def test_exact_host_and_separate_auth(self):
        class Fake:
            def open(self,request,timeout):
                assert request.full_url==BASE+"/snapshot"
                assert request.get_header("Authorization")=="WokkerVendorObservation "+"A"*43
                assert request.get_header("Content-type")=="application/json"
                assert timeout==35
                return Response({"baseline":True,"visible":3,"queued":0})
        with patch("utils.vendor_observation_client.build_opener",return_value=Fake()):
            client=ObservationTransport("A"*43)
            self.assertEqual(client.post("snapshot",{})["visible"],3)
            with self.assertRaises(TransportError):client.post("https://elsewhere.invalid",{})
    def test_invalid_result_and_timeout_never_echo(self):
        class Fake:
            def open(self,*args,**kwargs):raise TimeoutError("private secret")
        with patch("utils.vendor_observation_client.build_opener",return_value=Fake()):
            with self.assertRaisesRegex(TransportError,"^server_unavailable_or_unconfirmed$"):
                ObservationTransport("A"*43).post("dispatch",{})
        class Invalid:
            def open(self,*args,**kw):return Response({"state":"unknown","secret":"private"})
        with patch("utils.vendor_observation_client.build_opener",return_value=Invalid()):
            with self.assertRaises(TransportError):ObservationTransport("A"*43).post("dispatch",{})
        with self.assertRaises(TransportError):NoRedirect().redirect_request()
    def test_pending_comment_is_bound_to_exact_snapshot(self):
        candidate={"state":"ready","observation_id":"a"*64,"restaurant_key":"a",
            "order_number":"261224-0000001","rating":2,"observed_at":"2026-12-24T11:00:00+00:00"}
        observation={"complete":True,"observed_at":"2026-12-24T11:00:00Z","through_date":"2026-12-24","rows":[
            {"restaurant_key":"a","visible_order_number":"261224-0000001","rating":2,"display_group_day":"2026-12-24"}]}
        self.assertEqual(dispatch_body(candidate,observation,"Суп холодный")["comment"],"Суп холодный")
        self.assertIsNone(dispatch_body(candidate,observation,None)["comment"])
        with self.assertRaises(TransportError):dispatch_body(dict(candidate,rating=5),observation,"wrong")
        with self.assertRaises(TransportError):dispatch_body(dict(candidate,observed_at="2026-12-24T10:00:00Z"),observation,"wrong")
    def test_preflight_exact_empty_payload_and_fixed_error_categories(self):
        from io import BytesIO
        from urllib.error import HTTPError
        class Fake:
            def open(self,request,timeout):
                assert request.full_url==BASE+"/preflight"
                assert request.data==b"{}"
                return Response({"state":"ready"})
        with patch("utils.vendor_observation_client.build_opener",return_value=Fake()):
            client=ObservationTransport("A"*43)
            self.assertEqual(client.post("preflight",{}),{"state":"ready"})
            with self.assertRaisesRegex(TransportError,"invalid_preflight"):client.post("preflight",{"secret":"not sent"})
        cases=[(403,{"error":"forbidden"},"preflight_tls_or_host_unverified"),
               (403,{"error":"forbidden_or_not_ready"},"preflight_credential_or_context_unverified"),
               (404,{"error":"unavailable"},"preflight_disabled_or_unavailable"),
               (403,{"error":"private text"},"server_unavailable_or_unconfirmed")]
        for status,data,code in cases:
            class Refused:
                def open(self,request,timeout):
                    raise HTTPError(request.full_url,status,"private",{},BytesIO(json.dumps(data).encode()))
            with patch("utils.vendor_observation_client.build_opener",return_value=Refused()):
                with self.assertRaisesRegex(TransportError,"^"+code+"$"):
                    ObservationTransport("A"*43).post("preflight",{})
        class Invalid:
            def open(self,*args,**kwargs):return Response({"state":"ready","message":"unexpected"})
        with patch("utils.vendor_observation_client.build_opener",return_value=Invalid()):
            with self.assertRaises(TransportError):ObservationTransport("A"*43).post("preflight",{})

    def test_requires_specific_token(self):
        with self.assertRaises(TransportError):ObservationTransport("not a token")
if __name__=="__main__":unittest.main()
