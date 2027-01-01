"""Synthetic receipt shape and image metadata review: no daemon/provider/DB."""
from pathlib import Path
import tempfile
import os
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import review as r
def hold(f):
    try:f()
    except (ValueError,KeyError,TypeError):return
    raise AssertionError("Expected HOLD")
def id(n):return "sha256:"+format(n,"064x")
def main():
    p=dict(format="PORTAL_IMAGE_BUILT_OFF_NOT_STARTED",recipe_revision=r.PORTAL,app_source=r.APP,
           source_receipt_sha256=r.PORTAL_SOURCE_SHA,wheel_review_sha256=r.PORTAL_WHEEL_SHA,base_config_id=r.BASE,
           local_config_id=id(1),tag=r.PORTAL_TAG,compose_sha256="a"*64,
           no_runtime_started=True,no_database_access=True,no_external_calls=True,no_public_ingress=True)
    s=dict(format="SALES_STAGE_OFF_V1",mode="OFF_NO_START",build=r.SALES,current_profile=r.PROFILE,
           historical_scope_contract=r.ARCHIVE,mobile_ui=r.CURRENT,legacy_fixture=r.LEGACY,base=r.BASE,wheel_sha256=r.SALES_WHEEL_SHA,
           source_pack_sha256="b"*64,profile_pack_sha256="c"*64,
           images={k:dict(tag="wokker-sales-stage-off/"+k+":"+r.SALES,id=id(i+2),bytes=12345) for i,k in enumerate(("current","archive"))})
    m=dict(status="THREE_READ_IMAGES_STAGED_OFF",source_sha256=r.MODULE_SHA,wheel_sha256=r.MODULE_WHEELS,auth_revision=r.MODULE_AUTH,
           images={k:id(i+4) for i,k in enumerate(("deps","control","tabell","orders"))},project_containers=0,database_access=False,ingress=False,rights_changed=False,project_started=False)
    files=[dict(path=x,sha256="e"*64,bytes=1) for x in sorted(r.NOTIFICATION_FILES)]
    manifest=dict(components=[dict(name="fixture",sources=[dict(pr=940,commit=r.NOTIFICATIONS,files=files),
        dict(pr=1,commit="f"*40,files=[dict(path="fixture"+str(i),sha256="b"*64,bytes=1) for i in range(48)])])])
    rows=[dict(component=c["name"],pr=s["pr"],commit=s["commit"],**f) for c in manifest["components"] for s in c["sources"] for f in s["files"]]
    source=dict(version="WOKKER_SOURCE_ONLY_OFF",plan_sha256="a"*64,manifest_sha256=r.MANIFEST_SHA,operator_sha256=r.OPERATOR_SHA,copied=rows,
           prior_image_presence_not_receipt={},docker_unchanged=True,actual_container_started=False,actual_db_connected=False,business_provider_calls=False,activation="HOLD")
    n=dict(format="NOTIFICATIONS_IMAGE_BUILT_OFF_NOT_STARTED",tag=r.NOTIFICATION_TAG,local_config_id=id(8),app_source=r.APP,overlay_source=r.NOTIFICATIONS,
           portal_receipt_sha256="d"*64,portal_local_config_id=p["local_config_id"],files_sha256={x["path"]:x["sha256"] for x in files},
           no_runtime_started=True,no_database_access=True,no_external_calls=True,no_public_ingress=True)
    assert r.source_receipt(source,manifest)==rows
    r.portal_receipt(p);r.sales_receipt(s);r.modules_receipt(m);r.notification_receipt(n,p,"d"*64,rows)
    hold(lambda:r.source_receipt(dict(source,activation="ON"),manifest));hold(lambda:r.portal_receipt(dict(p,no_runtime_started=False)))
    hold(lambda:r.sales_receipt(dict(s,build="1"*40)));hold(lambda:r.modules_receipt(dict(m,project_containers=1)))
    hold(lambda:r.notification_receipt(dict(n,portal_receipt_sha256="0"*64),p,"d"*64,rows))
    hold(lambda:r.notification_receipt(dict(n,files_sha256={}),p,"d"*64,rows))
    specs=r.image_specs(p,s,m,n);assert len(specs)==8
    for tag,spec in specs.items():
        iid,user,entry,cmd,labels=spec
        c=dict(User=user,Entrypoint=entry,Cmd=cmd,Labels=labels,Env=["WOKKER_VENDOR_WORKER_MODE=off","WOKKER_VENDOR_PERIODIC_AUTO_PREPARE=0",
            "WOKKER_REVIEW_ALERT_WORKER_MODE=off","WOKKER_VENDOR_REVIEW_WORKER=0","WOKKER_RATINGS_SCHEDULE_WORKER_MODE=off",
            "WOKKER_YANDEX_RATINGS_WORKER=0","WOKKER_STOPLIST_WORKER_MODE=off"],ExposedPorts=None,Volumes=None)
        row=dict(Id=iid,RepoTags=[tag],Os="linux",Architecture="amd64",Config=c)
        r.image_check(tag,spec,row)
        hold(lambda:r.image_check(tag,spec,dict(row,Id=id(20))))
        hold(lambda:r.image_check(tag,spec,dict(row,Config=dict(c,ExposedPorts={"443/tcp":{}}))))
        if user is not None:hold(lambda:r.image_check(tag,spec,dict(row,Config=dict(c,Entrypoint=["python","app.py"]))))
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/"receipt.json";p.write_bytes(r.enc(source));p.chmod(0o600);pin=r.sha(p.read_bytes())
        assert r.record(p,pin)==source
        p.write_bytes(b"tamper");hold(lambda:r.record(p,pin))
    assert len(r.ROUTES)==9 and set(r.PEERS)=={"control","tabell","orders","sales_current_HOLD"}
    print("GATEWAY_RECEIPT_PIN_SHAPE_AND_OFF_IMAGE_METADATA_NEGATIVES_OK")
if __name__=="__main__":main()
