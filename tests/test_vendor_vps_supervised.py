"""Offline VPS diagnostic tests: synthetic observations only, no source traffic."""
import json
import os
import sys
from datetime import datetime,timedelta,timezone
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock
import pytest

from scripts import vendor_vps_supervised as runner
from utils.vendor_visible_robot import pack_observation,RobotError
from utils.vendor_vps_diagnostic import DurableDiagnostic,private,local_lock,health_write

pytestmark=pytest.mark.skipif(sys.platform!="linux",reason="Linux VPS diagnostic only")

NOW=datetime(2026,12,24,11,tzinfo=timezone.utc)
MAPPING={"a":"Адрес А","b":"Адрес Б"}
GOOD_SANDBOX="PID namespaces\tYes\nNetwork namespaces\tYes\nSeccomp-BPF sandbox\tYes\nYou are adequately sandboxed.\n"

def observation(ids,at):
    hi=at.astimezone(__import__("zoneinfo").ZoneInfo("Europe/Moscow")).date()
    raw=[{"order":f"Заказ № 261224-{order:07d}","address":MAPPING["a"],"day":"Сегодня","rating":rating}
         for order,rating in ids]
    return pack_observation(MAPPING,raw,len(raw),at,hi-timedelta(days=1),hi)

def test_sandbox_exact_positive_and_fail_closed():
    runner.check_sandbox(GOOD_SANDBOX)
    for bad in (GOOD_SANDBOX.replace("PID namespaces\tYes","PID namespaces\tNo"),
                GOOD_SANDBOX.replace("Network namespaces\tYes",""),
                GOOD_SANDBOX.replace("Seccomp-BPF sandbox\tYes","Seccomp-BPF sandbox\tNo"),
                GOOD_SANDBOX.replace("You are adequately sandboxed.","You are NOT adequately sandboxed."),
                ""):
        with pytest.raises(RobotError,match="sandbox_unverified"):runner.check_sandbox(bad)

def test_durable_hashes_restart_reappearance_edit_and_new_day(tmp_path):
    tmp_path.chmod(0o700)
    def accept(ids,at):
        d=DurableDiagnostic(tmp_path,MAPPING)
        try:return d.accept(observation(ids,at),at)
        finally:d.close()
    first=accept([(1,5),(2,3)],NOW)
    assert first["baseline"] and first["new_order_observations"]==0 and first["ratings"]=={3:1,5:1}
    second=accept([(1,4),(3,2)],NOW+timedelta(minutes=5))
    assert not second["baseline"] and second["new_order_observations"]==1
    assert second["not_visible_now"]==1 and second["changed_observations"]==1
    third=accept([(1,4),(2,3),(3,2)],NOW+timedelta(minutes=10))
    assert third["new_order_observations"]==0 and third["reappeared"]==1
    with pytest.raises(RobotError,match="stale_observation"):
        accept([(10,5)],NOW+timedelta(minutes=10))
    fourth=accept([(8,5)],NOW+timedelta(days=1))
    assert fourth["baseline"] and fourth["new_order_observations"]==0
    assert b"261224-" not in (tmp_path/"supervised.sqlite").read_bytes()
    assert (tmp_path/"identity.key").stat().st_mode & 0o077==0
    assert (tmp_path/"supervised.sqlite").stat().st_mode & 0o077==0

def test_invalid_scope_and_incomplete_read_do_not_mutate(tmp_path):
    tmp_path.chmod(0o700)
    d=DurableDiagnostic(tmp_path,MAPPING)
    d.accept(observation([(1,5)],NOW),NOW)
    before=d.db.execute("SELECT * FROM diagnostic").fetchone()
    with pytest.raises(RobotError):
        d.accept({**observation([(2,4)],NOW+timedelta(minutes=5)),"complete":False},NOW+timedelta(minutes=5))
    assert d.db.execute("SELECT * FROM diagnostic").fetchone()==before
    d.close()
    m={**MAPPING,"b":"Другой адрес Б"}
    other=DurableDiagnostic(tmp_path,m)
    current=observation([(2,4)],NOW+timedelta(minutes=5))
    current["point_scope"]=m
    with pytest.raises(RobotError,match="scope_changed"):other.accept(current,NOW+timedelta(minutes=5))
    other.close()

def test_private_lock_and_health_no_false_zero(tmp_path):
    tmp_path.chmod(0o700)
    fd=local_lock(tmp_path)
    try:
        with pytest.raises(RobotError,match="state_busy"):local_lock(tmp_path)
    finally:os.close(fd)
    status=health_write(tmp_path,"stopped",NOW,error="source_unavailable")
    assert status["status"]=="stopped" and status["error"]=="source_unavailable"
    assert "visible_rows" not in status and status["telegram_sent"] is False
    assert json.loads((tmp_path/"health.json").read_text())==status
    p=tmp_path/"bad";p.mkdir(mode=0o755)
    with pytest.raises(RobotError):private(p,True)

def test_manifest_duplicate_or_wrong_permissions_rejected(tmp_path):
    tmp_path.chmod(0o700)
    p=tmp_path/"mapping.json"
    p.write_text(json.dumps(MAPPING));p.chmod(0o600)
    assert runner.load_mapping(p)==MAPPING
    p.write_text('{"a":"one","a":"two","b":"three"}')
    with pytest.raises(RobotError,match="manifest_invalid"):runner.load_mapping(p)
    p.write_text(json.dumps(MAPPING));p.chmod(0o644)
    with pytest.raises(RobotError,match="manifest_invalid"):runner.load_mapping(p)

def test_runner_failure_records_error_and_releases_lock(tmp_path,monkeypatch):
    state=tmp_path/"state";profile=tmp_path/"profile";state.mkdir(mode=0o700);profile.mkdir(mode=0o700)
    manifest=tmp_path/"manifest.json";manifest.write_text(json.dumps(MAPPING));manifest.chmod(0o600)
    monkeypatch.setattr(runner,"require_operator",lambda args:None)
    def fail(*_args):raise RobotError("sandbox_unverified")
    monkeypatch.setattr(runner,"browser_read",fail)
    args=["--profile-dir",str(profile),"--state-dir",str(state),"--manifest",str(manifest),"--permit-rendered-read"]
    assert runner.main(args)==2
    status=json.loads((state/"health.json").read_text())
    assert status["status"]=="stopped" and status["error"]=="sandbox_unverified" and "visible_rows" not in status
    fd=local_lock(state);os.close(fd)


def test_browser_overrides_are_secure_and_failed_local_sandbox_never_reads_vendor(monkeypatch,tmp_path):
    import types
    from unittest.mock import Mock,MagicMock
    launch=Mock()
    ctx=MagicMock()
    launch.return_value=ctx
    diag=ctx.new_page.return_value
    diag.locator.return_value.inner_text.return_value="Sandbox not verified"
    manager=MagicMock()
    manager.__enter__.return_value.chromium.launch_persistent_context=launch
    fake=types.ModuleType("playwright.sync_api")
    fake.sync_playwright=lambda:manager
    monkeypatch.setitem(sys.modules,"playwright.sync_api",fake)
    with pytest.raises(RobotError,match="sandbox_unverified"):runner.browser_read(tmp_path,MAPPING)
    launch.assert_called_once_with(str(tmp_path),channel="chrome",headless=False,
        chromium_sandbox=True,ignore_https_errors=False,accept_downloads=False)
    diag.goto.assert_called_once_with("chrome://sandbox",wait_until="domcontentloaded",timeout=15000)
    ctx.close.assert_called_once()


def test_runner_success_prints_only_aggregate_and_systemd_wrapper_is_one_shot(tmp_path,monkeypatch,capsys):
    import subprocess
    state=tmp_path/"state";profile=tmp_path/"profile";state.mkdir(mode=0o700);profile.mkdir(mode=0o700)
    manifest=tmp_path/"manifest.json";manifest.write_text(json.dumps(MAPPING));manifest.chmod(0o600)
    monkeypatch.setattr(runner,"require_operator",lambda args:None)
    monkeypatch.setattr(runner,"clock",lambda:NOW)
    read=Mock(return_value=observation([(123,5)],NOW))
    monkeypatch.setattr(runner,"browser_read",read)
    assert runner.main(["--profile-dir",str(profile),"--state-dir",str(state),"--manifest",str(manifest),"--permit-rendered-read"])==0
    read.assert_called_once_with(profile,MAPPING)
    raw=capsys.readouterr().out
    assert "261224-" not in raw and "visible_rows" in raw
    assert json.loads(raw)["telegram_sent"] is False
    script=Path(__file__).resolve().parents[1]/"deploy/vendor-vps-supervised.sh"
    subprocess.run(["bash","-n",str(script)],check=True)
    text=script.read_text()
    assert "--uid=wokker-browser" in text and "Restart=no" in text and "--pty" in text
    assert "NoNewPrivileges=yes" in text and "RuntimeMaxSec=15min" in text
    assert "--server-submit" not in text and "--watch" not in text


def test_rolling_url_is_moscow_yesterday_today():
    at=datetime(2026,12,24,22,30,tzinfo=timezone.utc)
    assert runner.rolling_url(at)=="https://vendor.yandex.ru/feedback/places?from=2026-12-24&period=day&service=all&to=2026-12-25"

def test_terminal_summary_requires_verified_scope_and_explicit_confirmation(monkeypatch,capsys):
    bad={"verified":False,"missing_expected":1,"extra_selected":1}
    monkeypatch.setattr("builtins.input",Mock(side_effect=AssertionError("mismatch must not prompt to override")))
    with pytest.raises(RobotError,match="point_scope_changed"):runner.approve_summary(bad)
    assert "missing_expected" in capsys.readouterr().out
    monkeypatch.setattr("builtins.input",lambda _: "НЕТ")
    with pytest.raises(RobotError,match="operator_stopped"):runner.approve_summary({"verified":True})
    monkeypatch.setattr("builtins.input",lambda _: "ДА")
    runner.approve_summary({"verified":True})
    monkeypatch.setattr("builtins.input",lambda _: "YES")
    runner.approve_summary({"verified":True})

def test_scope_summary_counts_mismatch_never_applies_or_toggles(monkeypatch):
    from utils import vendor_visible_robot as robot
    from unittest.mock import Mock
    page=Mock()
    chip=Mock(); label=Mock(); apply=Mock()
    label.inner_text.return_value="Выбрано ресторанов 2 / 3"
    monkeypatch.setattr(robot,"_one",lambda loc,code:{"point_chip_unverified":chip,"point_count_unverified":label,"point_apply_missing":apply}[code])
    selector=page.locator.return_value
    selector.evaluate_all.return_value=[{"text":"Воккер Адрес А","checked":True},{"text":"Воккер Адрес Б","checked":False},
        {"text":"Воккер Неизвестный адрес","checked":True}]
    report=Mock()
    with pytest.raises(RobotError,match="point_scope_changed"):robot._scope(page,MAPPING,report)
    report.assert_called_once_with({"verified":False,"expected":2,"selected":2,"available":3,
        "missing_expected":1,"extra_selected":1,"duplicate_selected":0,"rendered_selector_rows":3})
    chip.click.assert_called_once();apply.click.assert_not_called()
    selector.evaluate_all.return_value=[{"text":"Воккер Адрес А","checked":True},{"text":"Воккер Адрес Б","checked":True},
        {"text":"Воккер Неизвестный адрес","checked":False}]
    report.reset_mock()
    robot._scope(page,MAPPING,report)
    assert report.call_args.args[0]["verified"] is True
    apply.click.assert_called_once()
