"""Read visible Vendor restaurant feedback; diagnostic only.

Observed UI layout 24 Dec 2026: 14/15 selected; rolling day; 73/73 cards.
No hidden endpoints, cookies, credentials, guest text, Telegram or production.
"""
from collections import Counter
from datetime import timedelta
import re
from urllib.parse import parse_qs,urlsplit
from . import yandex_collector_contract as c
from .yandex_ui_poll import VendorOrderComparison, vendor_all_order_window

ORDER = re.compile(r"^Заказ\s*№\s*([0-9]{6}-[0-9]{7})$")
TOTAL = re.compile(r"^Всего\s+(\d{1,4})\s+отзыв(?:ов|а)?\s+на рестораны$")
FILTERS = ("За день", "Все сервисы", "Все оценки", "Все комментарии", "Все статусы")
POLL_SECONDS = 300
MAX_PAGES = 10

class RobotError(ValueError):
    pass

class VisibleTotalIncreased(RobotError):
    """Two verified visible totals differ by an increase, not a layout failure."""
    def __init__(self):
        super().__init__("list_changed_during_read")

def _require_same_total(page, expected):
    current=_total(page)
    if current>expected:raise VisibleTotalIncreased()
    if current!=expected:raise RobotError("list_changed_during_read")

def _one(loc, code):
    found=[loc.nth(i) for i in range(loc.count()) if loc.nth(i).is_visible()]
    if len(found)!=1: raise RobotError(code)
    return found[0]

def _origin(page, now):
    u=urlsplit(page.url)
    hi=now.astimezone(c.MOSCOW).date()
    lo=hi-timedelta(days=1)
    if (u.scheme!="https" or u.hostname!="vendor.yandex.ru" or u.port not in (None,443)
        or u.username or u.password or u.path.rstrip("/")!="/feedback/places"):
        raise RobotError("login_or_origin_changed")
    if parse_qs(u.query,keep_blank_values=True)!={"from":[lo.isoformat()],"period":["day"],
                "service":["all"],"to":[hi.isoformat()]}:
        raise RobotError("rolling_window_or_filters_changed")
    return lo,hi

def _check_blockers(page):
    for pattern in (r"^Войдите в аккаунт$",r"^Войти в Яндекс ID$",r"^Подтвердите, что вы не робот$",
                    r"^Вы не робот\??$",r"^Captcha$",r"^Access denied$",r"^Доступ ограничен$",
                    r"^Слишком много запросов$",r"^Too Many Requests$"):
        loc=page.get_by_text(re.compile(pattern,re.I))
        if any(loc.nth(i).is_visible() for i in range(loc.count())):
            raise RobotError("access_or_activity_blocked")

def _check_filters(page):
    for label in FILTERS:
        combo=_one(page.get_by_role("combobox").filter(has_text=re.compile("^"+re.escape(label)+"$")),
                   "filter_unverified")
        if not combo.is_enabled(): raise RobotError("filter_unavailable")
    _one(page.get_by_role("link",name="На рестораны",exact=True),"restaurant_tab_unverified")

def _total(page):
    txt=_one(page.get_by_role("heading",name=TOTAL),"total_unverified").inner_text().strip()
    match=TOTAL.fullmatch(txt)
    if not match or not 0<=int(match[1])<200:raise RobotError("visible_comment_cap")
    return int(match[1])

def _scope(page,mapping,report=None):
    # The chosen-point chip and visible selector were verified in the live UI.
    if len(mapping)<2: raise RobotError("scope_unverified")
    chip=page.get_by_text("+"+str(len(mapping)-1),exact=True)
    _one(chip,"point_chip_unverified").click()
    # Vendor can render the count in separate block spans. Playwright's
    # exact text locator then sees no match although visible innerText is whole.
    labels=page.get_by_text(re.compile(r"Выбрано\s+ресторанов"))
    try:labels.first.wait_for(state="visible",timeout=10000)
    except Exception:raise RobotError("point_count_unverified") from None
    label=_one(labels,"point_count_unverified")
    pattern=r"Выбрано ресторанов\s+(\d+)\s*/\s*(\d+)"
    count_text=" ".join(label.inner_text().split())
    counts=re.fullmatch(pattern,count_text)
    split_label=counts is None
    if split_label:
        # Never accept a loose or partial count. Require exactly one visible
        # full-format DOM label containing (or contained by) the same unique
        # visible prefix control opened by the exact restaurant chip.
        if not re.fullmatch(r"Выбрано ресторанов(?:\s+\d+(?:\s*/\s*)?)?",count_text):
            raise RobotError("point_count_unverified")
        count_text=label.evaluate(r"""node => {
          const visible=e=>e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden';
          const norm=e=>(e.innerText||'').replace(/\s+/g,' ').trim();
          const all=[...document.querySelectorAll('body *')].filter(e=>visible(e)&&
            /^Выбрано ресторанов\s+\d+\s*\/\s*\d+$/.test(norm(e)));
          if(all.length!==1||!(all[0]===node||all[0].contains(node)||node.contains(all[0])))return null;
          return norm(all[0]);
        }""")
        if type(count_text) is not str:raise RobotError("point_count_unverified")
        counts=re.fullmatch(pattern,count_text)
    if not counts or not 1<=int(counts[1])<=int(counts[2])<=200:raise RobotError("point_scope_changed")
    if report is None and int(counts[1])!=len(mapping): raise RobotError("point_scope_changed")
    # The count label may appear before the dropdown rows mount. Wait for the
    # exact rendered restaurant row count, excluding only the known master row.
    # This never selects a checkbox and still checks actual addresses below.
    try:
        page.wait_for_function(r"""expected => [...document.querySelectorAll('input[type="checkbox"]')].filter(e=>{
          const item=e.closest('[class*="_item__ui_"]');
          return item && item.getClientRects().length && getComputedStyle(item).visibility!=='hidden' &&
            !/^Выбрать все доступные \d+ ресторанов$/.test(item.innerText.replace(/\s+/g,' ').trim());
        }).length===expected""",arg=int(counts[2]),timeout=10000)
    except Exception:raise RobotError("point_scope_changed") from None
    # Read only visibly rendered list items; input checkbox opacity is zero
    # because the UI uses a styled label, so require a visible parent item.
    rows=page.locator('input[type="checkbox"]').evaluate_all("""els => els.map(e=>{
      const item=e.closest('[class*="_item__ui_"]'); if(!item||!item.getClientRects().length)return null;
      return {text:item.innerText.replace(/\\s+/g,' ').trim(),checked:e.checked};
    }).filter(Boolean)""")
    # For split markup, bind the proven label to the actual visible chooser:
    # a shared non-page ancestor must contain the full selector and Apply.
    if split_label and not label.evaluate(r"""(node, expected) => {
      const visible=e=>e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden';
      const norm=e=>(e.innerText||'').replace(/\s+/g,' ').trim();
      const labels=[...document.querySelectorAll('body *')].filter(e=>visible(e)&&norm(e)===expected.text);
      if(labels.length!==1||!(labels[0]===node||labels[0].contains(node)||node.contains(labels[0])))return false;
      for(let host=labels[0].parentElement;host&&host!==document.body&&host!==document.documentElement;host=host.parentElement){
        const rows=[...host.querySelectorAll('input[type="checkbox"]')].filter(e=>{
          const item=e.closest('[class*="_item__ui_"]');
          return item&&visible(item)&&!/^Выбрать все доступные \d+ ресторанов$/.test(norm(item));
        });
        const apply=[...host.querySelectorAll('button')].filter(e=>visible(e)&&norm(e)==='Применить');
        if(rows.length===expected.available&&apply.length===1)return true;
      }
      return false;
    }""",arg={"text":count_text,"available":int(counts[2])}):
        raise RobotError("point_scope_changed")
    chosen=[]; all_rows=0
    for row in rows:
        t=row["text"]
        if re.fullmatch(r"Выбрать все доступные \d+ ресторанов",t):continue
        if not t.startswith("Воккер") or type(row["checked"]) is not bool:raise RobotError("point_scope_changed")
        all_rows+=1
        if row["checked"]:chosen.append(t[len("Воккер"):].strip())
    norm=lambda x:re.sub(r"\s+"," ",x).strip()
    expected=[norm(v) for v in mapping.values()]
    valid=(all_rows==int(counts[2]) and len(chosen)==int(counts[1]) and sorted(chosen)==sorted(expected) and len(set(chosen))==len(chosen))
    if report is not None:
        report({"verified":valid,"expected":len(expected),"selected":int(counts[1]),"available":int(counts[2]),
                "missing_expected":len(set(expected)-set(chosen)),"extra_selected":len(set(chosen)-set(expected)),
                "duplicate_selected":len(chosen)-len(set(chosen)),"rendered_selector_rows":all_rows})
    if not valid:raise RobotError("point_scope_changed")
    # Apply unchanged view filters; no checkboxes toggled or account edits.
    apply=page.get_by_role("button",name="Применить",exact=True)
    try:apply.first.wait_for(state="visible",timeout=10000)
    except Exception:raise RobotError("point_apply_missing") from None
    _one(apply,"point_apply_missing").click()
    try:labels.first.wait_for(state="hidden",timeout=10000)
    except Exception:raise RobotError("point_apply_missing") from None


def supervised_summary(page,mapping,clock,approve):
    """Inspect only visible date/filter/selector counts; no checkbox changes.

    Approval is required before applying the unchanged selector. A mismatch
    is reported as counts only and always stops, regardless of approval.
    """
    now=clock();lo,hi=_origin(page,now)
    _check_blockers(page);_check_filters(page);total=_total(page)
    def report(scope):
        approve({"from":lo.isoformat(),"through":hi.isoformat(),"service":"vendor_all",
                 "visible_total":total,**scope})
    _scope(page,mapping,report)
    _check_blockers(page);_check_filters(page)
    if _origin(page,clock())!=(lo,hi) or _total(page)!=total:raise RobotError("list_changed_during_read")

CARD_SCAN = """els => els.map(a=>{
    if(!a.getClientRects().length)return null;
    const c=a.closest('._cardContent_NOLDK');
    if(!c||!c.getClientRects().length||c.querySelectorAll('a._orderLinkLabel_edelo').length!==1)return null;
    const address=Array.from(c.querySelectorAll('span')).filter(s=>s.children.length===0 &&
        s.getClientRects().length && s.innerText.trim().startsWith('Воккер・'));
    const stars=Array.from(c.querySelectorAll('._star_xVuUm')).filter(s=>s.getClientRects().length);
    if(address.length!==1||stars.length!==5)return null;
    const states=stars.map(s=>{
        if(s.querySelectorAll('svg path').length!==1)return null;
        const path=s.querySelector('svg path');
        if(!(path.getAttribute('d')||'').startsWith('M11.9999 16L6.12209 '))return null;
        const empty=s.classList.contains('_defaultStar_YAlYa');
        const fill=getComputedStyle(path).fill;
        if(empty?fill!=='rgb(227, 232, 234)':fill!=='rgba(0, 0, 0, 0.87)')return null;
        return empty?0:1;
    });
    const rating=states.reduce((a,b)=>a+(b===1?1:0),0);
    if(states.some(s=>s===null)||rating<1||states.join('')!=='1'.repeat(rating)+'0'.repeat(5-rating))return null;
    const group=c.parentElement?.parentElement?.parentElement;
    if(!group)return null;
    const headings=Array.from(group.querySelectorAll('h6')).filter(h=>h.getClientRects().length && /^(Сегодня|Вчера)$/.test(h.innerText.trim()));
    if(headings.length!==1)return null;
    return {order:a.innerText.trim(),address:address[0].innerText.trim().slice('Воккер・'.length),
            day:headings[0].innerText.trim(),rating};
})"""


# The comment is a separate, rendered sibling of the order/stars header.
# Verified against both real with-comment and no-comment Vendor cards.
# Never capture reasons, restaurant replies, customer metadata or hidden text.
COMMENT_SCAN = """a => {
    const c=a.closest('._cardContent_NOLDK');
    if(!c||!a.getClientRects().length)return {ok:false};
    const wraps=Array.from(c.children).filter(x=>x.classList.contains('_gap-l__ui_174_eard_T--A'));
    if(wraps.length!==1)return {ok:false};
    const groups=Array.from(wraps[0].children).filter(g=>g.contains(a)&&g.querySelectorAll('._star_xVuUm').length===5);
    if(groups.length!==1)return {ok:false};
    const extras=Array.from(groups[0].children).filter(x=>!x.contains(a));
    if(extras.some(x=>!x.classList.contains('_gap-s__ui_174_eard_dSQ-')&&!x.classList.contains('_gap-m__ui_174_eard_H2x9')))return {ok:false};
    const blocks=extras.filter(x=>x.classList.contains('_gap-s__ui_174_eard_dSQ-'));
    if(blocks.length>1)return {ok:false};
    if(!blocks.length)return {ok:true,comment:null};
    const block=blocks[0], outer=block.children[0], leaf=outer?.children[0];
    if(block.children.length!==1||outer?.tagName!=='SPAN'||!outer.classList.contains('_body2__ui_174_eard_9i4Y')||
        outer.children.length!==1||leaf?.tagName!=='SPAN'||leaf.children.length||!leaf.getClientRects().length||getComputedStyle(leaf).visibility!=='visible')return {ok:false};
    const text=leaf.innerText.trim();
    if(text!==leaf.textContent.trim()||(leaf.clientHeight&&leaf.scrollHeight>leaf.clientHeight+1)||(leaf.clientWidth&&leaf.scrollWidth>leaf.clientWidth+1))return {ok:false};
    if(!text||text.length>8000)return {ok:false};
    return {ok:true,comment:text};
}"""

def read_pending_comment(page,mapping,observation,candidate):
    """Read exactly one already confirmed in-territory pending card, not all comments."""
    from utils.vendor_observation_client import dispatch_body
    _check_blockers(page);_check_filters(page)
    if _total(page)!=observation["visible_total"]:raise RobotError("list_changed_during_read")
    # Checks server candidate against the same snapshot before reading any text.
    dispatch_body(candidate,observation,None)
    order="Заказ № "+candidate["order_number"]
    card=_one(page.get_by_role("link",name=order,exact=True),"pending_card_unavailable")
    rows=card.evaluate_all(CARD_SCAN)
    if rows!=[{"order":order,"address":mapping[candidate["restaurant_key"]],"day":"Сегодня","rating":candidate["rating"]}]:
        raise RobotError("pending_card_changed")
    result=card.evaluate(COMMENT_SCAN)
    if type(result) is not dict or set(result)!={"ok","comment"} or result["ok"] is not True:
        raise RobotError("comment_layout_changed")
    body=dispatch_body(candidate,observation,result["comment"])
    _check_blockers(page);_check_filters(page)
    if _total(page)!=observation["visible_total"]:raise RobotError("list_changed_during_read")
    return body


def _cards(page, total, authorize=lambda:True):
    rows=page.locator('a._orderLinkLabel_edelo')
    more=page.get_by_role("button",name="Посмотреть ещё",exact=True)
    for _ in range(MAX_PAGES):
        if not authorize():raise RobotError("permission_changed")
        _check_blockers(page)
        _require_same_total(page,total)
        before=rows.count()
        matches=[more.nth(i) for i in range(more.count()) if more.nth(i).is_visible()]
        if not matches:
            if before!=total:raise RobotError("pagination_incomplete")
            break
        if len(matches)!=1 or not 0<before<total:raise RobotError("pagination_incomplete")
        matches[0].click()
        # Wait on a rendered order count, not on any provider API.
        try:
            page.locator('a._orderLinkLabel_edelo').nth(before).wait_for(state="visible",timeout=12000)
        except Exception:
            _check_blockers(page)
            _require_same_total(page,total)
            raise RobotError("pagination_incomplete") from None
        _check_blockers(page)
        _require_same_total(page,total)
        if rows.count()<=before:raise RobotError("pagination_incomplete")
    else:raise RobotError("pagination_limit")
    raw=rows.evaluate_all(CARD_SCAN)
    _check_blockers(page)
    _require_same_total(page,total)
    if len(raw)!=total or any(x is None for x in raw):raise RobotError("card_layout_changed")
    return raw

def pack_observation(mapping,raw,total,now,lo,hi):
    c.manifest_keys(mapping)
    by_address={v:k for k,v in mapping.items()}
    if len(by_address)!=len(mapping) or type(total) is not int or len(raw)!=total:
        raise RobotError("coverage_unverified")
    rows=[]
    for item in raw:
        if type(item) is not dict or set(item)!={"order","address","day","rating"}:
            raise RobotError("card_layout_changed")
        match=ORDER.fullmatch(item["order"]) if type(item["order"]) is str else None
        address=item["address"]; day=item["day"]; rating=item["rating"]
        if (not match or address not in by_address or day not in ("Сегодня","Вчера")
                or type(rating) is not int or not 1<=rating<=5):
            raise RobotError("unverified_card")
        rows.append({"restaurant_key":by_address[address],"source_key":address,
                     "visible_order_number":match[1],"display_group_day":(hi if day=="Сегодня" else lo).isoformat(),
                     "rating":rating,"kind":"restaurant_feedback"})
    return {"source":"vendor","service":"vendor_all","filter":"all","interface":"authorized_visible_ui",
            "complete":True,"pagination_complete":True,"from_date":lo.isoformat(),"through_date":hi.isoformat(),
            "observed_at":now.isoformat(),"rows":rows,"visible_total":total,"point_scope":dict(mapping),
            "all_ratings":True,"all_comments":True,"all_statuses":True,"window_mode":"rolling_day_ui"}

def passive_stable_total(page,clock,authorize=lambda:True):
    """Bounded visible-DOM settling, no navigation, selector click or API."""
    prior=None;streak=0;grew=False
    for sample in range(6):
        if sample:page.wait_for_timeout(1000)
        if not authorize():raise RobotError("permission_changed")
        _origin(page,clock());_check_blockers(page);_check_filters(page)
        total=_total(page);count=page.locator('a._orderLinkLabel_edelo').count()
        if not 0<=count<=total:raise RobotError("pagination_incomplete")
        if prior is not None:
            if total<prior[0]:raise RobotError("list_changed_during_read")
            if count<prior[1]:raise RobotError("pagination_incomplete")
            if total>prior[0]:grew=True
        current=(total,count)
        streak=streak+1 if current==prior else 1
        prior=current
        if streak==3:
            if not authorize():raise RobotError("permission_changed")
            return total
    # Only a valid observed increase is eligible for the ordinary next-cycle
    # deferral. Incomplete DOM/loading without a proven increase remains fatal.
    if grew:raise VisibleTotalIncreased()
    raise RobotError("pagination_incomplete")


def visible_read(page,mapping,clock,authorize=lambda:True,*,settle=False):
    """One bounded read of the already authorized rendered page. Exceptions stop."""
    try:
        start=clock();lo,hi=_origin(page,start)
        _check_blockers(page);_check_filters(page)
        _total(page)
        if not authorize():raise RobotError("permission_changed")
        _scope(page,mapping)
        _check_filters(page)
        total=passive_stable_total(page,clock,authorize) if settle else _total(page)
        raw=_cards(page,total,authorize)
        end=clock()
        if not start<=end<start+timedelta(seconds=POLL_SECONDS):raise RobotError("read_timeout")
        if _origin(page,end)!=(lo,hi):raise RobotError("rolling_window_changed")
        _check_filters(page);_check_blockers(page)
        _require_same_total(page,total)
        return pack_observation(mapping,raw,total,end,lo,hi)
    except RobotError:raise
    except Exception:raise RobotError("visible_source_unavailable") from None

class LocalRobot:
    """Diagnostic output only. First run is silent; changes are observations, not review IDs."""
    def __init__(self,mapping,key):
        self.mapping=dict(mapping);self.key=key;self.comparison=VendorOrderComparison(mapping,key)
    def accept(self,observation,now):
        snapshot=vendor_all_order_window(self.mapping,observation,now,self.key)
        counts=Counter(r[2] for r in snapshot["order_observations"].values())
        result=self.comparison.compare(observation,now)
        return {**result,"ratings":dict(sorted(counts.items())),"source":"vendor_all",
                "feedback_id_verified":False,"publication_time_verified":False,"telegram_sent":False}
