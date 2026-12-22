"""Network reader reuses only a bounded token for the exact credential tuple."""
import asyncio
from dataclasses import replace
from datetime import datetime, timezone

import pytest
from utils import iiko_roster_network as network


def test_cached_token_expiry_credentials_and_failed_read(monkeypatch):
    async def exercise():
        tick = [1.0]
        auth_calls = []
        attendance_calls = []
        failure = [False]
        now = datetime(2026, 12, 22, 8, tzinfo=timezone.utc)
        point = network.NetworkPoint('alpha', 'org', ('type',), ((1, 'employee'),),
                                     now.date(), 'dummy-app', 'dummy-secret', 'dummy-key')
        monkeypatch.setattr(network, 'monotonic', lambda: tick[0])
        monkeypatch.setattr(network, '_access_cache', None)

        async def post(session, path, body, token=None):
            if path == network._TOKEN_PATH:
                auth_calls.append(body)
                return {'token': 'mock-' + str(len(auth_calls))}
            assert path == network._ATTENDANCE_PATH
            attendance_calls.append(token)
            if failure[0]:
                raise ValueError('synthetic unavailable')
            return {'totalCount':0, 'offset':0, 'items':[]}

        monkeypatch.setattr(network, '_json_post', post)

        async def read(selected):
            return await network._read(None, selected, lambda: now, now.date(), reuse=True)

        await read(point)
        await read(point)
        assert len(auth_calls) == 1 and attendance_calls == ['mock-1', 'mock-1']
        tick[0] += network._ACCESS_TTL
        await read(point)
        assert len(auth_calls) == 2
        for field in ('app_id', 'client_secret', 'api_key'):
            changed = replace(point, **{field:'different'})
            await read(changed)
            point = changed
        assert len(auth_calls) == 5
        failure[0] = True
        with pytest.raises(ValueError):
            await read(point)
        assert len(auth_calls) == 5 and network._access_cache is None
        failure[0] = False
        await read(point)
        assert len(auth_calls) == 6 and attendance_calls[-1] == 'mock-6'

    asyncio.run(exercise())
