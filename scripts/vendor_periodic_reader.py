"""Authorized periodic VPS reader. No unattended login, no send, no hidden API."""
from datetime import timedelta,timezone
import argparse
from hashlib import sha256
import hmac
import math
import os
from pathlib import Path
import pwd
import grp
import socket
import signal
import re
import stat
import time
from urllib.parse import urlencode

from utils import vendor_periodic_stage as stage
from utils import vendor_order_alert_proof as alert_proof
from utils import vendor_order_standing_grant as standing
from utils import vendor_partial_order_proof as partial
from utils import vendor_visibility_tombstones as missing
from utils import vendor_cutover_recovery_wire as recovery
from utils import vendor_recovery_mailbox as mailbox
from utils import vendor_reverse_snapshot as wire
from utils import vendor_visible_robot as ui
from utils import vendor_prior_day_source as prior_source
from utils.yandex_collector_contract import MOSCOW

GROUP="wokker-vendor-stage"
URL="https://vendor.yandex.ru/feedback/places"
BUSINESS_TIMEZONE="Europe/Moscow"

def rolling_url(stamp):
    day=stamp.astimezone(MOSCOW).date()
    return URL+"?"+urlencode({"from":(day-timedelta(days=1)).isoformat(),"period":"day","service":"all","to":day.isoformat()})

def sandbox_verified(text):
    if type(text) is not str or len(text)>20000:raise stage.Stop("sandbox_unverified")
    for label in ("PID namespaces","Network namespaces","Seccomp-BPF sandbox"):
        if not re.search(r"(?im)^\s*"+re.escape(label)+r"\s+Yes\s*$",text):raise stage.Stop("sandbox_unverified")
    if not re.search(r"(?im)^\s*You are adequately sandboxed\.?\s*$",text):raise stage.Stop("sandbox_unverified")

def notify(message):
    # Optional native systemd watchdog; no network endpoint or new dependency.
    target=os.getenv("NOTIFY_SOCKET")
    if not target:return
    if target.startswith("@"):target="\x00"+target[1:]
    with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as sock:
        sock.sendto(message.encode("ascii"),target)

# Only fixed, data-free diagnostics may appear in the systemd journal.
UI_DIAGNOSTICS={
    "rolling_window_or_filters_changed","rolling_window_changed","filter_unverified",
    "filter_unavailable","restaurant_tab_unverified","total_unverified","visible_comment_cap",
    "scope_unverified","point_chip_unverified","point_count_unverified","point_scope_changed",
    "point_apply_missing","pagination_incomplete","pagination_limit","card_layout_changed",
    "coverage_unverified","unverified_card","list_changed_during_read","pending_card_unavailable",
}
class SourceIncomplete(stage.Stop):
    def __init__(self,detail):
        super().__init__("source_incomplete")
        self.detail=detail

def stop_detail(exc):
    if isinstance(exc,SourceIncomplete) and exc.detail in {"heading_unavailable","snapshot_card_count","snapshot_card_layout","business_timezone_unverified","relative_group_date_unverified"}|stage.PROOF_DETAILS:
        return exc.detail
    if isinstance(exc,stage.ProofIncomplete) and exc.detail in stage.PROOF_DETAILS:
        return exc.detail
    if isinstance(exc,ui.RobotError) and str(exc) in UI_DIAGNOSTICS:
        return str(exc)
    return None

def stop_reason(exc):
    if isinstance(exc,stage.Stop):return str(exc) if str(exc) in stage.REASONS else "source_incomplete"
    if isinstance(exc,ui.RobotError):
        code=str(exc)
        if code=="login_or_origin_changed":return "auth_or_origin_changed"
        if code=="access_or_activity_blocked":return "activity_blocked"
        if code in ("visible_source_unavailable","reload_unavailable"):return "source_unavailable"
        if code=="read_timeout":return "cycle_timeout"
        if code=="permission_changed":return "permission_changed"
    return "source_incomplete"

class DateContextUnverified(SourceIncomplete):
    """The relative date heading has no independent current calendar witness."""
    def __init__(self):super().__init__("relative_group_date_unverified")


CLOCK_CONTEXT = """() => {
    const d=new Date();
    const pad=n=>String(n).padStart(2,'0');
    return {zone:Intl.DateTimeFormat().resolvedOptions().timeZone,
        day:d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate()),
        offset_minutes:d.getTimezoneOffset(),epoch_ms:d.getTime()};
}"""


def relative_day_ambiguous(stamp):
    """The business calendar and UTC disagree; relative labels need corroboration."""
    if stamp.tzinfo is None:raise SourceIncomplete("business_timezone_unverified")
    return stamp.astimezone(MOSCOW).date()!=stamp.astimezone(timezone.utc).date()


def verify_business_clock(page,clock):
    """Read only standard browser clock/zone, never provider application state."""
    before=clock()
    try:observed=page.evaluate(CLOCK_CONTEXT)
    except Exception:raise SourceIncomplete("business_timezone_unverified") from None
    after=clock();local=after.astimezone(MOSCOW)
    if (type(observed) is not dict or set(observed)!={"zone","day","offset_minutes","epoch_ms"}
            or before.tzinfo is None or after.tzinfo is None or after<before
            or observed["zone"]!=BUSINESS_TIMEZONE
            or observed["day"]!=local.date().isoformat()
            or type(observed["offset_minutes"]) is not int
            or observed["offset_minutes"]!=-int(local.utcoffset().total_seconds()//60)
            or type(observed["epoch_ms"]) not in (int,float)
            or not math.isfinite(observed["epoch_ms"])
            or not before.timestamp()*1000-30000<=observed["epoch_ms"]<=after.timestamp()*1000+30000):
        raise SourceIncomplete("business_timezone_unverified")


# Independent corroboration only. The visible anchor date is NOT used to
# assign a display group, infer order creation or claim publication time.
# Neither raw href nor any additional link parameter is returned.
GROUP_DATE_SCAN = """els => els.map(a=>{
    if(!a.getClientRects().length)return null;
    const c=a.closest('._cardContent_NOLDK');
    if(!c||!c.getClientRects().length||c.querySelectorAll('a._orderLinkLabel_edelo').length!==1)return null;
    const address=Array.from(c.querySelectorAll('span')).filter(s=>s.children.length===0 &&
        s.getClientRects().length && s.innerText.trim().startsWith('Воккер・'));
    const group=c.parentElement?.parentElement?.parentElement;
    if(address.length!==1||!group)return null;
    const headings=Array.from(group.querySelectorAll('h6')).filter(h=>h.getClientRects().length && /^(Сегодня|Вчера)$/.test(h.innerText.trim()));
    if(headings.length!==1)return null;
    let u;try{u=new URL(a.getAttribute('href'),location.href);}catch{return null;}
    if(u.origin!==location.origin||u.protocol!=='https:'||u.username||u.password||u.hash)return null;
    const from=u.searchParams.getAll('dateFrom'),to=u.searchParams.getAll('dateTo');
    if(from.length!==1||to.length!==1||!/^\\d{4}-\\d{2}-\\d{2}$/.test(from[0])||from[0]!==to[0])return null;
    return {order:a.innerText.trim(),address:address[0].innerText.trim().slice('Воккер・'.length),
        day:headings[0].innerText.trim(),date:from[0]};
})"""


def verify_group_dates(rendered,observation,mapping):
    # No date evidence is not an empty successful proof during the ambiguous
    # calendar window. A single mixed/absent/mismatching anchor bars publication.
    if type(rendered) is not list or not rendered or len(rendered)!=observation["visible_total"]:
        raise DateContextUnverified()
    expected=[{"order":"Заказ № "+row["visible_order_number"],"address":mapping[row["restaurant_key"]],
               "day":"Сегодня" if row["display_group_day"]==observation["through_date"] else "Вчера",
               "date":row["display_group_day"]} for row in observation["rows"]]
    if (len(expected)!=len(rendered) or any(type(x) is not dict or set(x)!={"order","address","day","date"}
            or any(type(v) is not str for v in x.values()) for x in rendered)):
        raise DateContextUnverified()
    key=lambda x:(x["order"],x["address"],x["day"],x["date"])
    if len(set(map(key,expected)))!=len(expected) or sorted(rendered,key=key)!=sorted(expected,key=key):
        raise DateContextUnverified()


class CommentUnverified(stage.Stop):
    """Only an already uniquely identified, still visible current card's text is ambiguous."""


def rendered_comment(page,mapping,observation,row,clock=None):
    """Exact rendered current-day card, never downgrade origin/card/coverage failures."""
    # Real Chrome supplies its live clock; the direct isolated helper uses
    # the explicit observation clock for the same captured UI fixture.
    clock=clock or (lambda:stage.timestamp(observation["observed_at"]))
    order="Заказ № "+row["visible_order_number"]
    expected=[{"order":order,"address":mapping[row["restaurant_key"]],"day":"Сегодня","rating":row["rating"]}]
    def exact():
        ui._origin(page,clock());ui._check_blockers(page);ui._check_filters(page)
        ui._require_same_total(page,observation["visible_total"])
        card=ui._one(page.get_by_role("link",name=order,exact=True),"pending_card_unavailable")
        if card.evaluate_all(ui.CARD_SCAN)!=expected:raise stage.Stop("observation_changed")
        return card
    card=exact()
    result=card.evaluate(ui.COMMENT_SCAN)
    exact() # even a malformed/unknown comment must not mask a stale page/card
    if type(result) is not dict or set(result)!={"ok","comment"} or result["ok"] is not True:
        raise CommentUnverified("comment_unverified")
    text=result["comment"]
    if text is not None and (type(text) is not str or not text.strip() or len(text)>8000):
        raise CommentUnverified("comment_unverified")
    return text


def comment_state(page,mapping,observation,row,clock=None):
    return "absent" if rendered_comment(page,mapping,observation,row,clock) is None else "visible"


class Chrome:
    """Normal persistent Chrome profile, headed display, standard sandbox/TLS."""
    def __init__(self,profile):self.profile=profile;self.pw=None;self.ctx=None;self.passive_stability=False;self.date_blocked=False
    def __enter__(self):
        try:
            from playwright.sync_api import sync_playwright
            self.pw=sync_playwright().start()
            self.ctx=self.pw.chromium.launch_persistent_context(str(self.profile),channel="chrome",headless=False,
                chromium_sandbox=True,ignore_https_errors=False,accept_downloads=False,timezone_id=BUSINESS_TIMEZONE)
            self.ctx.set_default_timeout(15000)
            diag=self.ctx.new_page()
            try:
                diag.goto("chrome://sandbox",wait_until="domcontentloaded",timeout=15000)
                sandbox_verified(diag.locator("body").inner_text(timeout=15000))
            finally:diag.close()
            if len(self.ctx.pages)>1:raise stage.Stop("profile_unverified")
            self.page=self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
            verify_business_clock(self.page,stage.now)
            return self
        except BaseException:
            self.__exit__(None,None,None)
            raise
    def __exit__(self,*args):
        try:
            if self.ctx:self.ctx.close()
        finally:
            if self.pw:self.pw.stop()
    def date_context_ready(self,stamp):
        if not relative_day_ambiguous(stamp):self.date_blocked=False
        return not self.date_blocked
    def verify_date_context(self,mapping,observation,clock):
        verify_business_clock(self.page,clock)
        if not relative_day_ambiguous(clock()):return
        try:
            links=self.page.locator("a._orderLinkLabel_edelo")
            verify_group_dates(links.evaluate_all(GROUP_DATE_SCAN),observation,mapping)
        except Exception as exc:
            self.date_blocked=True
            if isinstance(exc,DateContextUnverified):raise
            raise DateContextUnverified() from None
    def read(self,mapping,clock,authorize=lambda:True):
        if len(self.ctx.pages)!=1 or self.ctx.pages[0]!=self.page:raise stage.Stop("profile_unverified")
        try:
            self.clock=clock
            if not authorize():raise stage.Stop("permission_changed")
            verify_business_clock(self.page,clock)
            if not self.date_context_ready(clock()):raise DateContextUnverified()
            response=self.page.goto(rolling_url(clock()),wait_until="domcontentloaded",timeout=30000)
            if response is None:raise stage.Stop("source_unavailable")
            if response.status in (403,429):raise stage.Stop("activity_blocked")
            if response.status in (401,407):raise stage.Stop("auth_or_origin_changed")
            if response.status!=200:raise stage.Stop("source_unavailable")
            ui._origin(self.page,clock());ui._check_blockers(self.page)
            try:self.page.get_by_role("heading",name=ui.TOTAL).wait_for(state="visible",timeout=30000)
            except Exception:
                ui._check_blockers(self.page);ui._origin(self.page,clock());raise SourceIncomplete("heading_unavailable") from None
            observation=ui.visible_read(self.page,mapping,clock,authorize,settle=self.passive_stability)
            self.verify_date_context(mapping,observation,clock)
            return observation
        except (stage.Stop,ui.RobotError):raise
        except Exception:raise stage.Stop("source_unavailable") from None
    def verify_snapshot(self,mapping,observation,clock,authorize):
        if not authorize():raise stage.Stop("permission_changed")
        self.verify_date_context(mapping,observation,clock)
        ui._origin(self.page,clock());ui._check_blockers(self.page);ui._check_filters(self.page)
        total=observation["visible_total"]
        ui._require_same_total(self.page,total)
        links=self.page.locator("a._orderLinkLabel_edelo")
        if links.count()!=total:
            ui._require_same_total(self.page,total)
            raise SourceIncomplete("snapshot_card_count")
        rendered=links.evaluate_all(ui.CARD_SCAN)
        if len(rendered)!=total or any(x is None for x in rendered):
            ui._require_same_total(self.page,total)
            raise SourceIncomplete("snapshot_card_layout")
        expected=[{"order":"Заказ № "+x["visible_order_number"],"address":mapping[x["restaurant_key"]],
                   "day":"Сегодня" if x["display_group_day"]==observation["through_date"] else "Вчера","rating":x["rating"]} for x in observation["rows"]]
        if sorted(rendered,key=lambda r:(r["order"],r["address"],r["day"],r["rating"]))!=sorted(expected,key=lambda r:(r["order"],r["address"],r["day"],r["rating"])):raise stage.Stop("observation_changed")
        ui._origin(self.page,clock());ui._check_blockers(self.page);ui._check_filters(self.page)
        ui._require_same_total(self.page,total)
        self.verify_date_context(mapping,observation,clock)
    def verify_calendar_recovery(self,mapping,observation,clock,authorize):
        self.verify_snapshot(mapping,observation,clock,authorize)
        verify_group_dates(self.page.locator("a._orderLinkLabel_edelo").evaluate_all(GROUP_DATE_SCAN),observation,mapping)
        self.verify_snapshot(mapping,observation,clock,authorize)
    def confirm_transient(self,clock,authorize):
        # No navigation, refresh, DOM alteration, or provider request. Before
        # deferring, prove the same current page is still readable and allowed.
        if not authorize():raise stage.Stop("permission_changed")
        if len(self.ctx.pages)!=1 or self.ctx.pages[0]!=self.page:raise stage.Stop("profile_unverified")
        ui._origin(self.page,clock());ui._check_blockers(self.page);ui._check_filters(self.page)
        ui._total(self.page)
        if not authorize():raise stage.Stop("permission_changed")
    def comment_state(self,mapping,observation,row):
        verify_business_clock(self.page,self.clock)
        return comment_state(self.page,mapping,observation,row,self.clock)
    def comment_evidence(self,mapping,observation,row,stamp):
        verify_business_clock(self.page,self.clock)
        raw=rendered_comment(self.page,mapping,observation,row,self.clock)
        try:return alert_proof.evidence(row,raw,stamp)
        except stage.Stop as exc:
            if str(exc)=="comment_unverified":raise CommentUnverified("comment_unverified") from None
            raise


def wait_until_next(begun,mono,sleep,allowed,interval=stage.INTERVAL):
    deadline=begun+interval
    if mono()>=deadline:raise stage.Stop("cycle_timeout")
    while mono()<deadline:
        sleep(max(0,min(15,deadline-mono())))
        # Revoke while asleep too; no extra Vendor request.
        if not allowed():raise stage.Stop("permission_changed")
        notify("WATCHDOG=1")

def mailbox_proof(browser,mapping,observation,raw,receipt,current,allowed,clock,mono,begun):
    """Exact receipt-only proof; fixed aggregate reason, never partial protected data."""
    def available():
        if not allowed():raise stage.Stop("permission_changed")
        return current()==receipt
    def withheld(reason,verified=0):
        return None,reason,verified,{}
    if not available():return withheld("receipt_changed")
    if stage.timestamp(observation["observed_at"])<stage.timestamp(receipt[0]["not_before"]):
        return withheld("before_authorization")
    if mono()-begun>=stage.INTERVAL-40:return withheld("scan_budget")
    try:rows=recovery.exact_rows(observation,receipt)
    except stage.Stop as exc:
        if str(exc)=="comment_unverified":return withheld("target_changed")
        raise
    reread=[]
    for card,revision in rows:
        if not available():return withheld("receipt_changed",len(reread))
        if mono()-begun>=stage.INTERVAL-40:return withheld("scan_budget",len(reread))
        try:item=browser.comment_evidence(mapping,observation,card,stage.timestamp(observation["observed_at"]))
        except CommentUnverified:return withheld("comment_unverified",len(reread))
        item["verified_at"]=item.pop("first_seen");item["binding_revision"]=revision
        reread.append(item)
    if not available():return withheld("receipt_changed",len(reread))
    if mono()-begun>=stage.INTERVAL-20:return withheld("scan_budget",len(reread))
    protected=recovery.build(raw,receipt,reread)
    try:exact=recovery.parse(protected,observation,raw,receipt,clock())
    except stage.Stop:
        if not available():return withheld("receipt_changed",len(reread))
        raise
    if not available():return withheld("receipt_changed",len(reread))
    return protected,"verified",len(reread),exact


GROUP_RECOVERY_FLAG="WOKKER_VENDOR_PERIODIC_GROUP_RECOVERY"
GROUP_RECOVERY_WIRE="WOKKER_VENDOR_PERIODIC_GROUP_RECOVERY_WIRE"
GROUP_RECOVERY_LEDGER="WOKKER_VENDOR_PERIODIC_GROUP_RECOVERY_LEDGER"
GROUP_RECOVERY_ARCHIVE="group-shift-archive.json"


CALENDAR_RECOVERY_FLAG="WOKKER_VENDOR_PERIODIC_CALENDAR_RECOVERY"
CALENDAR_RECOVERY_ARCHIVE="calendar-context-correction-archive.json"
CALENDAR_RECOVERY_PREFIX="WOKKER_VENDOR_PERIODIC_CALENDAR_RECOVERY_"


def calendar_recovery(mapping,previous,current,grant,stamp,ledger_raw,ledger_items,tomb_raw,tombs,pins):
    """Exact one-shot calendar adjustment, never infer publication/delivery."""
    def refuse():raise stage.Stop("observation_changed")
    if os.getenv(CALENDAR_RECOVERY_FLAG)!="1" or previous is None or not grant:refuse()
    original=wire.envelope(pins,previous);new_raw=wire.envelope(pins,current)
    hashes={k:sha256(raw).hexdigest() for k,raw in
            (("WIRE",original),("LEDGER",ledger_raw),("TOMBSTONES",tomb_raw))}
    if any(os.getenv(CALENDAR_RECOVERY_PREFIX+k)!=value for k,value in hashes.items()):refuse()
    old_at=stage.timestamp(previous["observed_at"]);at=stage.timestamp(current["observed_at"])
    day=at.astimezone(MOSCOW).date();before=(day-timedelta(days=1)).isoformat();today=day.isoformat()
    if (not relative_day_ambiguous(old_at) or relative_day_ambiguous(at)
            or previous["through_date"]!=today or current["through_date"]!=today
            or previous["from_date"]!=before or current["from_date"]!=before
            or not grant[1]<=old_at<at<=stamp<grant[2]):refuse()
    stage.proof(mapping,previous,old_at);stage.proof(mapping,current,stamp)
    if (partial.parse_ledger(ledger_raw,previous,original,grant,stamp)!=ledger_items
            or missing.encode(original,grant,tombs)!=tomb_raw):refuse()
    old={partial.key(x):x for x in previous["rows"]};new={partial.key(x):x for x in current["rows"]}
    shifted=set();unchanged=set();withdrawn=set();reappeared=set();items=dict(tombs)
    for ident,row in old.items():
        if row["display_group_day"]==today:
            if new.get(ident)==dict(row,display_group_day=before):
                shifted.add(ident)
            elif new.get(ident)==row and ident in ledger_items:
                # Independently corroborated unchanged current-day rows may
                # retain only their existing exact eligibility marker.
                unchanged.add(ident)
            else:refuse()
        elif row["display_group_day"]==before:
            if ident in new:
                if new[ident]!=row:refuse()
            else:
                withdrawn.add(ident)
                k=missing.identity(grant,row);v=missing.witness(grant,row)
                if k in items and items[k]!=v:refuse()
                items[k]=v
        else:refuse()
    if not shifted or os.getenv(CALENDAR_RECOVERY_PREFIX+"SHIFT_COUNT")!=str(len(shifted)):refuse()
    if os.getenv(CALENDAR_RECOVERY_PREFIX+"WITHDRAW_COUNT")!=str(len(withdrawn)):refuse()
    if os.getenv(CALENDAR_RECOVERY_PREFIX+"UNCHANGED_COUNT")!=str(len(unchanged)):refuse()
    for ident,row in new.items():
        k=missing.identity(grant,row)
        if k in items:
            if items[k]!=missing.witness(grant,row):refuse()
            reappeared.add(ident)
    # Never erase or relabel an already eligible current-day marker.
    if any(ident not in new or partial.witness(row)!=partial.witness(new[ident])
           for ident,row in ledger_items.items()):refuse()
    fresh=[r for ident,r in new.items() if ident not in old and ident not in reappeared]
    if any(r["display_group_day"]!=today for r in fresh):refuse()
    markers=dict(ledger_items)
    markers.update({partial.key(r):partial.marker(r,at) for r in fresh})
    if len(markers)>=200 or len(items)>missing.LIMIT:refuse()
    def witness_record(ident):
        row=old[ident]
        return {"identity_hmac":missing.identity(grant,row),"old_witness":missing.witness(grant,row),
                "new_witness":missing.witness(grant,new[ident]) if ident in new else None}
    archive=wire.encode({"version":"wokker-vendor-calendar-correction-v2","epoch":grant[0],
                         "prior_sha256":hashes,"new_wire_sha256":sha256(new_raw).hexdigest(),
                         "prior_observed_at":old_at.isoformat(),"new_observed_at":at.isoformat(),
                         "shifted":sorted(map(witness_record,shifted),key=lambda x:x["identity_hmac"]),
                         "unchanged":sorted(map(witness_record,unchanged),key=lambda x:x["identity_hmac"]),
                         "withdrawn":sorted(map(witness_record,withdrawn),key=lambda x:x["identity_hmac"])})
    return fresh,markers,archive,items,reappeared,withdrawn


def group_recovery(mapping,previous,current,grant,stamp,ledger_raw,ledger_items,pins):
    """One exact approved same-day label shift; no identity loss or comment promotion."""
    if os.getenv(GROUP_RECOVERY_FLAG)!="1" or previous is None or not grant:raise stage.Stop("observation_changed")
    original=wire.envelope(pins,previous)
    old_sha=sha256(original).hexdigest();ledger_sha=sha256(ledger_raw).hexdigest()
    if old_sha!=os.getenv(GROUP_RECOVERY_WIRE) or ledger_sha!=os.getenv(GROUP_RECOVERY_LEDGER):raise stage.Stop("observation_changed")
    old_at=stage.timestamp(previous["observed_at"]);at=stage.timestamp(current["observed_at"])
    day=at.astimezone(MOSCOW).date();before=(day-timedelta(days=1)).isoformat()
    if (previous["through_date"]!=day.isoformat() or current["through_date"]!=day.isoformat()
            or previous["from_date"]!=before or current["from_date"]!=before
            or not grant[1]<=old_at<at<=stamp<grant[2]):raise stage.Stop("observation_changed")
    stage.proof(mapping,previous,old_at);stage.proof(mapping,current,stamp)
    old={partial.key(x):x for x in previous["rows"]};new={partial.key(x):x for x in current["rows"]}
    if not old or not old.keys()<=new.keys():raise stage.Stop("observation_changed")
    for ident,row in old.items():
        if row["display_group_day"]!=day.isoformat() or new[ident]!=dict(row,display_group_day=before):
            raise stage.Stop("observation_changed")
    fresh=[r for ident,r in new.items() if ident not in old]
    if any(r["display_group_day"]!=day.isoformat() for r in fresh):raise stage.Stop("observation_changed")
    # Preserve exact witness identity via epoch-keyed digest, timestamps and
    # original rating/point/group, never stale comments or raw order numbers.
    if type(grant[3]) is not bytes:raise stage.Stop("permission_required")
    witnesses=[{"marker_hmac":hmac.new(grant[3],wire.encode(x),"sha256").hexdigest(),
                "first_seen":x["first_seen"],"restaurant_key":x["restaurant_key"],
                "display_group_day":x["display_group_day"],"rating":x["rating"]}
               for x in ledger_items.values()]
    archive=wire.encode({"epoch":grant[0],"wire_sha256":old_sha,"ledger_sha256":ledger_sha,
                         "observed_at":old_at.isoformat(),"old_count":len(old),
                         "witnesses":sorted(witnesses,key=lambda x:x["marker_hmac"])})
    return fresh,{partial.key(r):partial.marker(r,at) for r in fresh},archive



# Optional source-only scheduling. These are conservative reservations, not
# transport/claim permission or a guarantee about external operation latency.
EARLY_PUBLISH_FLAG="WOKKER_VENDOR_PERIODIC_EARLY_PUBLISH"
EARLY_MAX_COMMENT_CHECKS=16
EARLY_CLAIM_AGE_SECONDS=225  # same existing sender fence; never modified here
EARLY_POLL_RESERVE_SECONDS=30  # existing opt-in internal FAST_PULL interval
EARLY_DELIVERY_RESERVE_SECONDS=60
EARLY_NEXT_CHECK_RESERVE_SECONDS=30
EARLY_MIN_FINAL_RESERVE_SECONDS=45


def early_publish_enabled():
    flag=os.getenv(EARLY_PUBLISH_FLAG)
    if flag not in (None,"","0","1"):raise stage.Stop("permission_required")
    return flag=="1"


class EarlyPublication:
    """Bounded, process-local scheduling only; no new persistent order data.

    Never skip complete list/final verification or reuse old comment text.
    Rotate least recently attempted current witnesses; initialize conservatively
    from the already validated preceding proof when restarting. A skipped
    marker does NOT become an attempt and cannot reset fairness priority.
    """
    def __init__(self,prior):
        self.last_attempt={k:stage.timestamp(x["checked_at"]) for k,x in prior.items()
                           if x["state"]!="unverified" or x["reason"]!="scan_budget"}
        self.final_reserve=EARLY_MIN_FINAL_RESERVE_SECONDS
        self.checks=0

    def begin(self,candidate_ledger,at,captured_mono):
        self.last_attempt={k:v for k,v in self.last_attempt.items() if k in candidate_ledger}
        self.at=at;self.captured_mono=captured_mono;self.checks=0

    def priority(self,pair):
        ident,marker=pair
        first=stage.timestamp(marker["first_seen"])
        last=self.last_attempt.get(ident)
        return (last is not None,last if last is not None else first,first,ident)

    def budget(self,clock,mono,begun):
        # Actual elapsed time, not an assumed DOM latency. Both the sender's
        # snapshot age and time until the next regular source cycle matter.
        elapsed=max(0,(clock()-self.at).total_seconds(),mono()-self.captured_mono)
        remaining=min(EARLY_CLAIM_AGE_SECONDS-elapsed,stage.INTERVAL-(mono()-begun))
        reserved=(EARLY_NEXT_CHECK_RESERVE_SECONDS+self.final_reserve+
                  EARLY_POLL_RESERVE_SECONDS+EARLY_DELIVERY_RESERVE_SECONDS)
        return self.checks>=EARLY_MAX_COMMENT_CHECKS or remaining<=reserved

    def attempted(self,ident=None):
        self.checks+=1
        if ident is not None:self.last_attempt[ident]=self.at

    def published(self,guard_started,clock,mono):
        # Adapt the next cycle's reserve to actual final full guard, proof
        # validation and atomic publication work; never lower the floor.
        duration=max(0,mono()-guard_started)
        self.final_reserve=max(EARLY_MIN_FINAL_RESERVE_SECONDS,math.ceil(duration)+10)
        age=max(0,(clock()-self.at).total_seconds(),mono()-self.captured_mono)
        print(f"VENDOR_PERIODIC_EARLY_PUBLICATION: checks={self.checks} age_s={math.ceil(age)} final_s={math.ceil(duration)} next_final_reserve_s={self.final_reserve}",flush=True)


INCOMPLETE_BACKOFF_FLAG="WOKKER_VENDOR_PERIODIC_INCOMPLETE_BACKOFF"
# Known evidence-damaged captures only. No auth, rate-limit, origin, grant,
# scope/filter, changed-identity, capacity or unknown transport failure.
_RETRYABLE_INCOMPLETE=frozenset({"snapshot_card_count","snapshot_card_layout","pagination_incomplete",
                                "card_layout_changed","list_changed_during_read","unverified_card",
                                "proof_missing_rating","proof_ambiguous_order_comment"})


def incomplete_backoff_enabled():
    value=os.getenv(INCOMPLETE_BACKOFF_FLAG)
    if value not in (None,"","0","1"):raise stage.Stop("permission_required")
    return value=="1"


def incomplete_delay(exc,*,enabled,previous,last,grant,now,consecutive):
    if (not enabled or previous is None or last is None or grant is None or consecutive>=2
            or not grant[1]<=last<=now<grant[2] or now-last>=timedelta(minutes=30)
            or last.astimezone(MOSCOW).date()!=now.astimezone(MOSCOW).date()):
        return None
    reason=stop_detail(exc)
    if stop_reason(exc)!="source_incomplete" or reason not in _RETRYABLE_INCOMPLETE:
        return None
    # Stage.ProofIncomplete alone could be corrupted retained evidence, not
    # the current capture. Only an explicitly wrapped current proof is safe.
    if isinstance(exc,stage.ProofIncomplete):return None
    delay=stage.INTERVAL*(2**consecutive)
    end=now+timedelta(seconds=delay)
    if end>=grant[2] or end-last>=timedelta(minutes=30) or end.astimezone(MOSCOW).date()!=now.astimezone(MOSCOW).date():return None
    return delay


def run_cycles(browser,fd,uid,gid,read_config,clock=stage.now,mono=time.monotonic,sleep=time.sleep,
               max_cycles=None,previous=None,last=None,read_alert_config=None,read_recovery_config=None,
               capture_alert_proofs=True,read_mailbox_config=None,prior_hook=None):
    """At most two regular next cycles after proven growth; fatal errors stop."""
    try:
        try:
            if standing.enabled() and (not read_alert_config or not capture_alert_proofs):
                raise ValueError
        except ValueError:raise stage.Stop("permission_required") from None
        mapping,config=read_config(clock())
        pins,_,comments_allowed,_=config
        alert_grant=read_alert_config(config,clock()) if read_alert_config else None
        if (read_recovery_config or read_mailbox_config) and not alert_grant:raise stage.Stop("permission_required")
        if read_mailbox_config and (read_recovery_config or not partial.enabled() or not capture_alert_proofs):
            raise stage.Stop("permission_required")
        recovery_config=read_recovery_config(config,alert_grant,clock()) if read_recovery_config else None
        prior_proofs={};ledger_items={}
        partial_mode=partial.enabled() and bool(alert_grant) and capture_alert_proofs
        if partial.rollover_enabled() and (not partial_mode or recovery_config):raise stage.Stop("permission_required")
        missing_mode=missing.enabled()
        if missing_mode and (not standing.enabled() or not partial_mode or recovery_config or read_mailbox_config):
            raise stage.Stop("permission_required")
        early_mode=early_publish_enabled()
        if early_mode and (not standing.enabled() or not partial_mode or recovery_config or read_mailbox_config):
            raise stage.Stop("permission_required")
        incomplete_mode=incomplete_backoff_enabled()
        if incomplete_mode and (not standing.enabled() or not partial_mode or recovery_config or read_mailbox_config or os.getenv(prior_source.FLAG) not in (None,"","0") or prior_hook is not None):
            raise stage.Stop("permission_required")
        tombs={}
        if previous is None:
            try:previous=wire.parse(stage.read_file(fd,"latest.json",wire.MAX_BODY,uid,gid),pins).observation
            except FileNotFoundError:pass
            except Exception:raise stage.Stop("stage_unavailable") from None
        if partial_mode and previous is None:
            try:stage.read_file(fd,partial.LEDGER,wire.MAX_BODY,uid,gid)
            except FileNotFoundError:pass
            else:raise stage.Stop("stage_unavailable")
        if previous is not None:
            last=stage.timestamp(previous["observed_at"])
            if incomplete_mode:
                # A canonical file/valid ledger alone is not full previous
                # source coverage. Validate it before any recovery attempt.
                stage.proof(mapping,previous,last)
            if partial_mode:
                previous_raw=wire.envelope(pins,previous)
                # A new grant starts only from the existing visible baseline;
                # missing metadata after that grant began cannot be reconstructed.
                if last>=alert_grant[1]:
                    try:ledger_items=partial.parse_ledger(stage.read_file(fd,partial.LEDGER,wire.MAX_BODY,uid,gid),
                                previous,previous_raw,alert_grant,clock())
                    except FileNotFoundError:raise stage.Stop("stage_unavailable") from None
                    try:prior_proofs=partial.parse(stage.read_file(fd,alert_proof.FILE,wire.MAX_BODY,uid,gid),
                                previous,previous_raw,alert_grant[0],clock(),alert_grant[1],allow_expired=True)
                    except FileNotFoundError:pass # metadata survives lawful graceful stop, no raw text retained
            elif alert_grant and capture_alert_proofs:
                try:
                    old_proof=stage.read_file(fd,alert_proof.FILE,wire.MAX_BODY,uid,gid)
                    prior_proofs=alert_proof.parse(old_proof,previous,wire.envelope(pins,previous),
                            alert_grant[0],clock(),alert_grant[1],allow_expired=True)
                except FileNotFoundError:pass
        if missing_mode:
            if previous is None:raise stage.Stop("stage_unavailable")
            tombs=missing.load(fd,uid,gid,wire.envelope(pins,previous),alert_grant)
        early=EarlyPublication(prior_proofs) if early_mode else None
        notify("READY=1")
        cycles=0;deferred_increases=0;incomplete_retries=0
        while max_cycles is None or cycles<max_cycles:
            begun=mono();stamp=clock()
            if read_config(stamp)!=(mapping,config):raise stage.Stop("permission_changed")
            if alert_grant and read_alert_config(config,stamp)!=alert_grant:raise stage.Stop("permission_changed")
            if recovery_config and read_recovery_config(config,alert_grant,stamp)!=recovery_config:raise stage.Stop("permission_changed")
            stage.publish(fd,"health.json",wire.encode(stage.health("checking","checking",stamp,last)))
            def allowed():
                try:return (read_config(clock())==(mapping,config) and
                    (not alert_grant or read_alert_config(config,clock())==alert_grant) and
                    (not recovery_config or read_recovery_config(config,alert_grant,clock())==recovery_config))
                except Exception:return False
            # A previous ambiguous relative-date observation is retained only
            # as a diagnostic; do not navigate or mutate proofs again until
            # UTC and business dates agree.
            date_ready=getattr(browser,"date_context_ready",None)
            if date_ready is not None and not date_ready(stamp):
                print("VENDOR_PERIODIC_DEFER: relative_group_date_unverified",flush=True)
                cycles+=1
                wait_until_next(begun,mono,sleep,allowed)
                continue
            # A normal bounded capture must not start with a rolling URL that
            # necessarily expires during its maximum cycle. Do not retry a
            # wrong URL or relax the real-time scope check. Wait one bounded
            # interval with checking health, permission checks and no requests.
            local=stamp.astimezone(stage.MOSCOW)
            boundary=(local+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0)
            remaining=(boundary-local).total_seconds()
            if partial_mode and not recovery_config and 0<remaining<=stage.INTERVAL:
                deadline=begun+remaining
                while mono()<deadline:
                    if not allowed():raise stage.Stop("permission_changed")
                    sleep(max(0,min(15,deadline-mono())))
                    if not allowed():raise stage.Stop("permission_changed")
                    notify("WATCHDOG=1")
                if clock().astimezone(stage.MOSCOW)<boundary:raise stage.Stop("cycle_timeout")
                print("VENDOR_PERIODIC_DEFER: day_boundary",flush=True)
                continue
            def current_mailbox():
                return read_mailbox_config(mapping,config,alert_grant,clock()) if read_mailbox_config else None
            receipt=current_mailbox()
            try:
                observation=browser.read(mapping,clock,allowed)
                checked=clock();captured_mono=mono() if early else None
                if incomplete_mode:
                    try:stage.proof(mapping,observation,checked)
                    except stage.ProofIncomplete as exc:raise SourceIncomplete(exc.detail) from None
                group_archive=None;calendar_archive=None;group_markers=None;withdrawn=set();reappeared=set();candidate_tombs=tombs
                try:
                    if missing_mode:
                        fresh,baseline,candidate_tombs,reappeared,withdrawn=missing.plan(mapping,previous,observation,alert_grant,checked,tombs)
                    else:fresh,baseline=stage.compare(mapping,previous,observation,checked)
                except stage.Stop as exc:
                    if str(exc)!="observation_changed" or not partial_mode or recovery_config or receipt:raise
                    ledger_raw=stage.read_file(fd,partial.LEDGER,wire.MAX_BODY,uid,gid)
                    if missing_mode:
                        if os.getenv(CALENDAR_RECOVERY_FLAG)!="1" or not standing.enabled() or read_mailbox_config:raise
                        tomb_raw=stage.read_file(fd,missing.FILE,wire.MAX_BODY,uid,gid,mode=0o600)
                        fresh,group_markers,calendar_archive,candidate_tombs,reappeared,withdrawn=calendar_recovery(
                            mapping,previous,observation,alert_grant,checked,ledger_raw,ledger_items,tomb_raw,tombs,pins)
                        try:
                            if stage.read_file(fd,CALENDAR_RECOVERY_ARCHIVE,wire.MAX_BODY,uid,gid,mode=0o600)!=calendar_archive:raise stage.Stop("observation_changed")
                        except FileNotFoundError:pass
                        browser.verify_calendar_recovery(mapping,observation,clock,allowed)
                    else:
                        fresh,group_markers,group_archive=group_recovery(mapping,previous,observation,alert_grant,checked,ledger_raw,ledger_items,pins)
                        browser.verify_snapshot(mapping,observation,clock,allowed)
                    baseline=False
                raw=wire.envelope(pins,observation)
                dynamic_proof=None;dynamic_reason="no_active_receipt";dynamic_verified=0;exact_comments={}
                if receipt:
                    # A short owner-authorized recovery lease must not sit behind
                    # the ordinary partial witness ledger. Full list validation
                    # already succeeded; the ordinary final guard remains below.
                    dynamic_proof,dynamic_reason,dynamic_verified,exact_comments=mailbox_proof(
                        browser,mapping,observation,raw,receipt,current_mailbox,allowed,clock,mono,begun)
                    browser.verify_snapshot(mapping,observation,clock,allowed)
                counts=None
                if partial_mode:
                    if reappeared&ledger_items.keys():raise stage.Stop("stage_unavailable")
                    prior_active={k:v for k,v in ledger_items.items() if k not in withdrawn}
                    candidate_ledger=group_markers if group_markers is not None else partial.advance(previous,observation,prior_active,alert_grant,checked,fresh)
                    if partial.rollover_enabled() and previous is not None and baseline:
                        first_day=partial.rollover(previous,observation,mapping,alert_grant,checked)
                        if first_day is not None:
                            candidate_ledger={k:v for k,v in first_day.items() if k not in reappeared}
                            fresh=[x for x in observation["rows"] if partial.key(x) in candidate_ledger]
                            baseline=not bool(candidate_ledger)
                        print("VENDOR_PERIODIC_ROLLOVER: "+("continuity_verified" if first_day is not None else "continuity_unverified"),flush=True)
                    current_rows={alert_proof.key(x):x for x in observation["rows"]}
                    proofs=[];counts={"visible":0,"absent":0,"unverified":0}
                    at=stage.timestamp(observation["observed_at"])
                    if early:early.begin(candidate_ledger,at,captured_mono)
                    # Witness ledger is metadata-only and is kept for the actual
                    # grant/current day. Each proof has a fresh verification time.
                    def priority(pair):
                        if early:return early.priority(pair)
                        ident,marker=pair;old=prior_proofs.get(ident)
                        # Newly seen and previously budget-skipped cards first,
                        # then ambiguous, then previously verified. No permanent
                        # starvation behind a large set of old valid witnesses.
                        rank=0 if old is None or old["reason"] in ("scan_budget","proof_budget") else 1 if old["state"]=="unverified" else 2
                        return rank,marker["first_seen"],ident
                    def scan_budget():
                        # Ordinary comments are optional per-card evidence; the
                        # complete source and final guard are NOT optional. Leave
                        # room for the next mTLS pull and unchanged 75s claim fence.
                        # Active exact recovery retains its separate proven budget.
                        if receipt or recovery_config:
                            return mono()-begun>=stage.INTERVAL-40
                        return (mono()-begun>=stage.INTERVAL-120
                                or clock()-at>=timedelta(seconds=150)
                                or (early is not None and early.budget(clock,mono,begun)))
                    for ident,marker in sorted(candidate_ledger.items(),key=priority):
                        if not allowed():raise stage.Stop("permission_changed")
                        first=stage.timestamp(marker["first_seen"]);card=current_rows[ident]
                        if ident not in exact_comments and scan_budget():
                            item=partial.evidence(card,first,at,reason="scan_budget")
                        else:
                            try:
                                # Reuse only a complete exact proof from this same
                                # visible capture; ordinary first_seen and change
                                # checks are still applied independently.
                                read=exact_comments.get(ident)
                                if read is None:
                                    if early:early.attempted(ident)
                                    read=browser.comment_evidence(mapping,observation,card,first)
                                old=prior_proofs.get(ident)
                                if old and old["state"]!="unverified" and (old["state"],old["comment"])!=(read["state"],read["comment"]):
                                    item=partial.evidence(card,first,at,reason="comment_changed")
                                else:item=partial.evidence(card,first,at,read["comment"])
                            except CommentUnverified:
                                item=partial.evidence(card,first,at,reason="layout_unverified")
                        proofs.append(item);counts[item["state"]]+=1
                    # Observed before the permission start is not upgraded into a
                    # first-seen proof. The separate current gap workflow handles it.
                    for row in fresh:
                        if partial.key(row) in candidate_ledger:continue
                        if not allowed():raise stage.Stop("permission_changed")
                        exact=exact_comments.get(partial.key(row))
                        if exact is not None:state=exact["state"]
                        elif scan_budget():state="unverified"
                        else:
                            try:
                                if early:early.attempted()
                                state=browser.comment_state(mapping,observation,row)
                            except CommentUnverified:state="unverified"
                        if state not in counts:raise stage.Stop("comment_unverified")
                        counts[state]+=1
                    # Full visible read was already confirmed. Before publishing
                    # a partial set, recheck page origin, filters, count and coverage.
                    # Real Chrome provides the final read-only guard; test adapter
                    # must implement the same explicit contract.
                    final_started=mono() if early else None
                    if calendar_archive is not None:browser.verify_calendar_recovery(mapping,observation,clock,allowed)
                    else:browser.verify_snapshot(mapping,observation,clock,allowed)
                else:
                    proofs=alert_proof.carry(previous,observation,prior_proofs,checked) if alert_grant and capture_alert_proofs else []
                    if proofs:
                        current_rows={alert_proof.key(x):x for x in observation["rows"]}
                        for old in proofs:
                            if not allowed():raise stage.Stop("permission_changed")
                            check=browser.comment_evidence(mapping,observation,current_rows[alert_proof.key(old)],
                                                           stage.timestamp(old["first_seen"]))
                            if check!=old:raise stage.Stop("comment_unverified")
                            if mono()-begun>=stage.INTERVAL-20:raise stage.Stop("cycle_timeout")
                    if comments_allowed:
                        counts={"visible":0,"absent":0}
                        for row in fresh:
                            if not allowed():raise stage.Stop("permission_changed")
                            if alert_grant and capture_alert_proofs and previous and stage.timestamp(previous["observed_at"])>=alert_grant[1]:
                                item=browser.comment_evidence(mapping,observation,row,stage.timestamp(observation["observed_at"]))
                                state=item["state"];proofs.append(item)
                            else:state=browser.comment_state(mapping,observation,row)
                            if state not in counts:raise stage.Stop("comment_unverified")
                            counts[state]+=1
                            if mono()-begun>=stage.INTERVAL-20:raise stage.Stop("cycle_timeout")
                if not allowed():raise stage.Stop("permission_changed")
                if mono()-begun>=stage.INTERVAL-20:raise stage.Stop("cycle_timeout")
                if recovery_config:
                    reread=[]
                    for card,revision in recovery.exact_rows(observation,recovery_config):
                        if not allowed():raise stage.Stop("permission_changed")
                        item=browser.comment_evidence(mapping,observation,card,stage.timestamp(observation["observed_at"]))
                        item["verified_at"]=item.pop("first_seen")
                        item["binding_revision"]=revision
                        reread.append(item)
                        if mono()-begun>=stage.INTERVAL-20:raise stage.Stop("cycle_timeout")
                    if not allowed():raise stage.Stop("permission_changed")
                    recovery_raw=recovery.build(raw,recovery_config,reread)
                    recovery.parse(recovery_raw,observation,raw,recovery_config,clock())
                    date_check=getattr(browser,"verify_date_context",None)
                    if date_check is not None:date_check(mapping,observation,clock)
                    stage.publish(fd,recovery.FILE,recovery_raw)
                if read_mailbox_config and dynamic_proof is not None:
                    if current_mailbox()!=receipt:
                        dynamic_proof=None;dynamic_reason="receipt_changed"
                    else:
                        # Revalidate after the final ordinary coverage guard and
                        # all unrelated bounded scans, not just at initial proof.
                        try:recovery.parse(dynamic_proof,observation,raw,receipt,clock())
                        except stage.Stop:
                            if current_mailbox()!=receipt:
                                dynamic_proof=None;dynamic_reason="receipt_changed"
                            else:raise
                if not recovery_config:
                    date_check=getattr(browser,"verify_date_context",None)
                    if date_check is not None:date_check(mapping,observation,clock)
            except DateContextUnverified:
                # The actual browser blocks further navigation through this
                # calendar mismatch. Checking health hides stale snapshot/proof.
                if not allowed():raise stage.Stop("permission_changed")
                print("VENDOR_PERIODIC_DEFER: relative_group_date_unverified",flush=True)
                cycles+=1
                wait_until_next(begun,mono,sleep,allowed)
                continue
            except ui.VisibleTotalIncreased:
                # A partially read or changing page proves nothing new. Only
                # ordinary partial-mode with a same-day, same-grant baseline
                # may defer at most twice; static exact recovery stays strict.
                now=clock()
                if (not partial_mode or recovery_config or deferred_increases>=2 or previous is None
                        or (incomplete_mode and deferred_increases+incomplete_retries>=2)
                        or last is None or last<alert_grant[1]
                        or last.astimezone(MOSCOW).date()!=now.astimezone(MOSCOW).date()
                        or now-last>=timedelta(seconds=stage.INTERVAL*3)):
                    raise
                browser.confirm_transient(clock,allowed)
                if mono()-begun>=stage.INTERVAL-20:raise stage.Stop("cycle_timeout")
                # Health remains checking with the old last_success; the
                # transport cannot serve either snapshot or proof in that state.
                print("VENDOR_PERIODIC_DEFER: visible_total_increased",flush=True)
                deferred_increases+=1
                cycles+=1
                wait_until_next(begun,mono,sleep,allowed)
                continue
            except (SourceIncomplete,ui.RobotError) as exc:
                delay=incomplete_delay(exc,enabled=incomplete_mode,previous=previous,last=last,
                    grant=alert_grant,now=clock(),consecutive=deferred_increases+incomplete_retries)
                if delay is None:raise
                # A passive DOM confirmation checks origin/blockers/filters and
                # grant without a new provider request. Never publish/serve an
                # incomplete observation or mutate retained witness files.
                browser.confirm_transient(clock,allowed)
                if mono()-begun>=stage.INTERVAL-20:raise stage.Stop("cycle_timeout")
                incomplete_retries+=1;cycles+=1
                print(f"VENDOR_PERIODIC_DEFER: source_incomplete reason={stop_detail(exc)} attempt={incomplete_retries} next_cycle_s={delay}",flush=True)
                wait_until_next(begun,mono,sleep,allowed,interval=delay)
                continue
            # Health and snapshot match exact digest; no other raw payload is retained.
            if partial_mode:
                proof_raw=partial.bounded(raw,alert_grant[0],proofs)
                prior_proofs=partial.parse(proof_raw,observation,raw,alert_grant[0],clock(),alert_grant[1])
                for item in proofs:counts[item["state"]]-=1
                for item in prior_proofs.values():counts[item["state"]]+=1
                if group_archive is not None:
                    try:
                        if stage.read_file(fd,GROUP_RECOVERY_ARCHIVE,wire.MAX_BODY,uid,gid,mode=0o600)!=group_archive:raise stage.Stop("observation_changed")
                    except FileNotFoundError:
                        stage.publish(fd,GROUP_RECOVERY_ARCHIVE,group_archive,mode=0o600)
                    print("VENDOR_PERIODIC_RECOVERY: exact_group_shift_archived",flush=True)
                if calendar_archive is not None:
                    try:
                        if stage.read_file(fd,CALENDAR_RECOVERY_ARCHIVE,wire.MAX_BODY,uid,gid,mode=0o600)!=calendar_archive:raise stage.Stop("observation_changed")
                    except FileNotFoundError:
                        stage.publish(fd,CALENDAR_RECOVERY_ARCHIVE,calendar_archive,mode=0o600)
                    print("VENDOR_PERIODIC_RECOVERY: exact_calendar_context_archived",flush=True)
                if missing_mode:
                    # Snapshot-bound file published before latest: any torn write
                    # stops on restart rather than losing dedup history.
                    stage.publish(fd,missing.FILE,missing.encode(raw,alert_grant,candidate_tombs),mode=0o600)
                    tombs=candidate_tombs
                    previous_keys={partial.key(x) for x in previous["rows"]}
                    print(f"VENDOR_PERIODIC_VISIBILITY: removed={len(withdrawn)} reappeared={len(reappeared-previous_keys)}",flush=True)
                stage.publish(fd,partial.LEDGER,partial.ledger(raw,alert_grant[0],list(candidate_ledger.values())))
                ledger_items=candidate_ledger
                stage.publish(fd,alert_proof.FILE,proof_raw)
            elif alert_grant and capture_alert_proofs:
                proof_raw=alert_proof.build(raw,alert_grant[0],proofs)
                prior_proofs=alert_proof.parse(proof_raw,observation,raw,alert_grant[0],clock(),alert_grant[1])
                stage.publish(fd,alert_proof.FILE,proof_raw)
            if read_mailbox_config:
                # The listener cannot serve this file unless the same active
                # signed receipt and exact snapshot both still validate.
                if dynamic_proof is not None:
                    stage.publish(fd,recovery.FILE,dynamic_proof)
                else:recovery.discard(fd)
            stage.publish(fd,"latest.json",raw)
            last=stage.timestamp(observation["observed_at"])
            stage.publish(fd,"health.json",wire.encode(stage.health("healthy","healthy",clock(),last,
                         observation["visible_total"],sha256(raw).hexdigest(),counts)))
            if early:early.published(final_started,clock,mono)
            if read_mailbox_config:
                print(f"VENDOR_PERIODIC_RECOVERY: {dynamic_reason} targets={len(receipt[0]['items']) if receipt else 0} verified={dynamic_verified}",flush=True)
            print(wire.encode({"state":"healthy","visible_count":observation["visible_total"],"silent_baseline":baseline,
                              "new_order_observations":len(fresh),"comment_states":counts,"telegram_sent":False}).decode(),flush=True)
            notify("WATCHDOG=1")
            previous=observation;cycles+=1;deferred_increases=0;incomplete_retries=0
            # Ordinary publication and all current proofs are committed first.
            if prior_hook is not None and prior_source.enabled():
                if not standing.enabled() or not partial_mode or not alert_grant:
                    raise stage.Stop("permission_required")
                prior_hook.run(browser,observation,fd,uid,gid,mapping,config,alert_grant,clock,mono,begun,allowed)
            if max_cycles is not None and cycles>=max_cycles:break
            wait_until_next(begun,mono,sleep,allowed)
        return 0
    except (Exception,KeyboardInterrupt) as exc:
        reason="operator_stopped" if isinstance(exc,KeyboardInterrupt) else stop_reason(exc)
        try:stage.publish(fd,"health.json",wire.encode(stage.health("stopped",reason,clock(),last)))
        except Exception:pass
        detail=stop_detail(exc)
        if detail:print("VENDOR_PERIODIC_DETAIL: "+detail,flush=True)
        print("VENDOR_PERIODIC_STOP: "+reason,flush=True)
        return 2

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--profile",required=True,type=Path)
    p.add_argument("--permit-periodic-read",action="store_true")
    a=p.parse_args(argv);fd=None;lock=None;mailfd=None;locked=False;last=None;old_umask=os.umask(0o027)
    def interrupted(*args):raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,interrupted);signal.signal(signal.SIGINT,interrupted)
    try:
        uid=os.geteuid();account=pwd.getpwnam("wokker-browser");gid=grp.getgrnam(GROUP).gr_gid
        if uid==0 or uid!=account.pw_uid or not a.permit_periodic_read:raise stage.Stop("permission_required")
        fd=stage.open_directory(stage.SPOOL,uid,gid,0o2750)
        import fcntl
        lock=os.open(".reader.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600,dir_fd=fd)
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        locked=True
        try:
            h=stage.valid_health(stage.read_file(fd,"health.json",4096,uid,gid),stage.now())
            if h.get("last_success"):last=stage.timestamp(h["last_success"])
        except Exception:pass
        attr=a.profile.lstat()
        if (a.profile.resolve()!=a.profile or not stat.S_ISDIR(attr.st_mode) or attr.st_uid!=uid
                or stat.S_IMODE(attr.st_mode)!=0o700 or a.profile==stage.SPOOL or a.profile in stage.SPOOL.parents
                or stage.SPOOL in a.profile.parents or not re.fullmatch(r":[0-9]+(?:\.[0-9]+)?",os.getenv("DISPLAY",""))):
            raise stage.Stop("profile_unverified")
        config=lambda stamp:stage.config(gid,stamp)
        mapping,base=config(stage.now()) # permission before browser
        try:
            standing_mode=standing.enabled()
        except ValueError:raise stage.Stop("permission_required") from None
        if standing_mode:
            if not alert_proof.enabled():raise stage.Stop("permission_required")
            # Refuse the protected profile before launching browser when the
            # longer standing authority is missing, incompatible or expired.
            alert_proof.config(gid,base,stage.now())
        box=None
        if mailbox.enabled():
            if recovery.enabled() or not alert_proof.enabled() or not partial.enabled():raise stage.Stop("permission_required")
            mail_uid=pwd.getpwnam("wokker-transport").pw_uid
            mailfd=stage.open_directory(mailbox.SPOOL,mail_uid,gid,0o2750)
            box=mailbox.Mailbox(mailfd,mail_uid,gid,lambda m,b,g,t:mailbox.root_policy(gid,m,b,g,t))
            box.current(mapping,base,alert_proof.config(gid,base,stage.now()),stage.now())
        with Chrome(a.profile) as browser:
            # Ordinary partial source only; no extra refresh or page action.
            # Static exact recovery and manual/legacy reads stay unchanged.
            browser.passive_stability=partial.enabled() and alert_proof.enabled() and not recovery.enabled()
            return run_cycles(browser,fd,uid,gid,config,last=last,
                    read_alert_config=(lambda base,stamp:alert_proof.config(gid,base,stamp)) if (alert_proof.enabled() or recovery.enabled()) else None,
                    read_recovery_config=(lambda base,grant,stamp:recovery.config(gid,base,grant,stamp)) if recovery.enabled() else None,
                    capture_alert_proofs=alert_proof.enabled(),
                    read_mailbox_config=box.current if box else None,
                    prior_hook=prior_source.PostPublication() if prior_source.enabled() else None)
    except (Exception,KeyboardInterrupt) as exc:
        reason="operator_stopped" if isinstance(exc,KeyboardInterrupt) else stop_reason(exc)
        if fd is not None and locked:
            try:stage.publish(fd,"health.json",wire.encode(stage.health("stopped",reason,stage.now(),last)))
            except Exception:pass
        print("VENDOR_PERIODIC_STOP: "+reason,flush=True);return 2
    finally:
        if fd is not None and locked and (recovery.enabled() or mailbox.enabled()):
            try:recovery.discard(fd)
            except OSError:pass
        if fd is not None and locked and alert_proof.enabled():
            try:alert_proof.discard(fd)
            except OSError:pass
            if partial.enabled():
                # Preserve only metadata during an authorized same-epoch restart.
                # Revocation/expiry discards it; DB deferrals remain explicit.
                try:
                    _,base=stage.config(gid,stage.now());alert_proof.config(gid,base,stage.now())
                except Exception:
                    try:os.unlink(partial.LEDGER,dir_fd=fd);os.fsync(fd)
                    except OSError:pass
        if lock is not None:os.close(lock)
        if mailfd is not None:os.close(mailfd)
        if fd is not None:os.close(fd)
        os.umask(old_umask)

if __name__=="__main__":raise SystemExit(main())
