"""Private, expiring, one-use review handles. Contains no network or disk access.

Kept process-local intentionally: restart/routing to another replica requires a
new explicit review; never degrade to trusting client-supplied identity data.
"""
from dataclasses import dataclass, field
from datetime import datetime
import secrets
from threading import Lock
from time import monotonic
from utils.iiko_roster_link_review import Evidence

_MAX = 128
_TTL = 120


class ReviewHandles:
    def __init__(self, clock=monotonic):
        self._clock=clock
        self._rows={}
        self._lock=Lock()

    def _prune(self, now):
        for token,(until,_) in tuple(self._rows.items()):
            if now>=until: del self._rows[token]

    def put(self, proof):
        if not isinstance(proof,Evidence):
            raise ValueError("invalid proof")
        with self._lock:
            now=self._clock()
            self._prune(now)
            # Refuse overload rather than evict another user's live confirmation.
            if len(self._rows)>=_MAX: return None
            token=secrets.token_urlsafe(32)
            if token in self._rows:return None
            self._rows[token]=(now+_TTL,proof)
            return token

    def take(self, token, *, actor, session_binding, restaurant, worker):
        if not isinstance(token,str) or len(token)!=43: return None
        with self._lock:
            self._prune(self._clock())
            value=self._rows.get(token)
            if value is None: return None
            _,p=value
            if (p.actor_uid!=actor or p.key!=restaurant or p.staff_id!=worker or
                    not secrets.compare_digest(p.session_digest,session_binding)):
                return None
            del self._rows[token]
            return p
