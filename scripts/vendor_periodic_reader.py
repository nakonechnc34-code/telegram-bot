"""Authorized periodic VPS reader. No unattended login, no send, no hidden API."""
from datetime import timedelta
import argparse
from hashlib import sha256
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
from utils import vendor_cutover_recovery_wire as recovery
from utils import vendor_reverse_snapshot as wire
from utils import vendor_visible_robot as ui
from utils.yandex_collector_contract import MOSCOW

GROUP="wokker-vendor-stage"
URL="https://vendor.yandex.ru/feedback/places"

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

def rendered_comment(page,mapping,observation,row):
    """Exact rendered current-day card, no traversal beyond visible card."""
    ui._check_blockers(page);ui._check_filters(page)
    if ui._total(page)!=observation["visible_total"]:raise stage.Stop("comment_unverified")
    order="Заказ № "+row["visible_order_number"]
    card=ui._one(page.get_by_role("link",name=order,exact=True),"pending_card_unavailable")
    if card.evaluate_all(ui.CARD_SCAN)!=[{"order":order,"address":mapping[row["restaurant_key"]],
            "day":"Сегодня","rating":row["rating"]}]:
        raise stage.Stop("comment_unverified")
    result=card.evaluate(ui.COMMENT_SCAN)
    if type(result) is not dict or set(result)!={"ok","comment"} or result["ok"] is not True:
        raise stage.Stop("comment_unverified")
    text=result["comment"]
    if text is not None and (type(text) is not str or not text.strip() or len(text)>8000):
        raise stage.Stop("comment_unverified")
    ui._check_blockers(page);ui._check_filters(page)
    if ui._total(page)!=observation["visible_total"]:raise stage.Stop("comment_unverified")
    return text


def comment_state(page,mapping,observation,row):
    return "absent" if rendered_comment(page,mapping,observation,row) is None else "visible"


class Chrome:
    """Normal persistent Chrome profile, headed display, standard sandbox/TLS."""
    def __init__(self,profile):self.profile=profile;self.pw=None;self.ctx=None
    def __enter__(self):
        try:
            from playwright.sync_api import sync_playwright
            self.pw=sync_playwright().start()
            self.ctx=self.pw.chromium.launch_persistent_context(str(self.profile),channel="chrome",headless=False,
                chromium_sandbox=True,ignore_https_errors=False,accept_downloads=False)
            self.ctx.set_default_timeout(15000)
            diag=self.ctx.new_page()
            try:
                diag.goto("chrome://sandbox",wait_until="domcontentloaded",timeout=15000)
                sandbox_verified(diag.locator("body").inner_text(timeout=15000))
            finally:diag.close()
            if len(self.ctx.pages)>1:raise stage.Stop("profile_unverified")
            self.page=self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
            return self
        except BaseException:
            self.__exit__(None,None,None)
            raise
    def __exit__(self,*args):
        try:
            if self.ctx:self.ctx.close()
        finally:
            if self.pw:self.pw.stop()
    def read(self,mapping,clock,authorize=lambda:True):
        if len(self.ctx.pages)!=1 or self.ctx.pages[0]!=self.page:raise stage.Stop("profile_unverified")
        try:
            if not authorize():raise stage.Stop("permission_changed")
            response=self.page.goto(rolling_url(clock()),wait_until="domcontentloaded",timeout=30000)
            if response is None:raise stage.Stop("source_unavailable")
            if response.status in (403,429):raise stage.Stop("activity_blocked")
            if response.status in (401,407):raise stage.Stop("auth_or_origin_changed")
            if response.status!=200:raise stage.Stop("source_unavailable")
            ui._origin(self.page,clock());ui._check_blockers(self.page)
            try:self.page.get_by_role("heading",name=ui.TOTAL).wait_for(state="visible",timeout=30000)
            except Exception:
                ui._check_blockers(self.page);ui._origin(self.page,clock());raise stage.Stop("source_incomplete") from None
            return ui.visible_read(self.page,mapping,clock,authorize)
        except (stage.Stop,ui.RobotError):raise
        except Exception:raise stage.Stop("source_unavailable") from None
    def comment_state(self,mapping,observation,row):
        try:return comment_state(self.page,mapping,observation,row)
        except Exception:raise stage.Stop("comment_unverified") from None
    def comment_evidence(self,mapping,observation,row,stamp):
        try:return alert_proof.evidence(row,rendered_comment(self.page,mapping,observation,row),stamp)
        except Exception:raise stage.Stop("comment_unverified") from None

def run_cycles(browser,fd,uid,gid,read_config,clock=stage.now,mono=time.monotonic,sleep=time.sleep,
               max_cycles=None,previous=None,last=None,read_alert_config=None,read_recovery_config=None,capture_alert_proofs=True):
    """Executable loop; an error stops, never auto-retries/challenges or sends."""
    try:
        mapping,config=read_config(clock())
        pins,_,comments_allowed,_=config
        alert_grant=read_alert_config(config,clock()) if read_alert_config else None
        if read_recovery_config and not alert_grant:raise stage.Stop("permission_required")
        recovery_config=read_recovery_config(config,alert_grant,clock()) if read_recovery_config else None
        prior_proofs={}
        if previous is None:
            try:previous=wire.parse(stage.read_file(fd,"latest.json",wire.MAX_BODY,uid,gid),pins).observation
            except FileNotFoundError:pass
            except Exception:raise stage.Stop("stage_unavailable") from None
        if previous is not None:
            last=stage.timestamp(previous["observed_at"])
            if alert_grant and capture_alert_proofs:
                try:
                    old_proof=stage.read_file(fd,alert_proof.FILE,wire.MAX_BODY,uid,gid)
                    prior_proofs=alert_proof.parse(old_proof,previous,wire.envelope(pins,previous),
                            alert_grant[0],clock(),alert_grant[1],allow_expired=True)
                except FileNotFoundError:pass
        notify("READY=1")
        cycles=0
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
            observation=browser.read(mapping,clock,allowed)
            checked=clock()
            fresh,baseline=stage.compare(mapping,previous,observation,checked)
            counts=None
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
            raw=wire.envelope(pins,observation)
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
                stage.publish(fd,recovery.FILE,recovery_raw)
            # Health and snapshot match exact digest; no other raw payload is retained.
            if alert_grant and capture_alert_proofs:
                proof_raw=alert_proof.build(raw,alert_grant[0],proofs)
                prior_proofs=alert_proof.parse(proof_raw,observation,raw,alert_grant[0],clock(),alert_grant[1])
                stage.publish(fd,alert_proof.FILE,proof_raw)
            stage.publish(fd,"latest.json",raw)
            last=stage.timestamp(observation["observed_at"])
            stage.publish(fd,"health.json",wire.encode(stage.health("healthy","healthy",clock(),last,
                         observation["visible_total"],sha256(raw).hexdigest(),counts)))
            print(wire.encode({"state":"healthy","visible_count":observation["visible_total"],"silent_baseline":baseline,
                              "new_order_observations":len(fresh),"comment_states":counts,"telegram_sent":False}).decode(),flush=True)
            notify("WATCHDOG=1")
            previous=observation;cycles+=1
            if max_cycles is not None and cycles>=max_cycles:break
            remaining=stage.INTERVAL-(mono()-begun)
            if remaining<=0:raise stage.Stop("cycle_timeout")
            deadline=mono()+remaining
            while mono()<deadline:
                sleep(max(0,min(15,deadline-mono())))
                # Revoke while asleep too; no extra Vendor request.
                if not allowed():raise stage.Stop("permission_changed")
                notify("WATCHDOG=1")
        return 0
    except (Exception,KeyboardInterrupt) as exc:
        reason="operator_stopped" if isinstance(exc,KeyboardInterrupt) else stop_reason(exc)
        try:stage.publish(fd,"health.json",wire.encode(stage.health("stopped",reason,clock(),last)))
        except Exception:pass
        print("VENDOR_PERIODIC_STOP: "+reason,flush=True)
        return 2

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--profile",required=True,type=Path)
    p.add_argument("--permit-periodic-read",action="store_true")
    a=p.parse_args(argv);fd=None;lock=None;locked=False;last=None;old_umask=os.umask(0o027)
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
        config(stage.now()) # permission before browser
        with Chrome(a.profile) as browser:
            return run_cycles(browser,fd,uid,gid,config,last=last,
                    read_alert_config=(lambda base,stamp:alert_proof.config(gid,base,stamp)) if (alert_proof.enabled() or recovery.enabled()) else None,
                    read_recovery_config=(lambda base,grant,stamp:recovery.config(gid,base,grant,stamp)) if recovery.enabled() else None,
                    capture_alert_proofs=alert_proof.enabled())
    except (Exception,KeyboardInterrupt) as exc:
        reason="operator_stopped" if isinstance(exc,KeyboardInterrupt) else stop_reason(exc)
        if fd is not None and locked:
            try:stage.publish(fd,"health.json",wire.encode(stage.health("stopped",reason,stage.now(),last)))
            except Exception:pass
        print("VENDOR_PERIODIC_STOP: "+reason,flush=True);return 2
    finally:
        if fd is not None and locked and recovery.enabled():
            try:recovery.discard(fd)
            except OSError:pass
        if fd is not None and locked and alert_proof.enabled():
            try:alert_proof.discard(fd)
            except OSError:pass
        if lock is not None:os.close(lock)
        if fd is not None:os.close(fd)
        os.umask(old_umask)

if __name__=="__main__":raise SystemExit(main())
