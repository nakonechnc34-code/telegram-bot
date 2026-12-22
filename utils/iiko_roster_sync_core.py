"""Isolated WOKKER synchronization core; no network or activation on import.

One instance per provider/key budget. The adapter supplies a validated finite
scope, a bounded async fetch, freshly authorized readers, and sanitized rows.
Core never writes customer data or starts background tasks on its own.
"""
import asyncio
from dataclasses import dataclass


@dataclass(frozen=True, repr=False)
class ScopeKey:
    domain: str
    restaurant: str
    date: str
    configuration: str


@dataclass(frozen=True, repr=False)
class Snapshot:
    rows: tuple
    complete: bool


from utils.iiko_roster_sync_budget import Limited,backoff


@dataclass
class Budget:
    """One shared provider/group budget in a single event loop.

    Cross-process leadership is supplied by the production adapter, not by this
    in-memory prototype. All integrations sharing a key must use the same gate.
    """
    next_allowed: float = float('-inf')
    owner: object = None
    failures: int = 0


class Core:
    def __init__(self, now, fetch, keys, fresh=300, retention=900, budget=None):
        keys = tuple(keys)
        if (not 0 < fresh <= retention or not 1 <= len(keys) <= 64
                or any(type(key) is not ScopeKey for key in keys) or len(set(keys)) != len(keys)):
            raise ValueError('Invalid cache scope')
        self.now, self.fetch = now, fetch
        self.fresh, self.retention = fresh, retention
        self.due = dict.fromkeys(keys, float('-inf'))
        self.cache = {}
        self.budget = budget if budget is not None else Budget()
        self.priority_run = 0
        self.task = None
        self.closed = False

    @property
    def global_due(self):
        return self.budget.next_allowed

    def read(self, key, authorize):
        if self.closed or key not in self.due:
            return 'unavailable', None, None
        try:
            if authorize(key) is not True:
                return 'unavailable', None, None
        except Exception:
            return 'unavailable', None, None
        value = self.cache.get(key)
        if value is None:
            return 'unavailable', None, None
        stamp, rows = value
        age = self.now() - stamp
        if age < 0 or age >= self.retention:
            del self.cache[key]
            return 'unavailable', None, None
        return ('fresh' if age < self.fresh else 'stale'), rows, age

    async def step(self, selected=None):
        now = self.now()
        if (self.closed or self.task is not None or self.budget.owner is not None
                or now < self.budget.next_allowed):
            return False
        for key, (stamp, _) in tuple(self.cache.items()):
            if now - stamp >= self.retention:
                del self.cache[key]
        ready = [key for key, due in self.due.items() if due <= now]
        if not ready:
            return False
        # Fill unwarmed scopes before refreshing previously cached ones.
        cold = [key for key in ready if key not in self.cache]
        eligible = cold or ready
        oldest = min(eligible, key=self.due.__getitem__)
        key = selected if selected in eligible and self.priority_run < 2 else oldest
        self.priority_run = self.priority_run + 1 if key != oldest else 0
        self.budget.owner = self
        self.budget.next_allowed, self.due[key] = now + 30, now + 300
        try:
            self.task = asyncio.create_task(self.fetch(key))
            result = await self.task
            if (not self.closed and isinstance(result, Snapshot) and result.complete is True
                    and type(result.rows) is tuple):
                self.cache[key] = (self.now(), result.rows)
                self.budget.failures = 0
        except Limited as error:
            self.budget.failures = min(self.budget.failures + 1, 6)
            hold, retry = backoff(error.retry_after)
            self.budget.next_allowed = float("inf") if hold else max(self.budget.next_allowed,
                self.now() + max(30 * 2**self.budget.failures, retry))
        except (TimeoutError, OSError):
            pass
        except asyncio.CancelledError:
            if not self.closed:
                raise
        finally:
            self.task = None
            if self.budget.owner is self:
                self.budget.owner = None
        return True

    async def close(self):
        self.closed = True
        self.cache.clear()
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
