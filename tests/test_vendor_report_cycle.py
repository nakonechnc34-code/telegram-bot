"""Offline exact endpoint envelope tests; no provider, actual credentials or DB."""
from datetime import datetime, timedelta
from dataclasses import replace
from uuid import UUID
from unittest.mock import Mock
import pytest
from scripts import vendor_report_cycle as cycle, vendor_report_preflight as prep
from utils import yandex_collector_contract as c

SCHEDULE = str(UUID(int=1))
MAPPING = {k: "Synthetic " + k for k in prep.NETWORK}


def sample(kind, now):
    common = dict(source="vendor", interface="authorized_visible_ui", complete=True,
                  service_filter_confirmed=True, observed_at=now.isoformat())
    day = now.date()
    if kind == "digest":
        dates = [(day - timedelta(days=i)).isoformat() for i in range(prep.PERIODS[now.weekday()],0,-1)]
        return dict(common, visible_service_filter="Все сервисы", service="vendor_all",
                    all_ratings=True, visible_service_options=["Еда", "Деливери"],
                    from_date=dates[0], through_date=dates[-1],
                    points=[dict(restaurant_key=k, source_key=v, complete=True,
                                 days=[dict(source_date=d, date_semantics="review_date",
                                            complete=True, pagination_complete=True,
                                            count_observed=True, observed_at=now.isoformat(),
                                            expected_count=1, ratings={"1":0,"2":0,"3":0,"4":0,"5":1})
                                       for d in dates]) for k,v in MAPPING.items()])
    points=[]
    for k,v in MAPPING.items():
        p=dict(restaurant_key=k,source_key=v,complete=True,rating_observed_at=now.isoformat(),rating="4.6")
        if k in prep.TERRITORY:
            p.update(forecast_observed_at=now.isoformat(),current_user_rating="4.6",
                     next_user_rating="4.7",number_of_five_star_reviews=3,needed_confirmed=True)
        points.append(p)
    return dict(common,visible_service_filter="all",observed_services=["eda","delivery"],
                expected_count=14,points=points)


def fixture(tmp_path, kind, day=28):
    now = datetime(2026,12,day,14,32 if kind=="ratings" else 42,tzinfo=c.MOSCOW)
    stamp = [now]
    grant = [cycle.Authority(SCHEDULE,cycle.mapping_digest(MAPPING),"a"*64,
                             now-timedelta(minutes=2),now+timedelta(minutes=8))]
    path=tmp_path/"claims";path.mkdir(mode=0o700)
    env={cycle.FLAG:"1"}
    capture=Mock(return_value=sample(kind,now))
    receipt=Mock(return_value=({"accepted":True,"count":14 if kind=="ratings" else 14*prep.PERIODS[now.weekday()],"replayed":False},200))
    params=dict(mapping=dict(MAPPING),schedule_id=SCHEDULE,read_authority=lambda:grant[0],
                capture=capture,receiver=receipt,claim_directory=path,clock=lambda:stamp[0],env=env)
    return params,stamp,grant


@pytest.mark.parametrize("kind",["ratings","digest"])
@pytest.mark.parametrize("day",[28,30])
def test_real_preflight_envelope_to_exact_receiver_once(tmp_path,kind,day):
    p,stamp,grant=fixture(tmp_path,kind,day)
    assert cycle.run_card(kind,**p)=="accepted"
    scope,payload,guard=p["receiver"].call_args.args
    assert scope==cycle.KINDS[kind] and guard()
    assert payload==prep.prepare(kind,MAPPING,sample(kind,stamp[0]),stamp[0])
    assert len(payload["coverage"])==14
    if kind=="digest":
        assert len(payload["snapshot"]["coverage"])==14*prep.PERIODS[stamp[0].weekday()]
        assert payload["snapshot"]["service"]=="vendor_all"
    else:
        assert sum("needed_confirmed" in r for r in payload["snapshot"]["rows"])==6
    assert cycle.run_card(kind,**p)=="already_attempted"
    assert p["capture"].call_count==p["receiver"].call_count==1


@pytest.mark.parametrize("failure",["off","wrong_slot","wrong_mapping","expired","wrong_scope"])
def test_no_source_read_or_claim_without_authority(tmp_path,failure):
    p,stamp,grant=fixture(tmp_path,"ratings")
    if failure=="off": p["env"].clear()
    elif failure=="wrong_slot":stamp[0]+=timedelta(minutes=10)
    elif failure=="expired":grant[0]=replace(grant[0],until=stamp[0])
    elif failure=="wrong_scope":grant[0]=replace(grant[0],scope="order_alerts")
    else:p["mapping"]["cdm"]="Other mapping"
    assert cycle.run_card("ratings",**p) in {"disabled","authority_invalid"}
    assert p["capture"].call_count==p["receiver"].call_count==0
    assert not list(p["claim_directory"].iterdir())


@pytest.mark.parametrize("failure",["service","coverage","forecast","future","revoke","blocked"])
def test_incomplete_capture_stops_no_receiver_and_no_retry(tmp_path,failure):
    kind="ratings" if failure in ("forecast","revoke","blocked") else "digest"
    p,stamp,grant=fixture(tmp_path,kind)
    obs=sample(kind,stamp[0])
    if failure=="service":obs["visible_service_options"]=["Еда"]
    elif failure=="coverage":obs["points"][0]["days"].pop()
    elif failure=="forecast":
        next(row for row in obs["points"] if row["restaurant_key"] in prep.TERRITORY).pop("needed_confirmed")
    elif failure=="future":obs["points"][0]["days"][0]["observed_at"]=(stamp[0]+timedelta(seconds=1)).isoformat()
    def capture(*args):
        args[-1]()
        if failure=="revoke":grant[0]=replace(grant[0],scope="revoked")
        elif failure=="blocked":raise TimeoutError("provider blocked")
        return obs
    p["capture"].side_effect=capture
    assert cycle.run_card(kind,**p)==("source_stopped" if failure=="blocked" else "capture_incomplete")
    p["receiver"].assert_not_called()
    if failure=="blocked":
        assert cycle.run_card(kind,**p)=="source_stopped"
        stamp[0]+=timedelta(minutes=10)
        grant[0]=replace(grant[0],until=stamp[0]+timedelta(minutes=8))
        assert cycle.run_card("digest",**p)=="source_stopped"
    elif failure!="revoke":
        assert cycle.run_card(kind,**p)=="already_attempted"
    else:assert cycle.run_card(kind,**p)=="authority_invalid"
    assert p["capture"].call_count==1


@pytest.mark.parametrize("failure",["timeout","wrong_count","replayed","rejected"])
def test_uncertain_receipt_never_retried(tmp_path,failure):
    p,stamp,grant=fixture(tmp_path,"ratings")
    if failure=="timeout":p["receiver"].side_effect=TimeoutError()
    elif failure=="wrong_count":p["receiver"].return_value=({"accepted":True,"count":13,"replayed":False},200)
    elif failure=="replayed":p["receiver"].return_value=({"accepted":True,"count":14,"replayed":True},200)
    else:p["receiver"].return_value=({"accepted":False},409)
    assert cycle.run_card("ratings",**p)=="receiver_unconfirmed"
    assert cycle.run_card("ratings",**p)=="already_attempted"
    assert p["capture"].call_count==p["receiver"].call_count==1



# The actual HTTPS receiver port is isolated with a fake connection; the
# full collector handler contract is also exercised in test_yandex_collector.
class FakeResponse:
    def __init__(self, value=None, *, status=200, raw=None, headers=None):
        import json
        self.status = status
        self.raw = raw if raw is not None else json.dumps(value).encode()
        self.headers = headers if headers is not None else [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(self.raw)))]
        self.read_calls = []
    def getheaders(self):
        return self.headers
    def read(self, n):
        self.read_calls.append(n)
        return self.raw[:n]


class FakeConnection:
    def __init__(self, response):
        self.response = response
        self.connect_calls = 0
        self.requests = []
        self.closed = False
    def connect(self):
        self.connect_calls += 1
    def request(self, method, path, *, body, headers):
        assert self.connect_calls == 1
        self.requests.append((method,path,body,headers))
    def getresponse(self):
        if isinstance(self.response, Exception):
            raise self.response
        return self.response
    def close(self):
        self.closed = True


def receiver_fixture(tmp_path, kind, monkeypatch, response=None):
    from scripts import vendor_report_receiver as rx
    params, stamp, grant = fixture(tmp_path, kind)
    directory=tmp_path/"credentials"
    directory.mkdir(mode=0o700)
    auth="WokkerCollector "+str(UUID(int=2))+"."+"A"*43
    scope=cycle.KINDS[kind]
    token=directory/(scope+".authorization")
    token.write_text(auth+"\n",encoding="ascii")
    token.chmod(0o600)
    env={rx.FLAG:"1"}
    port=rx.Receiver(directory,env=env)
    count=14 if kind=="ratings" else 42
    response=response if response is not None else FakeResponse({"accepted":True,"count":count,"replayed":False})
    conn=FakeConnection(response)
    connect=Mock(return_value=conn)
    monkeypatch.setattr(rx,"_connection",connect)
    params["receiver"]=port
    return rx,params,stamp,grant,token,auth,scope,conn,connect,env


@pytest.mark.parametrize("kind",["ratings","digest"])
def test_https_receiver_cycle_exact_request(tmp_path,kind,monkeypatch):
    import json
    rx,p,stamp,grant,token,auth,scope,conn,connect,env=receiver_fixture(tmp_path,kind,monkeypatch)
    assert cycle.run_card(kind,**p)=="accepted"
    method,path,body,headers=conn.requests[0]
    assert method=="POST" and path==rx.PATHS[scope]
    assert set(headers)=={"Authorization","Content-Type","Accept","Content-Length","Connection"}
    assert headers["Authorization"]==auth and headers["Content-Type"]=="application/json"
    assert int(headers["Content-Length"])==len(body)<=rx.MAX_REQUEST
    assert json.loads(body)==prep.prepare(kind,MAPPING,sample(kind,stamp[0]),stamp[0])
    assert conn.closed and conn.response.read_calls==[rx.MAX_RESPONSE+1]
    assert cycle.run_card(kind,**p)=="already_attempted"
    assert connect.call_count==conn.connect_calls==len(conn.requests)==p["capture"].call_count==1


def test_https_connection_is_pinned_origin_and_standard_verified_tls(monkeypatch):
    import ssl
    from scripts import vendor_report_receiver as rx
    factory=Mock(return_value=object())
    monkeypatch.setattr(rx.http.client,"HTTPSConnection",factory)
    rx._connection()
    args,kwargs=factory.call_args
    assert args==("wokkeruser.ru",) and kwargs["port"]==443
    assert kwargs["timeout"]==10
    context=kwargs["context"]
    assert context.verify_mode==ssl.CERT_REQUIRED and context.check_hostname
    assert context.minimum_version>=ssl.TLSVersion.TLSv1_2 and context.keylog_filename is None


@pytest.mark.parametrize("failure",["off","scope","malformed","perms","link","hardlink","missing",
                                     "wrong_payload","extra_raw_field","body_limit"])
def test_receiver_no_request_without_private_exact_material(tmp_path,failure,monkeypatch):
    import os
    rx,p,stamp,grant,token,auth,scope,conn,connect,env=receiver_fixture(tmp_path,"ratings",monkeypatch)
    payload=prep.prepare("ratings",MAPPING,sample("ratings",stamp[0]),stamp[0])
    if failure=="off":env.clear()
    elif failure=="scope":scope="maps_ratings"
    elif failure=="malformed":token.write_text("Bearer "+auth)
    elif failure=="perms":token.chmod(0o644)
    elif failure=="link":
        original=token.with_suffix(".original");token.rename(original);token.symlink_to(original)
    elif failure=="hardlink":os.link(token,token.with_suffix(".hardlink"))
    elif failure=="missing":token.unlink()
    elif failure=="wrong_payload":payload["snapshot"]["source"]="maps"
    elif failure=="extra_raw_field":payload["snapshot"]["rows"][0]["comment"]="Never send"
    elif failure=="body_limit":monkeypatch.setattr(rx,"MAX_REQUEST",1)
    with pytest.raises(rx.Unavailable):
        p["receiver"](scope,payload,lambda:True)
    connect.assert_not_called()


@pytest.mark.parametrize("failure",["redirect","server_error","timeout","wrong_count","replayed",
                                     "dup_json","extra_field","wrong_type","oversize","bad_length",
                                     "dup_type","gzip","ambiguous_transfer","authorization_lost"])
def test_receiver_uncertainty_never_retried(tmp_path,failure,monkeypatch):
    from scripts import vendor_report_receiver as rx
    default={"accepted":True,"count":14,"replayed":False}
    if failure=="redirect":response=FakeResponse({},status=302,headers=[("Location","https://invalid.example/")])
    elif failure=="server_error":response=FakeResponse({},status=503)
    elif failure=="timeout":response=TimeoutError("fake secret text")
    elif failure=="wrong_count":response=FakeResponse(dict(default,count=13))
    elif failure=="replayed":response=FakeResponse(dict(default,replayed=True))
    elif failure=="dup_json":response=FakeResponse(raw=b'{"accepted":true,"count":14,"count":14,"replayed":false}')
    elif failure=="extra_field":response=FakeResponse(dict(default,secret="never exposed"))
    elif failure=="wrong_type":response=FakeResponse(default,headers=[("Content-Type","text/html")])
    elif failure=="oversize":response=FakeResponse(raw=b"x"*(rx.MAX_RESPONSE+1),headers=[("Content-Type","application/json")])
    elif failure=="bad_length":response=FakeResponse(default,headers=[("Content-Type","application/json"),("Content-Length","1")])
    elif failure=="dup_type":response=FakeResponse(default,headers=[("Content-Type","application/json"),("Content-Type","application/json")])
    elif failure=="gzip":response=FakeResponse(default,headers=[("Content-Type","application/json"),("Content-Encoding","gzip")])
    elif failure=="ambiguous_transfer":response=FakeResponse(default,headers=[("Content-Type","application/json"),("Content-Length","1"),("Transfer-Encoding","chunked")])
    else:response=FakeResponse(default)
    rx,p,stamp,grant,token,auth,scope,conn,connect,env=receiver_fixture(tmp_path,"ratings",monkeypatch,response)
    if failure=="authorization_lost":
        original=conn.connect
        def expire():
            original(); env.clear()
        conn.connect=expire
    assert cycle.run_card("ratings",**p)=="receiver_unconfirmed"
    assert cycle.run_card("ratings",**p)=="already_attempted"
    assert connect.call_count==1 and conn.closed
    assert len(conn.requests)==(0 if failure=="authorization_lost" else 1)
    if failure in ("redirect","server_error"):
        assert not response.read_calls


def panel_fixture(now):
    earlier=now-timedelta(seconds=45)
    evidence=dict(source="vendor",interface="authorized_visible_ui",service_filter_confirmed=True,
        observed_services=["eda","delivery"],list_heading="15 ресторанов",list_filter="Все доставки",
        enabled_heading="Включены",disabled_heading="Отключены",expanded_visible=True,
        list_observed_at=earlier.isoformat(),excluded_statuses=["Отключён"],rows=[])
    for k,address in sorted(MAPPING.items()):
        row=dict(restaurant_key=k,source_key=address,status_text="Подключён",rating_text="4.7")
        if k in prep.TERRITORY:
            row["detail"]=dict(navigation_verified=True,observed_at=now.isoformat(),
                overall_rating_text="4.7",overall_basis_text="Основан на оценках пользователей и кол-ве отмен на стороне ресторана",
                user_rating_text="Оценка пользователей 4.2",cancel_rating_text="Рейтинг отмен 4.9",
                user_detail_text="Оценка пользователей: 4.2",
                user_basis_text="На основе 200 последних оценок. Чем новее оценка, тем больше она влияет на рейтинг",
                forecast_text="Еще 3 пятёрки, и оценка пользователя вырастет до 4.3")
        evidence["rows"].append(row)
    return evidence


def test_operator_visible_panel_to_exact_ratings_receipt(tmp_path):
    import json
    now=datetime(2026,12,28,14,34,tzinfo=c.MOSCOW)
    evidence=panel_fixture(now)
    prepared=prep.prepare("ratings",MAPPING,prep.panel_capture(MAPPING,evidence,now),now)
    snapshot=prepared["snapshot"]
    assert snapshot["expected_count"]==14 and len(snapshot["rows"])==14
    assert c.visible_observation_time(snapshot["observed_at"],now)==now-timedelta(seconds=45)
    assert all(r["rating"]=="4.7" for r in snapshot["rows"])
    forecasts=[r for r in snapshot["rows"] if "needed_confirmed" in r]
    assert len(forecasts)==6
    assert all(r["current_user_rating"]=="4.2" and r["next_user_rating"]=="4.3"
               and r["number_of_five_star_reviews"]==3 for r in forecasts)
    source=tmp_path/"panel.json";source.write_text(json.dumps(evidence,ensure_ascii=False))
    mapping=tmp_path/"mapping.json";mapping.write_text(json.dumps(MAPPING))
    result=tmp_path/"out.json"
    assert prep.main(["ratings","--mapping",str(mapping),"--capture",str(source),"--capture-format","rating-panel",
                      "--output",str(result),"--collector-envelope"],now=now)==0
    assert json.loads(result.read_text())==prepared
    assert prep.main(["digest","--mapping",str(mapping),"--capture",str(source),"--capture-format","rating-panel",
                      "--output",str(tmp_path/"bad.json")],now=now)==2
    assert not (tmp_path/"bad.json").exists()


@pytest.mark.parametrize("failure",["services","unconfirmed","unexpanded","unknown_heading","extra_enabled",
    "closed_point","duplicate","detail_missing","detail_navigation","composite_changed","user_mismatch",
    "wrong_label","wrong_forecast","wrong_plural","decreasing","oldest_stale","future_detail","extra_id"])
def test_visible_panel_fail_closed(failure):
    now=datetime(2026,12,28,14,34,tzinfo=c.MOSCOW)
    evidence=panel_fixture(now)
    row=next(x for x in evidence["rows"] if "detail" in x)
    detail=row["detail"]
    if failure=="services":evidence["observed_services"]=["eda"]
    elif failure=="unconfirmed":evidence["service_filter_confirmed"]=False
    elif failure=="unexpanded":evidence["expanded_visible"]=False
    elif failure=="unknown_heading":evidence["list_heading"]="14 ресторанов"
    elif failure=="extra_enabled":evidence["rows"].append(row.copy())
    elif failure=="closed_point":row["status_text"]="Отключён"
    elif failure=="duplicate":evidence["rows"][-1]=evidence["rows"][0]
    elif failure=="detail_missing":row.pop("detail")
    elif failure=="detail_navigation":detail["navigation_verified"]=False
    elif failure=="composite_changed":detail["overall_rating_text"]="4.6"
    elif failure=="user_mismatch":detail["user_detail_text"]="Оценка пользователей: 4.3"
    elif failure=="wrong_label":detail["user_rating_text"]="Рейтинг отмен 4.2"
    elif failure=="wrong_forecast":detail["forecast_text"]="Еще 3 пятёрки, и рейтинг ресторана вырастет до 4.8"
    elif failure=="wrong_plural":detail["forecast_text"]="Еще 11 пятёрки, и оценка пользователя вырастет до 4.3"
    elif failure=="decreasing":detail["forecast_text"]="Еще 3 пятёрки, и оценка пользователя вырастет до 4.1"
    elif failure=="oldest_stale":evidence["list_observed_at"]=(now-timedelta(minutes=11)).isoformat()
    elif failure=="future_detail":detail["observed_at"]=(now+timedelta(seconds=1)).isoformat()
    elif failure=="extra_id":detail["order_number"]="synthetic"
    with pytest.raises(ValueError):
        prep.prepare("ratings",MAPPING,prep.panel_capture(MAPPING,evidence,now),now)


@pytest.mark.parametrize(("word","count"),[("пятёрка",1),("пятёрки",2),("пятёрок",5),("пятёрок",11),("пятёрка",21),("пятёрки",32)])
def test_exact_forecast_grammatical_fixture(word,count):
    assert prep.panel_forecast(f"Еще {count} {word}, и оценка пользователя вырастет до 4,3")== (count,"4.3")

# Synthetic rank/card fixtures mirror the normalized manual UI evidence shape,
# never a native export or live selector. No identity keys or visitor data.
def visual_digest_fixture(now):
    dates=[(now.date()-timedelta(days=i)).isoformat() for i in range(prep.PERIODS[now.weekday()],0,-1)]
    evidence=dict(source="vendor",interface="authorized_visible_ui",complete=True,cells=[],network_days=[])
    keys=sorted(MAPPING)
    def row(day,keys,cardlist):
        n=len(cardlist)
        segments=[cardlist[:20],cardlist[20:]] if n>20 else [cardlist]
        pages=[]; seen=0
        for i,segment in enumerate(segments):
            seen+=len(segment)
            pages.append(dict(observed_at=(now-timedelta(seconds=30-i)).isoformat(),
                heading_total=n,new_cards=segment,visible_count=seen,
                more_text="Посмотреть ещё" if i<len(segments)-1 else "",
                unique_visible=True,append_verified=True))
        return dict(from_date=day,through_date=day,date_semantics="review_date",
            visible_service_filter="Все сервисы",visible_service_options=["Еда","Деливери"],
            all_ratings=True,selected_points=keys,heading_total=n,pages=pages)
    for i,day in enumerate(dates):
        count=[72,74,94][i]
        allcards=[]
        for j,k in enumerate(keys):
            # One explicit zero; allocate its synthetic share to the next point.
            n=count//13+(j-1<count%13) if j else 0
            cards=[dict(restaurant_key=k,source_key=MAPPING[k],visible=True,
                stars=[prep.STAR_SOLID]*((x+j+i)%5+1)+[prep.STAR_GRAY]*(4-(x+j+i)%5))
                for x in range(n)]
            from copy import deepcopy
            allcards+=deepcopy(cards)
            evidence["cells"].append(dict(row(day,[k],cards),restaurant_key=k,source_key=MAPPING[k]))
        evidence["network_days"].append(row(day,keys,allcards))
        assert len(allcards)==count
    return evidence


def test_visible_ui_digest_real_preflight_contract(tmp_path):
    import json
    now=datetime(2026,12,28,14,44,tzinfo=c.MOSCOW)
    evidence=visual_digest_fixture(now)
    obs=prep.visible_digest_capture(MAPPING,evidence,now)
    p=prep.prepare("digest",MAPPING,obs,now)
    assert p["snapshot"]["expected_count"]==240
    assert len(p["snapshot"]["coverage"])==42
    assert [sum(x["expected_count"] for x in p["snapshot"]["coverage"] if x["source_date"]==f"2026-12-{d}") for d in (25,26,27)]==[72,74,94]
    assert sum(x["expected_count"]==0 for x in p["snapshot"]["coverage"])==3
    assert c.visible_observation_time(p["snapshot"]["observed_at"],now)==now-timedelta(seconds=30)
    for name,value in (("mapping",MAPPING),("capture",evidence)):
        (tmp_path/(name+".json")).write_text(json.dumps(value),encoding="utf-8")
    out=tmp_path/"output.json"
    assert prep.main(["digest","--mapping",str(tmp_path/"mapping.json"),"--capture",str(tmp_path/"capture.json"),
        "--capture-format","visible-ui","--output",str(out),"--collector-envelope"],now=now)==0
    assert json.loads(out.read_text())==p
    assert "stars" not in out.read_text() and "new_cards" not in out.read_text()


@pytest.mark.parametrize("failure",["missing_cell","duplicate_cell","missing_point","partial","more","duplicate_page",
    "wrong_count","wrong_star","out_of_order_star","extra_private","wrong_date","wrong_filter","rank_disagreement","stale","future"])
def test_visible_digest_rejects_bad_evidence(failure):
    now=datetime(2026,12,28,14,44,tzinfo=c.MOSCOW)
    evidence=visual_digest_fixture(now)
    full=evidence["network_days"][0]; page=full["pages"][0]
    card=page["new_cards"][0]
    if failure=="missing_cell":evidence["cells"].pop()
    elif failure=="duplicate_cell":evidence["cells"][0]=evidence["cells"][1]
    elif failure=="missing_point":full["selected_points"].pop()
    elif failure=="partial":full["pages"].pop()
    elif failure=="more":full["pages"][-1]["more_text"]="Посмотреть ещё"
    elif failure=="duplicate_page":page["unique_visible"]=False
    elif failure=="wrong_count":page["heading_total"]+=1
    elif failure=="wrong_star":card["stars"][0]="red"
    elif failure=="out_of_order_star":card["stars"]=[prep.STAR_GRAY,prep.STAR_SOLID]+[prep.STAR_GRAY]*3
    elif failure=="extra_private":card["order_id"]="not permitted"
    elif failure=="wrong_date":full["through_date"]="2026-12-27"
    elif failure=="wrong_filter":full["visible_service_options"]=["Еда"]
    elif failure=="rank_disagreement":card["stars"]=[prep.STAR_SOLID]*5 if card["stars"]!=[prep.STAR_SOLID]*5 else [prep.STAR_SOLID]+[prep.STAR_GRAY]*4
    elif failure=="stale":page["observed_at"]=(now-timedelta(minutes=11)).isoformat()
    else:page["observed_at"]=(now+timedelta(seconds=1)).isoformat()
    with pytest.raises(ValueError):
        prep.prepare("digest",MAPPING,prep.visible_digest_capture(MAPPING,evidence,now),now)


def visible_rating_fixture(now):
    evidence=panel_fixture(now)
    template=next(row["detail"] for row in evidence["rows"] if "detail" in row)
    for i,row in enumerate(evidence["rows"]):
        row["detail"]=dict(row.get("detail",template))
        if row["restaurant_key"] not in prep.TERRITORY:row["detail"].pop("forecast_text")
        # Four independently observed list/overall mismatches, synthetic values.
        if i<4:row["rating_text"]="4.6"
    return evidence


def test_visible_rating_exact_detail_over_list():
    now=datetime(2026,12,28,14,34,tzinfo=c.MOSCOW)
    obs=prep.visible_rating_capture(MAPPING,visible_rating_fixture(now),now)
    p=prep.prepare("ratings",MAPPING,obs,now)
    assert all(row["rating"]=="4.7" for row in p["snapshot"]["rows"])
    assert sum("needed_confirmed" in row for row in p["snapshot"]["rows"])==6
    assert c.visible_observation_time(p["snapshot"]["observed_at"],now)==now-timedelta(seconds=45)


@pytest.mark.parametrize("failure",["detail_missing","detail_unverified","wrong_mapping","wrong_basis","wrong_forecast","extra_forecast","future","wrong_scope"])
def test_visible_rating_rejects_missing_or_unproven(failure):
    now=datetime(2026,12,28,14,34,tzinfo=c.MOSCOW)
    evidence=visible_rating_fixture(now)
    row=next(row for row in evidence["rows"] if row["restaurant_key"] in prep.TERRITORY)
    detail=row["detail"]
    if failure=="detail_missing":evidence["rows"][-1].pop("detail")
    elif failure=="detail_unverified":detail["navigation_verified"]=False
    elif failure=="wrong_mapping":row["source_key"]="wrong"
    elif failure=="wrong_basis":detail["overall_basis_text"]="unknown"
    elif failure=="wrong_forecast":detail["forecast_text"]="Еще 3 пятёрки, и оценка пользователя вырастет до 4.1"
    elif failure=="extra_forecast":next(row for row in evidence["rows"] if row["restaurant_key"] not in prep.TERRITORY)["detail"]["forecast_text"]=detail["forecast_text"]
    elif failure=="future":detail["observed_at"]=(now+timedelta(seconds=1)).isoformat()
    else:evidence["observed_services"]=["eda"]
    with pytest.raises(ValueError):
        prep.prepare("ratings",MAPPING,prep.visible_rating_capture(MAPPING,evidence,now),now)


def test_wednesday_visible_ui_exact_two_closed_days_not_monday_overlap():
    from copy import deepcopy
    now=datetime(2026,12,30,14,44,tzinfo=c.MOSCOW)
    evidence=visual_digest_fixture(now)
    assert len(evidence["cells"])==28 and len(evidence["network_days"])==2
    assert {x["from_date"] for x in evidence["cells"]}=={"2026-12-28","2026-12-29"}
    p=prep.prepare("digest",MAPPING,prep.visible_digest_capture(MAPPING,evidence,now),now)
    assert p["snapshot"]["from_date"]=="2026-12-28" and p["snapshot"]["through_date"]=="2026-12-29"
    assert len(p["snapshot"]["coverage"])==28
    assert p["snapshot"]["expected_count"]==146 # synthetic 72 + 74, not real counts
    assert cycle.slot(now,"digest")[1]==("2026-12-28","2026-12-29")
    bad=deepcopy(evidence)
    # Even freshly observed Sunday evidence is outside Wednesday's period.
    extra=deepcopy(bad["cells"][0])
    extra.update(from_date="2026-12-27",through_date="2026-12-27")
    bad["cells"].append(extra)
    with pytest.raises(ValueError):
        prep.visible_digest_capture(MAPPING,bad,now)
    bad=deepcopy(evidence)
    bad["network_days"][0].update(from_date="2026-12-27",through_date="2026-12-27")
    with pytest.raises(ValueError):
        prep.visible_digest_capture(MAPPING,bad,now)
    rate_at=now-timedelta(minutes=10)
    ratings=prep.prepare("ratings",MAPPING,prep.visible_rating_capture(MAPPING,visible_rating_fixture(rate_at),rate_at),rate_at)
    assert len(ratings["snapshot"]["rows"])==14
    assert sum("needed_confirmed" in row for row in ratings["snapshot"]["rows"])==6
    assert all("maps" not in row for row in ratings["snapshot"]["rows"])


def test_wednesday_new_one_shot_not_monday_replay(tmp_path):
    p,stamp,grant=fixture(tmp_path,"digest")
    assert cycle.run_card("digest",**p)=="accepted"
    assert cycle.run_card("digest",**p)=="already_attempted"
    stamp[0]+=timedelta(days=2)
    grant[0]=replace(grant[0],not_before=stamp[0]-timedelta(minutes=1),until=stamp[0]+timedelta(minutes=5))
    p["capture"].return_value=sample("digest",stamp[0])
    p["receiver"].return_value=({"accepted":True,"count":28,"replayed":False},200)
    assert cycle.run_card("digest",**p)=="accepted"
    assert cycle.run_card("digest",**p)=="already_attempted"
    assert p["capture"].call_count==p["receiver"].call_count==2
    assert {x.name for x in p["claim_directory"].iterdir()}=={"2026-12-28-digest.claim","2026-12-30-digest.claim"}
