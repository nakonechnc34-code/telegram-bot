"""Read the exact, server-owned v1 map without exposing it to clients.

This is input for optional, same-home review only. It never writes an overlay.
"""
from dataclasses import dataclass, field
import json
import os

from utils import iiko_roster_network as network
from utils.iiko_roster_pilot import _unique_pairs
from utils.iiko_roster_link_review import Base
from datetime import date
import re


@dataclass(frozen=True, repr=False)
class BaseAuthority:
    point: network.NetworkPoint
    base: Base = field(repr=False)
    local_ids: frozenset[int] = field(repr=False)
    remote_ids: frozenset[str] = field(repr=False)

    def collision(self, uid, remote_id):
        return uid in self.local_ids or remote_id in self.remote_ids


def current(key, observed_at, *, environ=None):
    e=os.environ if environ is None else environ
    # Freeze all source inputs for this verification. Do not mix generations when
    # the process environment changes or a legacy encoding shadows the new one.
    fields=("WOKKER_IIKO_ROSTER_LINK_BASE_GENERATION",network._ENABLED,network._MAP,network._MAP_B64,network._MAP_GZIP_B64,
            *(network._PREFIX+x for x in ("APP_ID","CLIENT_SECRET","API_KEY")))
    env={k:e[k] for k in fields if k in e}
    generation=env.get("WOKKER_IIKO_ROSTER_LINK_BASE_GENERATION","")
    if not re.fullmatch(r"[1-9][0-9]{0,15}",generation): return None
    pt=network.load_network_point(key,observed_at,env)
    if pt is None: return None
    source,_ignored,error=network._map_source(env)
    if error=="map_conflict_b64_gzip_b64":
        # load_network_point proved identical decoded bytes. Never choose on divergence.
        source=network._MAP_B64
    elif error is not None: return None
    raw=network._map_text(env,source)
    doc=json.loads(raw,object_pairs_hook=_unique_pairs)
    local=set(); remote=set()
    for restaurant in doc["restaurants"]:
        for link in restaurant["employees"]:
            local.add(link["wokker_user_id"])
            remote.add(network._identifier(link["iiko_employee_id"]))
    base=Base(date.fromisoformat(doc["valid_from"]),date.fromisoformat(doc["valid_until"]),
              tuple((r["restaurant_key"],network._identifier(r["organization_id"]),
                     tuple(network._identifier(k) for k in r["attendance_type_ids"]),
                     tuple((w["wokker_user_id"],network._identifier(w["iiko_employee_id"])) for w in r["employees"]))
                    for r in doc["restaurants"]),generation)
    return BaseAuthority(pt,base,frozenset(local),frozenset(remote))
