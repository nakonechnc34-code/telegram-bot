from types import SimpleNamespace
from multidict import CIMultiDict
import pytest
from utils.ios_news_pilot_origin import PRODUCTION_HOST, configured_host, same_origin

HOST = "wokker-ios-pilot-sandbox.msk1.amvera.tech"


def request(host, *headers):
    return SimpleNamespace(host=host, headers=CIMultiDict(headers))


def test_mode_switch_never_admits_both_origins():
    assert configured_host({"WOKKER_IOS_PILOT_HOST": HOST}) == PRODUCTION_HOST
    host = configured_host({"WOKKER_IOS_NEWS_STAGING": "1","WOKKER_IOS_PILOT_HOST": HOST})
    assert host == HOST
    assert same_origin(request(host, ("Origin", "https://" + host), ("Sec-Fetch-Site","same-origin")), host)
    assert not same_origin(request(PRODUCTION_HOST, ("Origin", "https://" + PRODUCTION_HOST),
                                   ("X-Forwarded-Host",host)), host)


@pytest.mark.parametrize("bad",["",PRODUCTION_HOST,"*","127.0.0.1",HOST+":443",HOST+"/","https://"+HOST,
                                HOST+".other.tld", HOST+",foo", "wokker-msk.msk1.amvera.tech"])
def test_bad_staging_hostname_fails_closed(bad):
    assert configured_host({"WOKKER_IOS_NEWS_STAGING":"1","WOKKER_IOS_PILOT_HOST":bad}) is None


def test_foreign_duplicate_or_insecure_origin_denied():
    for hdr in [[],[("Origin","http://"+HOST)],[("Origin","https://"+HOST),("Origin","https://"+HOST)],
                [("Origin","https://"+HOST),("Sec-Fetch-Site","same-site")],
                [("Origin","https://"+HOST),("Sec-Fetch-Site","cross-site")]]:
        assert not same_origin(request(HOST, *hdr),HOST)


def test_pilot_runner_off_before_database():
    from unittest.mock import Mock
    from utils.ios_news_pilot_sender import send_pilot
    connect = Mock(side_effect=AssertionError("unexpected DB"))
    pool = Mock(side_effect=AssertionError("unexpected network"))
    assert send_pilot(connect, {}, pool_factory=pool) is None
    assert send_pilot(connect, {"WOKKER_IOS_NEWS_STAGING":"1","WOKKER_IOS_PILOT_HOST":PRODUCTION_HOST,
                                "WOKKER_IOS_NEWS_ENROLLMENT":"1","WOKKER_IOS_NEWS_SENDER":"1"},
                      pool_factory=pool) is None
    connect.assert_not_called()
    pool.assert_not_called()


def test_pilot_runner_checks_connection_identity_and_waits_for_commit(monkeypatch):
    from contextlib import contextmanager
    from unittest.mock import MagicMock, Mock
    from utils import ios_news_pilot_sender as pilot
    env={"WOKKER_IOS_NEWS_STAGING":"1","WOKKER_IOS_PILOT_HOST":HOST,
         "WOKKER_IOS_NEWS_ENROLLMENT":"1","WOKKER_IOS_NEWS_SENDER":"1",
         "WOKKER_IOS_NEWS_PRIVATE_PEM":"fixture"}
    monkeypatch.setattr(pilot,"build_vapid",lambda *a: object())
    pool=Mock(side_effect=AssertionError("unexpected network"))
    cur=MagicMock()
    conn=MagicMock()
    conn.cursor.return_value.__enter__.return_value=cur
    @contextmanager
    def connect():
        yield conn
    cur.fetchone.return_value=("postgres","wokker_ios_pilot_sender")
    assert pilot.send_pilot(connect,env,pool_factory=pool) is None
    assert cur.execute.call_count==1

    @contextmanager
    def lost_commit():
        yield conn
        raise RuntimeError("no commit confirmation")

    cur.fetchone.side_effect=[("wokker_ios_pilot","wokker_ios_pilot_sender"),
                             ("https://fixture.push.apple.com/pilot","keys","auth")]
    with pytest.raises(RuntimeError,match="commit"):
        pilot.send_pilot(lost_commit,env,pool_factory=pool)
    pool.assert_not_called()
