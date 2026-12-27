"""Explicit bounded standing order authority; never renew provider permission.

The immutable authority and the existing short mTLS/proof/claim leases are
different. This module has no browser, network, database or dispatch access.
"""
from datetime import timedelta
from hashlib import sha256
import os
import re
from uuid import UUID

PREFIX="WOKKER_VENDOR_PERIODIC_"
FLAG=PREFIX+"ORDER_STANDING"
SCOPE_SHA=PREFIX+"ORDER_SCOPE_SHA"
ROUTE_SHA=PREFIX+"ORDER_ROUTE_SHA"
VERSION="wokker-vendor-order-alert-standing-v1"
SCOPE="periodic_visible_order_alerts"
LEASE_SECONDS=300
MAX_STANDING=timedelta(days=31)
MAX_ORDINARY=timedelta(days=1)
INCOMPATIBLE=(PREFIX+"CUTOVER_PROOF",PREFIX+"RECOVERY_MAILBOX",PREFIX+"GROUP_RECOVERY",
              "WOKKER_VENDOR_CUTOVER_RECOVERY_READ","WOKKER_VENDOR_CUTOVER_RECOVERY_SEND",
              PREFIX+"AUTO_DISPATCH")


def enabled(env=None):
    e=os.environ if env is None else env
    flag=e.get(FLAG)
    if flag not in (None,"","0","1"):raise ValueError("invalid_standing_mode")
    if flag!="1":return False
    if e.get(PREFIX+"PARTIAL_PROOF")!="1" or any(e.get(k)=="1" for k in INCOMPATIBLE):
        raise ValueError("standing_scope_incompatible")
    return True


def window(start,end,stamp,standing):
    return start<=stamp<end and end-start<=(MAX_STANDING if standing else MAX_ORDINARY)


def expected_route(env=None):
    e=os.environ if env is None else env
    value=e.get(ROUTE_SHA)
    if type(value) is not str or not re.fullmatch(r"[0-9a-f]{64}",value):
        raise ValueError("invalid_standing_route")
    return value


def effective_epoch(scope_sha,route_sha):
    """Domain-separated UUID tied to every byte of the immutable root grant.

    Derived identifier is not authority: the actual root file, base grant,
    provider permission, exact mTLS peer and owner/route gates are still needed.
    Any byte change creates a different epoch, not an extension of old proof.
    """
    if any(type(x) is not str or not re.fullmatch(r"[0-9a-f]{64}",x) for x in (scope_sha,route_sha)):
        raise ValueError("invalid_standing_digest")
    value=sha256(b"wokker-vendor-order-standing-epoch-v1\x00"+bytes.fromhex(scope_sha)+bytes.fromhex(route_sha)).digest()
    return str(UUID(bytes=value[:16],version=5))
