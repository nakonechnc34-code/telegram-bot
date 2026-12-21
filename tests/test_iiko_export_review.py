"""Synthetic upstream fixtures; no HTTP/data writes."""
import pytest
from scripts import wokker_iiko_export_review as export


def uid(n):
    return f"00000000-0000-4000-8000-{n:012x}"


def test_two_pages_and_exact_scope_with_leading_zero():
    seen=[]
    def fetch(path, body):
        seen.append((path,body))
        if path==export.ORGS:
            return {"organizations":[{"id":uid(1),"name":"Ереван Плаза","code":"006"},
                                     {"id":uid(2),"name":"Беляево","code":None}]}
        if path==export.TYPES:
            return {"items":[{"id":uid(3),"name":"Работа","code":"Р","isPresence":True,"isDeleted":False}],
                    "limit":100,"offset":0,"totalCount":1}
        assert body["filters"]==[{"field":"mainOrganizationId","value":uid(1)}]
        assert set(body["fields"])=={"id","mainOrganizationId","code","isFired"}
        offsets = range(body["offset"],min(body["offset"]+100,105))
        return {"items":[{"id":uid(n+40),"mainOrganizationId":uid(1),"code":f"{n:03}","isFired":n>0} for n in offsets],
                "limit":100,"offset":body["offset"],"totalCount":105}
    _, exact, unresolved, types, people = export.collect(fetch,[("a","006","Ереван Плаза"),("b","7","Беляево")])
    assert exact==[("a","006",uid(1))] and unresolved==[("b","7")]
    assert types==[(uid(3),"Работа","Р")]
    assert people==[(uid(1),uid(40),"000","false")]
    assert [b["offset"] for p,b in seen if p==export.EMP]==[0,100]


@pytest.mark.parametrize("reply",[
    {"items":[],"limit":100,"offset":0,"totalCount":2},
    {"items":[],"limit":100,"offset":9,"totalCount":0},
    {"items":[],"limit":100,"offset":0},
    {"items":[{"id":uid(1)},{"id":uid(1)}],"limit":100,"offset":0,"totalCount":2},
])
def test_bad_pages_fail_closed(reply):
    with pytest.raises(ValueError):
        list(export.complete_pages(lambda p,b:reply,export.EMP,{},100))
