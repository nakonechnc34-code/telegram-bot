"""Synthetic rendered browser fixtures: no network or production data."""
import json,re,unittest,os
from datetime import datetime,timezone,timedelta
from utils.vendor_visible_robot import LocalRobot,RobotError,visible_read,pack_observation,read_pending_comment,_scope
from utils.yandex_ui_poll import vendor_all_order_window
from utils import yandex_collector_contract as c

NOW=datetime(2026,12,24,11,tzinfo=timezone.utc)
MAPPING={"point_a":"Адрес А, Российская Федерация","point_b":"Адрес Б, Российская Федерация"}
KEY=b"x"*32
URL="https://vendor.yandex.ru/feedback/places?from=2026-12-23&period=day&service=all&to=2026-12-24"

def card(order,address,rating,comment=None):
    stars="".join('<span class="_star_xVuUm'+(' _defaultStar_YAlYa' if i>=rating else '')+'"><svg><path d="M11.9999 16L6.12209 1" /></svg></span>' for i in range(5))
    text='<div class="_gap-s__ui_174_eard_dSQ-"><span class="_body2__ui_174_eard_9i4Y"><span>'+comment+'</span></span></div>' if comment else ''
    return '<div><div class="_cardContent_NOLDK"><div class="_gap-l__ui_174_eard_T--A"><div><div><a href="#" class="_orderLinkLabel_edelo"><h6>Заказ № '+order+'</h6></a><span>Воккер・'+address+'</span>'+stars+'</div>'+text+'</div><div>Ответить</div></div></div></div>'

def fixture(incomplete=False,wrong_point=False):
    a,b=MAPPING.values()
    cards=card("261224-1000001",a,5,"Понравился вок")+card("261224-1000002",b,2)
    extra=card("261223-1000003",a,4)
    scope='<div class="_item__ui_fixture">Выбрать все доступные 3 ресторанов<label><input type="checkbox"></label></div>'
    for addr,checked in [(a,True),(b,not wrong_point),("Закрытая точка",wrong_point)]:
        scope+=f'<div class="_item__ui_fixture">Воккер {addr}<label><input type="checkbox" {"checked" if checked else ""}></label></div>'
    return """<html><style>svg{width:24px;height:24px}._star_xVuUm path{fill:rgba(0,0,0,.87)} ._defaultStar_YAlYa path{fill:rgb(227,232,234)}</style>
    <a href="#">На рестораны</a><button onclick="document.querySelector('#scope').hidden=false">+1</button>
    <div id="scope" hidden>"""+scope+"""<div>Выбрано ресторанов 2 / 3</div><button onclick="document.querySelector('#scope').hidden=true">Применить</button></div>"""+ "".join('<div role="combobox">'+x+'</div>' for x in ["За день","Все сервисы","Все оценки","Все комментарии","Все статусы"])+ """<h6>Всего 3 отзыва на рестораны</h6><section><h6>Сегодня</h6><div>"""+cards+"""</div></section><section><h6>Вчера</h6><div id="extra"></div></section>"""+("" if incomplete else '<button id="more" onclick="document.querySelector(\'#extra\').innerHTML=decodeURIComponent(escape(atob(this.dataset.fragment)));this.remove()" data-fragment="'+__import__('base64').b64encode(extra.encode()).decode()+'">Посмотреть ещё</button>')+"</html>"

class DataTests(unittest.TestCase):
    def observation(self,raw,now=NOW):
        hi=now.astimezone(c.MOSCOW).date()
        return pack_observation(MAPPING,raw,len(raw),now,hi-timedelta(days=1),hi)
    def row(self,n,r=2):
        return {"order":f"Заказ № 261224-{n:07d}","address":MAPPING["point_a"],"day":"Сегодня","rating":r}
    def test_baseline_and_reappear(self):
        r=LocalRobot(MAPPING,KEY)
        for i,(rows,want) in enumerate([([self.row(1)],0),([],0),([self.row(1)],0),([self.row(1),self.row(2,5)],1)]):
            now=NOW+timedelta(minutes=5*i)
            result=r.accept(self.observation(rows,now),now)
            self.assertEqual(result["new_order_observations"],want)
            self.assertFalse(result["feedback_id_verified"]);self.assertFalse(result["telegram_sent"])
    def test_duplicate_rejected(self):
        with self.assertRaises(ValueError):
            vendor_all_order_window(MAPPING,self.observation([self.row(1),self.row(1)]),NOW,KEY)

@unittest.skipUnless(os.getenv('WOKKER_VENDOR_BROWSER_FIXTURE')=='1', 'dedicated browser fixture only')
class BrowserTests(unittest.TestCase):
    def setUp(self):
        from playwright.sync_api import sync_playwright
        self.pw=sync_playwright().start()
        self.addCleanup(self.pw.stop)
        executable=os.getenv('WOKKER_FIXTURE_CHROMIUM')
        self.browser=self.pw.chromium.launch(headless=True,**({'executable_path':executable} if executable else {}))
        self.addCleanup(self.browser.close)
        self.page=self.browser.new_page()
        self.page.route("**/*",lambda route:route.fulfill(status=200,content_type="text/html; charset=utf-8",body=self.html) if route.request.url==URL else route.abort())
    def read(self,html):
        self.html=html
        self.page.goto(URL)
        return visible_read(self.page,MAPPING,lambda:NOW)
    def test_full_visible_list(self):
        result=self.read(fixture())
        self.assertEqual(result["visible_total"],3)
        self.assertEqual(sorted(r["rating"] for r in result["rows"]),[2,4,5])
        self.assertEqual({r["restaurant_key"] for r in result["rows"]},set(MAPPING))
    def test_periodic_comment_state_exact_visible_leaf(self):
        from scripts.vendor_periodic_reader import comment_state
        result=self.read(fixture())
        rows={r["visible_order_number"]:r for r in result["rows"]}
        self.assertEqual(comment_state(self.page,MAPPING,result,rows["261224-1000001"]),"visible")
        self.assertEqual(comment_state(self.page,MAPPING,result,rows["261224-1000002"]),"absent")
        changed=self.read(fixture().replace("_body2__ui_174_eard_9i4Y","unknownBody"))
        with self.assertRaises(Exception):comment_state(self.page,MAPPING,changed,rows["261224-1000001"])
    def test_observation_changed_phase_is_precise_even_if_dom_later_restores(self):
        from scripts.vendor_periodic_reader import Chrome,rendered_comment,stop_detail
        from utils import vendor_periodic_stage as stage,vendor_visible_robot as ui
        from unittest.mock import patch
        snap=self.read(fixture())
        browser=Chrome(None);browser.ctx=self.page.context;browser.page=self.page;browser.clock=lambda:NOW
        row=next(x for x in snap["rows"] if x["rating"]==5)
        star=self.page.locator("._cardContent_NOLDK").first.locator("._star_xVuUm").last
        star.evaluate("e=>e.classList.add('_defaultStar_YAlYa')")
        with self.assertRaises(stage.ObservationChanged) as pre:
            rendered_comment(self.page,MAPPING,snap,row,lambda:NOW)
        self.assertEqual(stop_detail(pre.exception),"comment_pre_read_changed")
        with self.assertRaises(stage.ObservationChanged) as final:
            browser.verify_snapshot(MAPPING,snap,lambda:NOW,lambda:True)
        self.assertEqual(stop_detail(final.exception),"final_rendered_set_changed")
        self.assertEqual(str(final.exception),"observation_changed")
        # A persistent altered card is rejected on every explicit test read.
        with self.assertRaises(stage.ObservationChanged):
            browser.verify_snapshot(MAPPING,snap,lambda:NOW,lambda:True)
        star.evaluate("e=>e.classList.remove('_defaultStar_YAlYa')")
        browser.verify_snapshot(MAPPING,snap,lambda:NOW,lambda:True)
        # Alter the actual rendered star immediately after the actual comment
        # DOM evaluation, to exercise the post-read guard rather than pre-read.
        original_one=ui._one
        class AfterComment:
            def __init__(self,locator):self.locator=locator
            def evaluate_all(self,*a,**kw):return self.locator.evaluate_all(*a,**kw)
            def evaluate(self,*a,**kw):
                result=self.locator.evaluate(*a,**kw)
                star.evaluate("e=>e.classList.add('_defaultStar_YAlYa')")
                return result
        def exact_one(locator,code):
            result=original_one(locator,code)
            return AfterComment(result) if code=="pending_card_unavailable" else result
        with patch.object(ui,"_one",exact_one):
            with self.assertRaises(stage.ObservationChanged) as post:
                rendered_comment(self.page,MAPPING,snap,row,lambda:NOW)
        self.assertEqual(stop_detail(post.exception),"comment_post_read_changed")
        self.assertEqual(str(post.exception),"observation_changed")
        self.assertNotIn(row["visible_order_number"],str(post.exception))

    def test_targeted_comment_and_explicit_empty(self):
        result=self.read(fixture())
        def candidate(key,order,rating):
            return {"state":"ready","observation_id":"a"*64,"restaurant_key":key,"order_number":order,
                "rating":rating,"observed_at":result["observed_at"]}
        a=candidate("point_a","261224-1000001",5)
        b=candidate("point_b","261224-1000002",2)
        self.assertEqual(read_pending_comment(self.page,MAPPING,result,a)["comment"],"Понравился вок")
        self.assertIsNone(read_pending_comment(self.page,MAPPING,result,b)["comment"])
        changed=self.read(fixture().replace("_body2__ui_174_eard_9i4Y","unknownBody"))
        with self.assertRaises(RobotError):read_pending_comment(self.page,MAPPING,changed,a)
    def test_supervised_scope_exact_chip_with_unrelated_chip_and_duplicate(self):
        mapping={f"point_{i}":f"Адрес {i}" for i in range(14)}
        selector="".join(f'<div class="_item__ui_fixture">Воккер {address}<input type="checkbox" checked></div>'
                         for address in mapping.values())
        selector+='<div class="_item__ui_fixture">Воккер Закрытый адрес<input type="checkbox"></div>'
        exact='<button onclick="document.querySelector(\'#scope\').hidden=false">+13</button>'
        other='<button onclick="document.querySelector(\'#wrong\').hidden=false">+3</button><div id="wrong" hidden>Wrong</div>'
        modal='<div id="scope" hidden>'+selector+'<div>Выбрано ресторанов 14 / 15</div><button onclick="document.querySelector(\'#scope\').hidden=true">Применить</button></div>'
        self.page.set_content(exact+other+modal)
        reports=[]
        _scope(self.page,mapping,reports.append)
        self.assertEqual(len(reports),1)
        self.assertTrue(reports[0]["verified"])
        self.assertEqual(reports[0]["selected"],14)
        self.assertFalse(self.page.locator("#wrong").is_visible())
        self.page.set_content(exact+exact+other+modal)
        reports.clear()
        with self.assertRaisesRegex(RobotError,"point_chip_unverified"):_scope(self.page,mapping,reports.append)
        self.assertEqual(reports,[])
        self.assertFalse(self.page.locator("#scope").is_visible())

    def test_supervised_scope_waits_for_delayed_count_rows_and_close(self):
        mapping={f"point_{i}":f"Адрес {i}" for i in range(14)}
        selector='<div class="_item__ui_fixture">Выбрать все доступные 15 ресторанов<input type="checkbox"></div>'
        selector+="".join(f'<div class="_item__ui_fixture">Воккер {address}<input type="checkbox" checked></div>'
                          for address in mapping.values())
        selector+='<div class="_item__ui_fixture">Воккер Закрытый адрес<input type="checkbox"></div>'
        html="""<button onclick="setTimeout(()=>{document.querySelector('#scope').hidden=false;setTimeout(()=>document.querySelector('#rows').hidden=false,350)},350)">+13</button>
        <button>+3</button><div id="scope" hidden>
        <div>Выбрано ресторанов 14 / 15</div><div id="rows" hidden>"""+selector+"""</div>
        <button onclick="setTimeout(()=>document.querySelector('#scope').hidden=true,350)">Применить</button></div>"""
        self.page.set_content(html)
        reports=[]
        _scope(self.page,mapping,reports.append)
        self.assertEqual(len(reports),1)
        self.assertTrue(reports[0]["verified"])
        self.assertEqual(reports[0]["selected"],14)
        self.assertEqual(reports[0]["available"],15)
        self.assertEqual(reports[0]["rendered_selector_rows"],15)
        self.assertFalse(self.page.locator("#scope").is_visible())
        self.page.locator("#scope").evaluate("e => {e.hidden=false;}")
        self.assertEqual(self.page.locator('input[type="checkbox"]:checked').count(),14)

    def test_supervised_scope_split_visible_count_matches_real_modal(self):
        mapping={f"point_{i}":f"Адрес {i}" for i in range(14)}
        selector='<div class="_item__ui_fixture">Выбрать все доступные 15 ресторанов<input type="checkbox"></div>'
        selector+="".join(f'<div class="_item__ui_fixture">Воккер {address}<input type="checkbox" checked></div>'
                          for address in mapping.values())
        selector+='<div class="_item__ui_fixture">Воккер Закрытый адрес<input type="checkbox"></div>'
        html="""<button onclick="document.querySelector('#scope').hidden=false">+13</button><button>+3</button>
        <div id="scope" hidden><div id="label"><span>Выбрано ресторанов</span><span style="display:block">14 / 15</span></div>"""+selector+"""
        <button onclick="document.querySelector('#scope').hidden=true">Применить</button></div>"""
        self.page.set_content(html)
        self.page.get_by_text("+13",exact=True).click()
        exact=self.page.get_by_text(re.compile(r"^Выбрано ресторанов\s+\d+\s*/\s*\d+$"))
        loose=self.page.get_by_text(re.compile(r"Выбрано\s+ресторанов"))
        self.assertEqual(exact.count(),0)
        self.assertEqual(loose.count(),1)
        self.assertEqual(" ".join(self.page.locator("#label").inner_text().split()),"Выбрано ресторанов 14 / 15")
        self.page.locator("#scope").evaluate("e => {e.hidden=true;}")
        reports=[]
        _scope(self.page,mapping,reports.append)
        self.assertEqual(len(reports),1)
        self.assertTrue(reports[0]["verified"])
        self.assertEqual(reports[0]["selected"],14)
        self.assertEqual(reports[0]["available"],15)
        self.assertFalse(self.page.locator("#scope").is_visible())

    def test_periodic_visible_total_increase_defers_one_regular_cycle(self):
        # The real rendered reader, comment scan and final snapshot guard all
        # run on synthetic HTML. Only the fixture page changes after capture.
        from scripts import vendor_periodic_reader as reader,vendor_periodic_listener as listener
        from utils import vendor_periodic_stage as stage,vendor_reverse_snapshot as wire
        from utils import vendor_order_alert_proof as proof,vendor_partial_order_proof as partial
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        from hashlib import sha256
        from uuid import uuid4
        from pathlib import Path
        def html_with(n):
            doc=fixture().replace("Всего 3 отзыва","Всего "+str(n)+" отзыва")
            if n==5:doc=doc.replace("5 отзыва","5 отзывов")
            extra="".join(card(f"261224-100000{i}",MAPPING["point_a"],2,"Тест") for i in range(4,n+1))
            return doc.replace("</div></section><section><h6>Вчера",extra+"</div></section><section><h6>Вчера")
        stamps=[];seconds=0;nav_reads=0;before={}
        def now():return NOW+timedelta(seconds=seconds)
        pins=tuple(str(uuid4()) for _ in range(3));epoch=str(uuid4())
        cfg=lambda stamp:(MAPPING,(pins,NOW+timedelta(hours=1),True,b"x"*32))
        alert=lambda base,stamp:(epoch,NOW,NOW+timedelta(hours=1),b"a"*32)
        owner=self
        class Rendered(reader.Chrome):
            def read(self,mapping,clock,authorize):
                nonlocal nav_reads
                nav_reads+=1;stamps.append(clock())
                owner.html=html_with(2+nav_reads)
                return super().read(mapping,clock,authorize)
            def verify_snapshot(self,mapping,snapshot,clock,authorize):
                if nav_reads==2:
                    self.page.get_by_role("heading",name=re.compile("^Всего ")).evaluate(
                        "e => e.textContent='Всего 5 отзывов на рестораны'")
                return super().verify_snapshot(mapping,snapshot,clock,authorize)
        app=Rendered(None);app.page=self.page;app.ctx=self.page.context
        with TemporaryDirectory() as tmp,patch.dict(os.environ,{partial.FLAG:"1"}):
            source=Path(tmp)/"s";receipt=Path(tmp)/"r";source.mkdir();receipt.mkdir()
            fd=os.open(source,os.O_RDONLY|os.O_DIRECTORY);rf=os.open(receipt,os.O_RDONLY|os.O_DIRECTORY)
            self.addCleanup(os.close,fd);self.addCleanup(os.close,rf)
            files=("latest.json",partial.LEDGER,proof.FILE)
            def sleep(delay):
                nonlocal seconds
                if nav_reads==1 and not before:
                    before.update({name:(source/name).read_bytes() for name in files})
                if nav_reads==2:
                    self.assertEqual({name:(source/name).read_bytes() for name in files},before)
                    self.assertEqual(wire.decode((source/"health.json").read_bytes())["state"],"checking")
                    slot=listener.Slot(fd,rf,os.geteuid(),os.getegid(),cfg,now,alert)
                    self.assertEqual(slot.health()["state"],"checking")
                    with self.assertRaises(stage.Stop):slot.get()
                seconds+=delay
            result=reader.run_cycles(app,fd,os.geteuid(),os.getegid(),cfg,now,lambda:seconds,sleep,
                                     max_cycles=3,read_alert_config=alert)
            self.assertEqual(result,0)
            self.assertEqual(stamps,[NOW,NOW+timedelta(minutes=5),NOW+timedelta(minutes=10)])
            raw=(source/"latest.json").read_bytes();snapshot=wire.parse(raw,pins).observation
            self.assertEqual(snapshot["visible_total"],5)
            parsed=partial.parse((source/proof.FILE).read_bytes(),snapshot,raw,epoch,now(),NOW)
            self.assertEqual(len(parsed),2)
            self.assertEqual({row["first_seen"] for row in parsed.values()},{stamps[-1].isoformat()})

    def test_total_increase_is_typed_but_drop_layout_and_refusal_are_not(self):
        from utils import vendor_visible_robot as ui
        from scripts.vendor_periodic_reader import Chrome
        from utils import vendor_periodic_stage as stage
        snap=self.read(fixture())
        browser=Chrome(None);browser.ctx=self.page.context;browser.page=self.page;browser.clock=lambda:NOW
        heading=self.page.get_by_role("heading",name=re.compile("^Всего "))
        heading.evaluate("e => e.textContent='Всего 4 отзыва на рестораны'")
        with self.assertRaises(ui.VisibleTotalIncreased):
            browser.verify_snapshot(MAPPING,snap,lambda:NOW,lambda:True)
        browser.confirm_transient(lambda:NOW,lambda:True)
        heading.evaluate("e => e.textContent='Всего 2 отзыва на рестораны'")
        with self.assertRaises(RobotError) as drop:
            browser.verify_snapshot(MAPPING,snap,lambda:NOW,lambda:True)
        self.assertNotIsInstance(drop.exception,ui.VisibleTotalIncreased)
        heading.evaluate("e => e.textContent='Всего 3 отзыва на рестораны'")
        self.page.locator('a._orderLinkLabel_edelo').first.evaluate("e => e.remove()")
        with self.assertRaises(stage.Stop) as layout:
            browser.verify_snapshot(MAPPING,snap,lambda:NOW,lambda:True)
        self.assertEqual(str(layout.exception),"source_incomplete")
        self.page.locator("body").evaluate("e => e.insertAdjacentHTML('beforeend','<div>Доступ ограничен</div>')")
        with self.assertRaisesRegex(RobotError,"access_or_activity_blocked"):
            browser.confirm_transient(lambda:NOW,lambda:True)
        with self.assertRaisesRegex(stage.Stop,"permission_changed"):
            browser.confirm_transient(lambda:NOW,lambda:False)

    def test_passive_stability_captures_grown_complete_list_without_refresh(self):
        # The synthetic provider changes its visible list in-place after the
        # exact restaurant selector was applied. No extra navigation or
        # selector click may be used to settle the count.
        import base64
        extra=base64.b64encode(card("261224-1000004",MAPPING["point_b"],3).encode()).decode()
        old="document.querySelector('#scope').hidden=true"
        update=("document.querySelector('#scope').hidden=true;window.applyCalls=(window.applyCalls||0)+1;"
                "setTimeout(()=>{document.querySelector('h6').textContent='Всего 4 отзыва на рестораны';"
                "document.querySelector('section div').insertAdjacentHTML('beforeend',decodeURIComponent(escape(atob('"+extra+"'))));"
                "window.grew=true},700)")
        self.html=fixture().replace(old,update)
        requests=[]
        self.page.on("request",lambda req:requests.append(req.url))
        self.page.goto(URL)
        self.assertEqual(self.page.get_by_role("heading",name=re.compile("^Всего ")).inner_text(),"Всего 3 отзыва на рестораны")
        result=visible_read(self.page,MAPPING,lambda:NOW,settle=True)
        self.assertTrue(self.page.evaluate("window.grew===true"))
        self.assertEqual(self.page.evaluate("window.applyCalls"),1)
        self.assertEqual(result["visible_total"],4)
        self.assertEqual(len(result["rows"]),4)
        self.assertEqual(requests.count(URL),1)
        self.assertFalse(any(url!=URL and not url.endswith("/favicon.ico") for url in requests))

    def test_passive_stability_does_not_defer_drop_or_provider_refusal(self):
        from utils import vendor_visible_robot as ui
        old="document.querySelector('#scope').hidden=true"
        for update,reason in (
            ("document.querySelector('h6').textContent='Всего 2 отзыва на рестораны'","list_changed_during_read"),
            ("document.querySelector('body').insertAdjacentHTML('beforeend','<div>Доступ ограничен</div>')","access_or_activity_blocked"),
        ):
            self.html=fixture().replace(old,old+";setTimeout(()=>{"+update+"},700)")
            self.page.goto(URL)
            with self.assertRaisesRegex(RobotError,reason) as caught:
                visible_read(self.page,MAPPING,lambda:NOW,settle=True)
            self.assertNotIsInstance(caught.exception,ui.VisibleTotalIncreased)

    def test_passive_unstable_growth_is_typed_but_never_returns_partial_data(self):
        from utils import vendor_visible_robot as ui
        self.read(fixture())
        # No stable interval: visible total increases every 600ms.
        # Cards remain incomplete; this is only an explicit deferral.
        self.page.evaluate("""() => {let n=3;window.t=setInterval(()=>{n++;
          document.querySelector('h6').textContent='Всего '+n+' отзывов на рестораны'},600)}""")
        try:
            with self.assertRaises(ui.VisibleTotalIncreased):
                ui.passive_stable_total(self.page,lambda:NOW)
        finally:self.page.evaluate("clearInterval(window.t)")

    def test_partial_and_changed_scope(self):
        for html in (fixture(incomplete=True),fixture(wrong_point=True),fixture().replace("_defaultStar_YAlYa","unknownStar")):
            with self.assertRaises(RobotError):self.read(html)

if __name__=="__main__":unittest.main()
