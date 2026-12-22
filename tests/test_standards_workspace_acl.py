import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from multidict import CIMultiDict
from routes import portal_pilot, portal_sales, portal_session, sales
from routes.portal_control import standards_reports_allowed
from routes import mobile_medbooks

def account(**overrides):
    return {'user_id': 42, 'login': 'synthetic', 'position': '  СПЕЦИАЛИСТ по стандартам ', 'permissions': {}, **overrides}

def test_standards_read_not_legacy(monkeypatch):
    assert portal_sales.sales_allowed(account())
    assert standards_reports_allowed(account())
    assert not sales._sales_allowed(account(is_admin=True, permissions={'sales_access': True}))
    for overrides in ({'position': 'Специалист по стандартам стажёр'}, {'is_fired': True}, {'login': None}, {'position': None}):
        assert not portal_sales.sales_allowed(account(**overrides))
        assert not standards_reports_allowed(account(**overrides))
    monkeypatch.setenv('WOKKER_MOBILE_MEDBOOKS_ENABLED','1')
    assert mobile_medbooks.capability(account()) is None
    assert mobile_medbooks.capability(account(permissions={'mobile_medbooks_network': True})) == 'network_edit'
    assert mobile_medbooks.capability(account(permissions={'mobile_medbooks_network': False})) is None
    assert mobile_medbooks.capability(account(is_fired=True, permissions={'mobile_medbooks_network': True})) is None

def test_standards_portal_header_cannot_enter_legacy_sales(monkeypatch):
    monkeypatch.setattr(portal_pilot, 'primary_enabled', lambda _: True)
    monkeypatch.setattr(portal_session, 'get_portal_session_user', AsyncMock(return_value=account()))
    handled = AsyncMock(side_effect=AssertionError('legacy handler must not run'))
    async def endpoint(request):
        return await handled(request)
    request = SimpleNamespace(headers=CIMultiDict({'X-Wokker-Portal': 'sales'}))
    assert asyncio.run(sales.sales_required(endpoint)(request)).status == 403
    handled.assert_not_awaited()
