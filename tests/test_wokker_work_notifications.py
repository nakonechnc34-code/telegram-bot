from routes import wokker_work_notifications as work
from utils.wokker_notification_contract import Event, Kind, restaurant_ref


class Fixture:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.checked = []
    def execute(self, sql, vals):
        self.checked.append(vals)
    def fetchone(self):
        return next(self.responses)
    def fetchall(self):
        return next(self.responses)


def test_exact_restaurant_and_domain_state_for_schedule_and_orders(monkeypatch):
    monkeypatch.setenv("WOKKER_WORK_PUSH_LOGINS","fixture01")
    monkeypatch.setenv("WOKKER_NOTIFICATION_OUTBOX_SCHEDULE","1")
    monkeypatch.setenv("WOKKER_NOTIFICATION_OUTBOX_ORDERS","1")
    monkeypatch.setenv("WOKKER_SCHEDULE_PUBLICATION_START","2026-12-19")
    monkeypatch.setattr(work,"home_access",lambda _account: {"directory":True})
    account={"login":"fixture01","user_id":21,"position":"Повар горячего цеха","restaurant_key":"point-a"}
    schedule=Event(Kind.SCHEDULE_PUBLISHED,f"pub:{restaurant_ref('point-a')}:2026-12-20:2","point-a")
    assert work.authorize(Fixture([{"revision":2}]),schedule,account)
    assert not work.authorize(Fixture([{"revision":3}]),schedule,account)
    assert not work.authorize(Fixture([]),schedule,dict(account,restaurant_key="point-b"))
    assert not work.authorize(Fixture([]),schedule,dict(account,position="Тайный гость"))
    shift_manager=dict(account,position="Управляющий сменой")
    assert work.authorize(Fixture([{"revision":2},[shift_manager|{"is_super_admin":False}]]),schedule,shift_manager)
    assert not work.authorize(Fixture([{"revision":2},[shift_manager|{"is_super_admin":False},shift_manager|{"is_super_admin":False,"user_id":22}]]),schedule,shift_manager)
    order=Event(Kind.ORDER_SUBMITTED,f"order:28:{restaurant_ref('point-a')}","point-a")
    territory=dict(account,position="Территориальный управляющий")
    good=Fixture([{"exists":1}])
    assert work.authorize(good,order,territory)
    assert good.checked==[(28,"point-a",21)]
    assert not work.authorize(Fixture([None]),order,territory)
    assert not work.authorize(Fixture([]),order,dict(territory,is_super_admin=True))


def test_fixture_rechecks_current_event_after_claim_before_transmitting(monkeypatch):
    monkeypatch.setenv("WOKKER_WORK_PUSH_LOGINS","fixture01")
    sent=[]
    data=[("session-a",21,1,"token-a"),("session-b",22,2,"token-b")]
    def sender(token,hint):
        sent.append((token,hint))
    lookup=lambda session,uid,event_id: "orders" if (session,uid,event_id)==("session-a",21,1) else None
    assert work.dispatch_fixture(sender,batch=lambda:data,lookup=lookup)==0 and sent==[]
    monkeypatch.setenv("WOKKER_WORK_PUSH_ENABLED","1")
    assert work.dispatch_fixture(sender,batch=lambda:data,lookup=lookup)==1
    assert sent==[("token-a",{"kind":"work_event"})]


def test_current_news_scope_and_hr_only_open_medbook(monkeypatch):
    from routes import medbooks
    monkeypatch.setenv("WOKKER_WORK_PUSH_LOGINS","fixture01")
    monkeypatch.setenv("WOKKER_NOTIFICATION_OUTBOX_NEWS","1")
    monkeypatch.setenv("WOKKER_NOTIFICATION_OUTBOX_MEDBOOKS","1")
    monkeypatch.setattr(work,"home_access",lambda _account: {"news":True})
    monkeypatch.setattr(work,"medbook_capability",lambda user: "network_read")
    monkeypatch.setattr(work,"_sync_user_has_perm",lambda user, action: user.get("grant",False))
    monkeypatch.setattr(medbooks,"_read_medbook_refs",lambda cur: ([],[],[]))
    monkeypatch.setattr(medbooks,"medbook_issue_reasons",lambda book,*_: book["reasons"])
    account={"login":"fixture01","user_id":21,"position":"HR","restaurant_key":"point-a","grant":True}
    news=Event(Kind.NEWS_PUBLISHED,"news:51","point-a")
    f=Fixture([{"found":1}])
    assert work.authorize(f,news,account) and f.checked==[(51,"point-a","point-a")]
    assert not work.authorize(Fixture([None]),news,account)
    assert not work.authorize(Fixture([{"found":1}]),news,dict(account,restaurant_key="point-b"))
    overdue=Event(Kind.MEDBOOK_EXPIRED,"episode:"+ "c"*64 +":1")
    assert not work.authorize(Fixture([]),overdue,dict(account,is_super_admin=True))
    assert not work.authorize(Fixture([]),overdue,dict(account,grant=False))
    person={"position":"Повар","medbook":{"reasons":["expired"]},"citizenship_id":None}
    assert work.authorize(Fixture([person]),overdue,account)
    assert not work.authorize(Fixture([dict(person,medbook={"reasons":["invalid_date"]})]),overdue,account)
    assert not work.authorize(Fixture([dict(person,position="Тайный гость")]),overdue,account)


def test_schedule_projection_only_current_staff_members_own_saved_shift():
    event=Event(Kind.SCHEDULE_PUBLISHED,f"pub:{restaurant_ref('point-a')}:2026-12-20:2","point-a")
    fake=Fixture([[{"start":480,"end":900},{"start":-1,"end":880}]])
    notice=work._projection(fake,event,21,"123")
    assert notice == {"target":"personal_schedule","notice":"123","day":"2026-12-20","shifts":[[480,900]]}
    assert fake.checked[0][-1]==21
