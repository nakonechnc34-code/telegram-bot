"""Disposable PG17 closed-network read-only SQL tests; no actual source."""
from pathlib import Path
import json
import os
import socket
import subprocess as sp
import sys
import tempfile
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
import local_identity_evidence as h

name=sys.argv[1]
def db(sql,args=()):
    r=sp.run(["docker","exec","-i",name,"psql",*args],input=sql.encode(),capture_output=True,check=True)
    return r.stdout
common=("-XAtq","-U","postgres","-d","postgres","-v","ON_ERROR_STOP=1")
db("""CREATE TABLE public.restaurants(key text,name text,force_status text);
CREATE TABLE public.restaurant_integrations(restaurant_key text,iiko_name text,iiko_code text,restaurant_email text);
INSERT INTO public.restaurants VALUES('fixture_a','Fixture Point','open'),('fixture_b','Other','open');
INSERT INTO public.restaurant_integrations VALUES('fixture_a','Fixture iiko','A1','DO_NOT_READ'),('fixture_b','Other iiko','B2','DO_NOT_READ');""",common)
raw=db("""SELECT current_setting('port'),current_setting('data_directory'),current_setting('unix_socket_directories'),
(SELECT oid::text FROM pg_database WHERE datname=current_database()),(SELECT system_identifier::text FROM pg_control_system())""",common)
port,data,sock,oid,system=raw.decode().strip().split("|")
def card(oid=oid,key="fixture_a"):
    return db(h.SQL,h.psql_args(port,data,sock,oid,system,"Fixture Point",key))
assert h.card_value(card(),"fixture_a")=={"key":"fixture_a","name":"Fixture iiko","code":"A1"}
assert b"DO_NOT_READ" not in card()
assert not card(oid="999999") and not card(key="fixture_b")
db("UPDATE public.restaurants SET force_status='closed' WHERE key='fixture_a'",common)
assert not card()
db("UPDATE public.restaurants SET force_status='open' WHERE key='fixture_a'; INSERT INTO public.restaurants VALUES('duplicate','Fixture Point','open')",common)
assert not card()
db("DELETE FROM public.restaurants WHERE key='duplicate'; INSERT INTO public.restaurant_integrations VALUES('other','Fixture iiko','A1','DO_NOT_READ')",common)
assert not card()
db("DELETE FROM public.restaurant_integrations WHERE restaurant_key='other'; ALTER TABLE public.restaurant_integrations RENAME COLUMN iiko_code TO absent_code",common)
assert not card()
print("PG17_LOCAL_CARD_SCHEMA_CLUSTER_UNIQUE_READONLY_OK")
with patch.object(h.socket,"getaddrinfo",return_value=[(socket.AF_INET,socket.SOCK_STREAM,6,"",("8.8.8.8",443))]) as dns:
    assert h.resolve()["selected_ipv4"]=="8.8.8.8";dns.assert_called_once_with(h.HOST,443,socket.AF_INET,socket.SOCK_STREAM)
with patch.object(h.socket,"getaddrinfo",return_value=[(socket.AF_INET,socket.SOCK_STREAM,6,"",("127.0.0.1",443))]):
    try:h.resolve()
    except ValueError:pass
    else:raise AssertionError("private address accepted")
with tempfile.TemporaryDirectory() as d:
    from pathlib import Path
    p=Path(d)/"cert.pem"
    sp.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=fixture",
            "-keyout",str(Path(d)/"k"),"-out",str(p)],check=True,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    assert h.pem_set(p.read_bytes())==h.pem_set(p.read_bytes()*2)
    try:h.pem_set(b"invalid")
    except ValueError:pass
    else:raise AssertionError("invalid cert")
print("CA_PEM_AND_DNS_PARSER_SYNTHETIC_OK_NO_PROVIDER")
