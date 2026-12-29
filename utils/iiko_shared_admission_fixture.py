"""Fixture-only adapter to the internal shared admission engine."""
import os
from utils.stoplists_outbox_fixture import FixtureStore, OutboxError
from utils.iiko_shared_admission_core import Authority, Permit, METHODS, GateCore

FLAG = "WOKKER_IIKO_SHARED_ADMISSION_FIXTURE"

class _Store:
    limits = (5,30,30,10000)
    def __init__(self,store):
        self.fixture = store
    def transaction(self):
        return self.fixture.transaction()

class Gate(GateCore):
    def __init__(self,store):
        if type(store) is not FixtureStore:
            raise OutboxError("fixture_only")
        super().__init__(_Store(store),fixture_only=True,enabled=lambda: os.getenv(FLAG)=="1")
