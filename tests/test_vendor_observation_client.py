import json
import unittest
from unittest.mock import patch
from utils.vendor_observation_client import ObservationTransport,TransportError,NoRedirect,BASE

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
    def test_requires_specific_token(self):
        with self.assertRaises(TransportError):ObservationTransport("not a token")
if __name__=="__main__":unittest.main()
