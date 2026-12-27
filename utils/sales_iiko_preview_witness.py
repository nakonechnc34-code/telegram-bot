"""DRAFT: observe fully consumed responses from the existing Sales preview parser.

No route/worker imports this module. The caller must pass a trusted, supervised
transport and an already authorized operation. No production default opener or
credentials are provisioned here. Unsupported framing fails closed, not a
reason to retry or weaken the account guard.
"""
from contextlib import contextmanager

from scripts import check_iiko_sales_access as access
from utils import iiko_sales
from utils.sales_iiko_supervised_read import CompleteResponse


class _BodyWitness:
    def __init__(self, response):
        self.response = response
        self.reads = 0
        self.complete = False

    def __getattr__(self, name):
        return getattr(self.response, name)

    def read(self, size):
        self.reads += 1
        value = self.response.read(size)
        # Only an unambiguous bounded Content-Length with no alternate framing
        # or encoding is supported; valid JSON prefix alone is not proof.
        headers = self.response.headers
        lengths = headers.get_all("Content-Length") or []
        raw = lengths[0] if len(lengths) == 1 else ""
        if (self.reads == 1 and type(size) is int and size == access.MAX_RESPONSE + 1
                and type(value) is bytes and 0 < len(value) <= access.MAX_RESPONSE
                and isinstance(raw, str) and raw.isascii() and raw.isdecimal()
                and len(raw) <= 7 and int(raw) == len(value)
                and not headers.get_all("Transfer-Encoding")
                and not headers.get_all("Content-Encoding")
                and self.response.status == 200):
            self.complete = True
        else:
            self.complete = False
        return value


class _PreviewTransport:
    def __init__(self, opener):
        self.opener = opener
        self.started = []
        self.completed = []

    @property
    def iiko_measure_phases(self):
        return getattr(self.opener, "iiko_measure_phases", False)

    @contextmanager
    def open(self, request, timeout):
        path = request.selector
        self.started.append(path)
        # No request or response body, credential, token, or provider result
        # beyond the existing business diagnostic is retained by this witness.
        with self.opener.open(request, timeout=timeout) as response:
            witness = _BodyWitness(response)
            yield witness
        if witness.complete:
            self.completed.append(path)

    def proved(self):
        paths = access.CHECKS
        # Exactly auth, tree, optional cached-columns miss, and the three
        # existing independent closed-day reports. Any failed/retried call,
        # additional endpoint, incomplete body or skipped comparison is unknown.
        expected = [paths[0][0], paths[4][0]]
        reports = [paths[3][0]] * 3
        return self.started == self.completed and self.started in (
            expected + reports, expected + [paths[2][0]] + reports,
        )


def matched_closed_day_response(name, code, day, *, opener=None, enabled=False):
    """Produce a marker only from the actual closed-day check with full witness.

    This is not a public API, account admission, provider permission or runtime
    activation. A caller must wrap the operation in the durable supervisor; no
    marker on a missing or untrusted response, including a semantic mismatch.
    """
    if enabled is not True:
        return None
    if opener is None:
        return None
    transport = _PreviewTransport(opener)
    result = iiko_sales.preview_channel_checks(name, code, day, opener=transport)
    if (transport.proved() and result.get("result") == "matched"
            and result.get("channel_checks") == "matched"
            and result.get("channel_checks_matched_days") == 1
            and result.get("channel_checks_by_day") == {day.isoformat(): "matched"}
            and type(result.get("verified_payment_rows")) is int
            and result["verified_payment_rows"] > 0):
        return CompleteResponse(result)
    return None
