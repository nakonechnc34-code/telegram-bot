"""PG17 exact directory-key profile on the existing OFF kernel and reader."""
from datetime import datetime,timezone,timedelta
from uuid import uuid4

import psycopg2
import pytest

from tests.test_modular_sales_kernel_pg17 import (isolated,admin,writer,reader,query,
    point_rows,MAPPING,SCHEMA,run_process)
from utils.modular_iiko_kernel import Kernel as Ingest,Scope as SourceScope,Observation,valid_restaurant_key
from utils.modular_sales_kernel import Kernel,Scope,CLOCK


def test_exact_cyrillic_and_ascii_directory_keys_no_aliasing(isolated):
    anchor,_=isolated
    # Fictional lookalikes, NOT a real directory key or restaurant.
    keys=["fixture-Ю1","fixture-Ё2","fixture-A7","fixture-А7","fixture-а7"]
    src=[SourceScope(anchor.account,anchor.revision,k,format(i+10,"064x")) for i,k in enumerate(keys)]
    scopes=[Scope(s.account,s.revision,s.restaurant,s.mapping) for s in src]
    bad=["","fixture "+"А","fixture-А\u0301","fixture-А\u200b","fixture/А","fixture.Я",
         "fixture-Α","fixture-🧪","x"*101]
    assert all(valid_restaurant_key(k) for k in keys)
    assert all(not valid_restaurant_key(k) for k in bad)
    for k in bad:
        with pytest.raises(psycopg2.errors.CheckViolation):
            query(admin,"INSERT INTO "+SCHEMA+"plan(account,revision,restaurant,mapping,active) VALUES(%s,%s,%s,%s,true)",
                 (str(anchor.account),str(anchor.revision),k,"f"*64))
    assert query(admin,"""SELECT count(*)=3 AND bool_and(a.attcollation='pg_catalog."C"'::regcollation::oid)
       FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_iiko_kernel_lab' AND c.relname IN ('plan','snapshot','publication')
       AND a.attname='restaurant'""")==[(True,)]
    for s in src:
        query(admin,"INSERT INTO "+SCHEMA+"plan(account,revision,restaurant,mapping,active) VALUES(%s,%s,%s,%s,true)",
            (str(s.account),str(s.revision),s.restaurant,s.mapping))
    ingest=Ingest(writer,enabled=True,fixture_only=True)
    calls=[]
    def observe(s,days,amount):
        calls.append(s.restaurant)
        return Observation(s,datetime.now(timezone.utc),True,{day:point_rows(amount) for day in days})
    for i,s in enumerate(src):
        # Disposable fixture only, no real provider or existing timing changes.
        query(admin,"UPDATE "+SCHEMA+"account SET not_before='-infinity'")
        query(admin,"UPDATE "+SCHEMA+"plan SET next_due='-infinity'")
        assert ingest.run(s,lambda active,days,i=i:observe(active,days,str(100+i*10)))=="published"
    today=query(admin,"SELECT (clock_timestamp() AT TIME ZONE 'Europe/Moscow')::date")[0][0]
    days=[today-timedelta(days=1),today]
    # Fresh independent Sales OS process, two Cyrillic lookalikes and Latin
    # exact key are distinct; no directory guess, alias, or case-fold.
    all_data=run_process(scopes,keys,keys,days)
    for day in all_data["days"]:
        actual={p["restaurant"]:p["live"]["turnover"] for p in day["restaurants"]}
        assert actual=={k:format(120+i*10,".2f") for i,k in enumerate(keys)}
    for i,s in enumerate(scopes):
        data=run_process(scopes,[s.restaurant],[s.restaurant],days)["days"][0]
        assert data["live"]["turnover"]==format(120+i*10,".2f")
    def no_db():raise AssertionError("authorization must fail before DB")
    with pytest.raises(ValueError):
        Kernel(no_db,scopes=scopes,channel_mapping=MAPPING,enabled=True,fixture_only=True).read(
             [keys[3]],[keys[2]],days)
    with pytest.raises(ValueError):
        Kernel(no_db,scopes=scopes,channel_mapping=MAPPING,enabled=True,fixture_only=True).read(
             [keys[4]],[keys[3]],days)
    wrong=Scope(src[3].account,src[3].revision,keys[3],src[2].mapping)
    assert run_process([wrong],[keys[3]],[keys[3]],days)["days"][0]["state"]=="incomplete"
    # DB rejects role writes; current view distinguishes exact same-key
    # freshness; stale values cannot be promoted merely by key matches.
    query(admin,"UPDATE "+SCHEMA+"plan SET state='failed' WHERE restaurant=%s",(keys[3],))
    output=run_process(scopes,[keys[3]],[keys[3]],days)["days"][0]
    assert output["state"]=="stale" and output["live"] is None and output["last_good"]["turnover"]=="150.00"
    with pytest.raises(psycopg2.errors.InsufficientPrivilege):
        query(reader,"UPDATE "+SCHEMA+"plan SET restaurant=restaurant")
    assert calls==keys
    print("DIRECTORY_KEY_EXACT_UNICODE_PG17_OK_NO_ALIAS_NO_PROVIDER_READ",flush=True)
