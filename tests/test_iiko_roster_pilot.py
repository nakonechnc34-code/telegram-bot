import asyncio
from datetime import datetime, timedelta, timezone
import json

import pytest

from utils.iiko_roster_pilot import read_pilot_attendance

NOW = datetime(2026, 12, 21, 8, 30, tzinfo=timezone.utc)
ROOT = "https://api-ru.iiko.services"


def uid(n):
    return f"00000000-0000-4000-8000-{n:012x}"


CFG = {"source": "iiko_cloud_attendance", "restaurant_key": "alpha", "organization_id": uid(1),
       "employee_id": uid(2), "attendance_type_id": uid(3), "wokker_user_id": 41, "date": "2026-12-21"}
ENV = {"WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED": "1",
       "WOKKER_IIKO_ROSTER_ATTENDANCE_PILOT": json.dumps(CFG),
       "WOKKER_IIKO_ROSTER_ATTENDANCE_APP_ID": "test-app-id",
       "WOKKER_IIKO_ROSTER_ATTENDANCE_CLIENT_SECRET": "test-client-secret",
       "WOKKER_IIKO_ROSTER_ATTENDANCE_API_KEY": "test-organization-key"}


class FakeResponse:
    def __init__(self, value, status=200, encoding=None, retry_after=None):
        self.data = value if isinstance(value, bytes) else json.dumps(value).encode("utf-8")
        self.status = status
        self.content_type = "application/json"
        self.headers = type("Headers", (), {"getall": lambda _s, key, default: ([retry_after] if retry_after is not None else default) if key == "Retry-After" else ([encoding] if encoding else default)})()
        self.content = self

    async def iter_chunked(self, size):
        for start in range(0, len(self.data), size):
            yield self.data[start:start+size]

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_ex):
        return False


class FakeSession:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []
        self.config = {}

    def __call__(self, **options):
        self.config = options
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_ex):
        return False

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return next(self.responses)


def resolve(session, *, env=ENV, restaurant="alpha", employee=41, now=NOW):
    return asyncio.run(read_pilot_attendance(
        restaurant_key=restaurant, employee_user_id=employee, environ=env,
        clock=lambda: now, _session_factory=session,
    ))


def auth():
    return FakeResponse({"token": "synthetic.Iiko.Token"})


def page(items=(), *, offset=0, total=None):
    return FakeResponse({"totalCount": len(items) if total is None else total, "offset": offset, "items": list(items)})


def attendance(n=10, **extra):
    return {"id": uid(n), "organizationId": CFG["organization_id"], "employeeId": CFG["employee_id"],
            "attendanceTypeId": CFG["attendance_type_id"], "startAt": "2026-12-21T11:25:00+03:00",
            "endAt": None, "isClosed": False, "name": "ignore", "paymentDetails": {"ignore": True}, **extra}


def test_valid_empty_and_its_freshness_have_distinct_state():
    session = FakeSession(auth(), page())
    snapshot = resolve(session)
    assert snapshot is not None
    assert snapshot.rows == ()
    assert snapshot.state(NOW) == "empty"
    assert snapshot.state(NOW + timedelta(minutes=5)) == "unavailable"
    assert snapshot.state(NOW - timedelta(seconds=1)) == "unavailable"
    assert snapshot.state(NOW + timedelta(days=1)) == "unavailable"
    assert "test-client-secret" not in repr(snapshot)
    assert session.config["trust_env"] is False
    assert session.config["auto_decompress"] is False


def test_only_literal_tls_operations_no_payment_no_mutation_and_bounded_body():
    session = FakeSession(auth(), page([attendance()]))
    snapshot = resolve(session)
    assert snapshot.state(NOW) == "ready"
    assert len(snapshot.rows) == 1
    assert set(snapshot.rows[0]) == {
        "id", "employeeId", "organizationId", "attendanceTypeId", "startAt", "endAt", "isClosed"
    }
    assert snapshot.rows[0]["endAt"] is None
    token_call, query = session.calls
    assert token_call[0] == ROOT + "/api/v2/access_token" and query[0] == ROOT + "/api/employees/v1/attendance/list"
    assert all(call[1]["allow_redirects"] is False for call in session.calls)
    assert "Authorization" not in token_call[1]["headers"]
    assert query[1]["headers"]["Authorization"].startswith("Bearer ")
    assert query[1]["json"] == {
        "organizationId": uid(1), "employeeIds": [uid(2)], "attendanceTypeIds": [uid(3)],
        "startAt": "2026-12-21T00:00:00+03:00", "endAt": "2026-12-21T23:59:59+03:00",
        "offset": 0, "limit": 25,
    }


@pytest.mark.parametrize("env_patch,restaurant,employee,day_delta", [
    ({"WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED": "0"}, "alpha", 41, 0),
    ({}, "other", 41, 0), ({}, "alpha", 42, 0), ({}, "alpha", 41, 1),
    ({"WOKKER_IIKO_ROSTER_ATTENDANCE_API_KEY": "", "IIKO_API_KEY": "never-fallback"}, "alpha", 41, 0),
    ({"WOKKER_IIKO_ROSTER_ATTENDANCE_PILOT": json.dumps(CFG | {"source": "sales"})}, "alpha", 41, 0),
    ({"WOKKER_IIKO_ROSTER_ATTENDANCE_PILOT": json.dumps(CFG | {"organization_id": "unmapped"})}, "alpha", 41, 0),
])
def test_bad_or_off_scope_never_opens_network(env_patch, restaurant, employee, day_delta):
    session = FakeSession()
    assert resolve(session, env=ENV | env_patch, restaurant=restaurant,
                   employee=employee, now=NOW + timedelta(days=day_delta)) is None
    assert session.config == {}
    assert session.calls == []


@pytest.mark.parametrize("response", [
    FakeResponse({}, status=302), FakeResponse({}, status=429), FakeResponse({}, encoding="gzip"),
    FakeResponse(b'{"token":"one","token":"two"}'), FakeResponse(b"x" * (193 * 1024)),
])
def test_failed_auth_does_not_retry_or_end_up_as_empty(response):
    session = FakeSession(response)
    assert resolve(session) is None
    assert len(session.calls) == 1


@pytest.mark.parametrize("responses", [
    (page([], total=1),), (page([], offset=1),), (page([], total=101),),
    (page([attendance(employeeId=uid(99))]),), (page([attendance(organizationId=uid(99))]),),
    (page([attendance(attendanceTypeId=uid(99))]),), (page([attendance(isDeleted=True)]),),
    (page([attendance(startAt="2026-12-21T11:35:00+03:00")]),),
    (page([attendance(startAt="2026-12-21T11:00:00")]),),
    (page([attendance(isClosed=True)]),),
    (page([attendance()], total=2), page([attendance()], offset=1, total=2)),
    (page([attendance()], total=2), page([attendance(11)], offset=1, total=3)),
])
def test_invalid_or_partial_page_never_emits_an_empty_or_partial_snapshot(responses):
    assert resolve(FakeSession(auth(), *responses)) is None


def test_valid_pagination_carries_fixed_offset_and_full_rows_only():
    first = [attendance(n) for n in range(100, 125)]
    session = FakeSession(auth(), page(first, total=26), page([attendance(125)], offset=25, total=26))
    snapshot = resolve(session)
    assert snapshot.state(NOW) == "ready"
    assert len(snapshot.rows) == 26
    assert [query[1]["json"]["offset"] for query in session.calls[1:]] == [0, 25]


def _network_env(restaurants=None, **extra):
    restaurants = restaurants if restaurants is not None else [
        {"restaurant_key":"alpha","organization_id":uid(1),"attendance_type_ids":[uid(3)],
         "employees":[{"wokker_user_id":41,"iiko_employee_id":uid(2)},
                      {"wokker_user_id":42,"iiko_employee_id":uid(4)}]},
        {"restaurant_key":"beta","organization_id":uid(5),"attendance_type_ids":[uid(6)],
         "employees":[{"wokker_user_id":43,"iiko_employee_id":uid(7)}]},
    ]
    mapping = {"version":1,"source":"iiko_cloud_attendance","valid_from":"2026-12-20",
               "valid_until":"2026-12-31","restaurants":restaurants,**extra}
    return ENV | {"WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED":"1",
                  "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP":json.dumps(mapping)}


def test_network_queries_exactly_one_point_and_only_authorized_mapped_users():
    from utils.iiko_roster_network import read_network_attendance

    session = FakeSession(auth(), page([attendance()]))
    snapshot = asyncio.run(read_network_attendance(
        restaurant_key="alpha", authorized_user_ids=(41,), environ=_network_env(),
        clock=lambda: NOW, _session_factory=session,
    ))
    assert snapshot.state(NOW) == "ready"
    assert len(session.calls) == 2
    body = session.calls[1][1]["json"]
    assert body["organizationId"] == uid(1)
    assert body["employeeIds"] == [uid(2)]
    assert body["attendanceTypeIds"] == [uid(3)]


def test_network_never_falls_back_to_other_points_or_unverified_mappings():
    from utils.iiko_roster_network import load_network_point, read_network_attendance

    for restaurant, users, environment in [
        ("other",(41,),_network_env()), ("alpha",(43,),_network_env()),
        ("alpha",(41,41),_network_env()), ("alpha",(41,),_network_env(valid_until="2026-12-20")),
        ("alpha",(41,),_network_env(valid_until="2027-12-20")),
        ("alpha",(41,),_network_env()|{"WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED":"0"}),
    ]:
        session = FakeSession()
        result = asyncio.run(read_network_attendance(
            restaurant_key=restaurant, authorized_user_ids=users, environ=environment,
            clock=lambda: NOW, _session_factory=session,
        ))
        assert result is None and not session.calls and not session.config
    payload=json.loads(_network_env()["WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP"])
    payload["restaurants"][1]["organization_id"]=uid(1)
    assert load_network_point("alpha", NOW, _network_env(payload["restaurants"])) is None
    payload["restaurants"][1]["organization_id"]=uid(5)
    payload["restaurants"][1]["employees"][0]["wokker_user_id"]=41
    assert load_network_point("alpha", NOW, _network_env(payload["restaurants"])) is None


def test_network_rejects_foreign_rows_and_accepts_fresh_valid_empty():
    from utils.iiko_roster_network import read_network_attendance

    def request(response):
        session=FakeSession(auth(), response)
        return asyncio.run(read_network_attendance(
            restaurant_key="alpha", authorized_user_ids=(41,), environ=_network_env(),
            clock=lambda: NOW, _session_factory=session,
        ))
    assert request(page([attendance(employeeId=uid(4))])) is None
    assert request(page([attendance(organizationId=uid(5))])) is None
    assert request(page()).state(NOW) == "empty"


def test_network_protected_base64_env_matches_plain_and_rejects_bad_config():
    import base64

    from utils.iiko_roster_network import load_network_point, read_network_attendance

    plain_key = "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP"
    safe_key = plain_key + "_B64"
    plain = _network_env()
    # UTF-8 round trip; ASCII JSON for this case would miss a decoding regression.
    mapping = json.loads(plain[plain_key])
    mapping["restaurants"][0]["restaurant_key"] = "альфа"
    plain[plain_key] = json.dumps(mapping, ensure_ascii=False)
    safe = plain.copy()
    raw = safe.pop(plain_key).encode("utf-8")
    safe[safe_key] = base64.b64encode(raw).decode("ascii")
    assert load_network_point("альфа", NOW, safe) == load_network_point("альфа", NOW, plain)
    assert load_network_point("альфа", NOW, safe) is not None
    assert load_network_point("beta", NOW, safe) == load_network_point("beta", NOW, plain)
    assert load_network_point("other", NOW, safe) is None
    for bad_value in ("", "!!!!", "Zg", "Zh==", safe[safe_key]+chr(10),
                      base64.b64encode(bytes((255,))).decode("ascii"),
                      base64.b64encode(b"1" * (512 * 1024 + 1)).decode("ascii"),
                      base64.b64encode(b'{"version":1,"version":1}').decode("ascii")):
        assert load_network_point("альфа", NOW, safe | {safe_key:bad_value}) is None
    for ambiguous in (plain | safe, safe | {plain_key:"malformed"}, plain | {safe_key:"!"}):
        session = FakeSession()
        result = asyncio.run(read_network_attendance(
            restaurant_key="альфа", authorized_user_ids=(41,), environ=ambiguous,
            clock=lambda: NOW, _session_factory=session,
        ))
        assert result is None and not session.calls and not session.config
    assert load_network_point("альфа", NOW, safe | {"WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED":"0"}) is None
    session = FakeSession(auth(), page([]))
    result = asyncio.run(read_network_attendance(
        restaurant_key="альфа", authorized_user_ids=(41,), environ=safe,
        clock=lambda: NOW, _session_factory=session,
    ))
    assert result.state(NOW) == "empty"
    assert session.calls[1][1]["json"]["employeeIds"] == [uid(2)]


def test_network_protected_gzip_base64_reuses_scope_and_rejects_bad_streams():
    import base64
    import gzip

    from utils.iiko_roster_network import load_network_point, read_network_attendance

    plain_key = "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP"
    safe_key = plain_key + "_B64"
    gzip_key = plain_key + "_GZIP_B64"
    plain = _network_env()
    doc = json.loads(plain[plain_key])
    doc["restaurants"][0]["restaurant_key"] = "альфа"
    plain[plain_key] = json.dumps(doc, ensure_ascii=False)
    compressed_env = plain.copy()
    raw = compressed_env.pop(plain_key).encode("utf-8")
    compressed = gzip.compress(raw, mtime=0)

    def wire(value):
        return base64.b64encode(value).decode("ascii")

    compressed_env[gzip_key] = wire(compressed)
    expected = load_network_point("альфа", NOW, plain)
    assert expected is not None
    assert load_network_point("альфа", NOW, compressed_env) == expected
    assert load_network_point("other", NOW, compressed_env) is None
    assert load_network_point("альфа", NOW, compressed_env | {
        "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED":"0"}) is None

    invalid_streams = (compressed[:-1], compressed + b"X", compressed + gzip.compress(b""),
                       compressed[:-8] + bytes(8), gzip.compress(b"1"*(512*1024+1)),
                       gzip.compress(bytes((255,))), gzip.compress(b'{"version":1,"version":1}'),
                       b"not-gzip", raw, b"x"*(512*1024+1025))
    for value in invalid_streams:
        assert load_network_point("альфа", NOW, compressed_env | {gzip_key:wire(value)}) is None
    for value in ("", "!!!!", wire(compressed) + chr(10)):
        assert load_network_point("альфа", NOW, compressed_env | {gzip_key:value}) is None
    ambiguous = (compressed_env | plain, compressed_env | {plain_key:"malformed"},
                 compressed_env | {safe_key:wire(raw + b" ")}, compressed_env | {safe_key:False})
    for env in ambiguous:
        session = FakeSession()
        result = asyncio.run(read_network_attendance(
            restaurant_key="альфа", authorized_user_ids=(41,), environ=env, clock=lambda: NOW,
            _session_factory=session,
        ))
        assert result is None and not session.calls and not session.config

    session = FakeSession(auth(), page([]))
    result = asyncio.run(read_network_attendance(
        restaurant_key="альфа", authorized_user_ids=(41,), environ=compressed_env, clock=lambda: NOW,
        _session_factory=session,
    ))
    assert result.state(NOW) == "empty"
    assert session.calls[1][1]["json"]["employeeIds"] == [uid(2)]

def test_network_loader_reports_only_safe_configuration_reasons():
    from utils.iiko_roster_network import load_network_point

    key = "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP"
    enabled = "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED"
    secret = "WOKKER_IIKO_ROSTER_ATTENDANCE_CLIENT_SECRET"
    diagnostics = []
    missing = _network_env()
    missing.pop(key)
    cases = (
        ("alpha", missing | {enabled:"0"}, "network_disabled"),
        ("alpha", missing, "map_missing"),
        ("alpha", _network_env() | {key + "_B64":"!"}, "map_conflict_raw_b64"),
        ("alpha", missing | {key:False}, "map_value_type_invalid_raw"),
        ("alpha", missing | {key + "_GZIP_B64":"!"}, "map_encoding_invalid"),
        ("alpha", _network_env() | {key:"{"}, "map_schema_invalid"),
        ("alpha", _network_env(valid_until="2026-12-20"), "map_window_invalid"),
        ("ALPHA", _network_env(), "point_unmapped"),
        ("alpha", _network_env() | {secret:" value with whitespace"}, "credentials_invalid"),
    )
    for restaurant, env, reason in cases:
        diagnostics.clear()
        assert load_network_point(restaurant, NOW, env, diagnostic=diagnostics.append) is None
        assert diagnostics == [reason]
    diagnostics.clear()
    assert load_network_point("alpha", NOW, _network_env(), diagnostic=diagnostics.append) is not None
    assert diagnostics == []


def test_network_ignores_only_blank_map_shadows_and_identifies_formats():
    import base64
    import gzip

    from utils.iiko_roster_network import load_network_point, read_network_attendance

    raw_key = "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP"
    b64_key = raw_key + "_B64"
    gzip_key = raw_key + "_GZIP_B64"
    plain = _network_env()
    raw = plain[raw_key].encode()
    encoded = base64.b64encode(gzip.compress(raw, mtime=0)).decode()
    env = plain | {raw_key:chr(9), b64_key:"", gzip_key:encoded}
    expected = load_network_point("alpha", NOW, plain)
    codes = []
    assert load_network_point("alpha", NOW, env, diagnostic=codes.append) == expected
    assert codes == ["map_blank_raw", "map_blank_b64"]
    for patch, reasons in (
        ({raw_key:"{}", b64_key:"bad"}, ["map_conflict_raw_b64_gzip_b64"]),
        ({raw_key:"{}", b64_key:""}, ["map_blank_b64", "map_conflict_raw_gzip_b64"]),
        ({gzip_key:" "+encoded}, ["map_blank_raw", "map_blank_b64", "map_encoding_invalid"]),
        ({gzip_key:""}, ["map_blank_raw", "map_blank_b64", "map_blank_gzip_b64", "map_missing"]),
        ({gzip_key:None}, ["map_blank_raw", "map_blank_b64", "map_value_type_invalid_gzip_b64"]),
    ):
        rejected = env | patch
        codes.clear()
        assert load_network_point("alpha", NOW, rejected, diagnostic=codes.append) is None
        assert codes == reasons
        session = FakeSession()
        result = asyncio.run(read_network_attendance(
            restaurant_key="alpha", authorized_user_ids=(41,), environ=rejected, clock=lambda: NOW,
            _session_factory=session,
        ))
        assert result is None and not session.calls and not session.config


def test_network_accepts_only_byte_identical_valid_b64_gzip_pair():
    import base64
    import gzip

    from utils.iiko_roster_network import load_network_point, read_network_attendance

    raw_key = "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP"
    b64_key = raw_key + "_B64"
    gzip_key = raw_key + "_GZIP_B64"
    plain = _network_env()
    raw = plain[raw_key].encode()
    env = plain.copy()
    env.pop(raw_key)

    def wire(value):
        return base64.b64encode(value).decode()

    zipped = gzip.compress(raw, mtime=0)
    pair = env | {b64_key:wire(raw), gzip_key:wire(zipped)}
    notes = []
    assert load_network_point("alpha", NOW, pair, diagnostic=notes.append) == load_network_point("alpha", NOW, plain)
    assert notes == ["map_duplicate_identical"]
    scenarios = (
        ({b64_key:wire(raw + b" ")}, "map_conflict_b64_gzip_b64"),
        ({b64_key:"!!!"}, "map_conflict_b64_gzip_b64"),
        ({gzip_key:wire(zipped[:-1])}, "map_conflict_b64_gzip_b64"),
        ({gzip_key:wire(zipped + gzip.compress(b""))}, "map_conflict_b64_gzip_b64"),
        ({gzip_key:wire(gzip.compress(b"z" * (512 * 1024 + 1)))}, "map_conflict_b64_gzip_b64"),
        ({b64_key:wire(bytes((255,))), gzip_key:wire(gzip.compress(bytes((255,))))}, "map_conflict_b64_gzip_b64"),
        ({b64_key:wire(b"{}"), gzip_key:wire(gzip.compress(b"{}"))}, "map_schema_invalid"),
        ({raw_key:plain[raw_key]}, "map_conflict_raw_b64_gzip_b64"),
    )
    for patch, reason in scenarios:
        rejected = pair | patch
        notes.clear()
        assert load_network_point("alpha", NOW, rejected, diagnostic=notes.append) is None
        assert notes == [reason]
        session = FakeSession()
        result = asyncio.run(read_network_attendance(
            restaurant_key="alpha", authorized_user_ids=(41,), environ=rejected, clock=lambda: NOW,
            _session_factory=session,
        ))
        assert result is None and not session.calls and not session.config
    session = FakeSession(auth(), page([]))
    result = asyncio.run(read_network_attendance(
        restaurant_key="alpha", authorized_user_ids=(41,), environ=pair, clock=lambda: NOW,
        _session_factory=session,
    ))
    assert result.state(NOW) == "empty"
    assert session.calls[1][1]["json"]["employeeIds"] == [uid(2)]


def test_network_history_uses_exact_selected_day_bounds_and_real_freshness():
    from utils.iiko_roster_network import load_network_point, read_network_attendance

    selected = NOW.date()
    tomorrow = NOW + timedelta(days=1)
    env = _network_env()
    session = FakeSession(auth(), page([attendance()]))
    snapshot = asyncio.run(read_network_attendance(
        restaurant_key="alpha", authorized_user_ids=(41,), environ=env,
        clock=lambda: tomorrow, _session_factory=session, attendance_date=selected,
    ))
    assert snapshot.date == selected and snapshot.fetched_at == tomorrow
    assert snapshot.state(tomorrow) == "ready"
    assert snapshot.state(tomorrow + timedelta(days=1)) == "unavailable"
    body = session.calls[1][1]["json"]
    assert body["startAt"] == "2026-12-21T00:00:00+03:00"
    assert body["endAt"] == "2026-12-21T23:59:59+03:00"
    assert "isClosed" not in body and body["employeeIds"] == [uid(2)]
    assert load_network_point("alpha", tomorrow, env, attendance_date=tomorrow.date()+timedelta(days=1)) is None
    assert load_network_point("alpha", NOW+timedelta(days=8), env, attendance_date=selected) is None
    assert load_network_point("alpha", tomorrow, _network_env(valid_until="2026-12-21"),
                              attendance_date=selected) is None
    out_of_day = FakeSession(auth(), page([attendance(startAt="2026-12-22T11:28:00+03:00")]))
    result = asyncio.run(read_network_attendance(
        restaurant_key="alpha", authorized_user_ids=(41,), environ=env, clock=lambda: tomorrow,
        _session_factory=out_of_day, attendance_date=selected,
    ))
    assert result is None


def test_expected_point_prevents_provider_call_after_config_change():
    from dataclasses import replace
    from utils.iiko_roster_network import load_network_point, read_network_attendance
    env = _network_env()
    point = load_network_point("alpha", NOW, env)
    assert point.valid_through is not None
    blocked = FakeSession()
    response = asyncio.run(read_network_attendance(
        restaurant_key="alpha", authorized_user_ids=(41,), environ=env,
        expected_point=replace(point,api_key="different-synthetic-key"),
        clock=lambda: NOW, _session_factory=blocked,
    ))
    assert response is None and not blocked.calls and not blocked.config
    session = FakeSession(auth(), page([]))
    response = asyncio.run(read_network_attendance(
        restaurant_key="alpha", authorized_user_ids=(41,), environ=env,
        expected_point=point, clock=lambda: NOW, _session_factory=session,
    ))
    assert response.state(NOW) == "empty"

def test_network_propagates_429_only_on_explicit_operation_admission():
    from utils.iiko_roster_network import read_network_attendance
    from utils.iiko_roster_pilot import RosterLimited
    for auth_limited in (True,False):
        def fake():
            limited=FakeResponse({},status=429,retry_after="120")
            return FakeSession(limited) if auth_limited else FakeSession(auth(),limited)
        session=fake()
        assert asyncio.run(read_network_attendance(
            restaurant_key="alpha",authorized_user_ids=(41,),environ=_network_env(),clock=lambda:NOW,
            _session_factory=session)) is None
        session=fake()
        with pytest.raises(RosterLimited) as result:
            asyncio.run(read_network_attendance(
                restaurant_key="alpha",authorized_user_ids=(41,),environ=_network_env(),clock=lambda:NOW,
                _session_factory=session,propagate_limits=True))
        assert result.value.retry_after==120
        assert len(session.calls)==(1 if auth_limited else 2)
