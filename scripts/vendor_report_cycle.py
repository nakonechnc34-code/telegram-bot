"""One-shot report pipeline; no live source/scheduler implementation.

The caller supplies separately approved visible capture and write-only receiver
ports, a verified authority reader, and a private durable claim directory. The
separate vendor_report_receiver module implements the strictly scoped HTTPS
port; this pipeline does not commission it or obtain any credentials.
The checked-in code does not invoke this module or enable an order reader.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, time
from hashlib import sha256
import json
import os
import re
import stat
from uuid import UUID

from scripts import vendor_report_preflight as prep
from utils import yandex_collector_contract as c

FLAG = "WOKKER_VENDOR_REPORT_CAPTURE"
KINDS = {"ratings": "vendor_ratings", "digest": "vendor_digest"}


class SourceStopped(OSError):
    pass


@dataclass(frozen=True)
class Authority:
    # Must be read from independently approved, protected operator authority.
    # This object is not proof of provider authorization by itself.
    schedule_id: str
    mapping_sha256: str
    grant_sha256: str
    not_before: datetime
    until: datetime
    scope: str = "vendor_all_report_visible_capture_and_transfer"


def mapping_digest(mapping):
    if c.manifest_keys(mapping) != prep.NETWORK:
        raise ValueError("invalid_scope")
    if any(v != v.strip() or len(v) < 5 or any(x in v for x in ("@", "http:", "https:", "<", ">"))
           for v in mapping.values()):
        raise ValueError("invalid_mapping")
    return sha256(json.dumps(mapping, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":")).encode()).hexdigest()


def slot(stamp, kind):
    if kind not in KINDS or not isinstance(stamp, datetime) or stamp.tzinfo is None:
        raise ValueError("invalid_slot")
    local = stamp.astimezone(c.MOSCOW)
    if local.weekday() not in prep.PERIODS:
        raise ValueError("invalid_slot")
    # Capture window, not the Telegram sender schedule.
    # Independent slots do not expand the source polling rate.
    start, end = ((time(14, 30), time(14, 40)) if kind == "ratings"
                  else (time(14, 40), time(14, 50)))
    if not start <= local.time() < end:
        raise ValueError("invalid_slot")
    day = local.date()
    return day, ((day - timedelta(days=prep.PERIODS[day.weekday()])).isoformat(),
                 (day - timedelta(days=1)).isoformat())


def claim_once(directory, day, kind):
    """Durably reserve a single attempt by report date/kind, even after restart.

    Only a pre-provisioned uid-owned 0700 directory is accepted; no path data
    from the provider. Never clear a claim on failure or uncertainty.
    """
    if kind not in KINDS and kind != "source-stop":
        raise ValueError("invalid_slot")
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise OSError("private_claim_directory_required")
        if kind != "source-stop":
            try:
                os.stat("source-stop.claim", dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise SourceStopped("source_stopped")
        name = "source-stop.claim" if kind == "source-stop" else f"{day.isoformat()}-{kind}.claim"
        try:
            claim = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                            0o600, dir_fd=fd)
        except FileExistsError:
            return False
        try:
            os.fsync(claim)
        finally:
            os.close(claim)
        os.fsync(fd)
        return True
    finally:
        os.close(fd)


def verified_payload(kind, mapping, observation, stamp, permit, started):
    payload = prep.prepare(kind, mapping, observation, stamp)
    stamps = [observation["observed_at"]]
    for point in observation["points"]:
        if kind == "digest":
            stamps.extend(day["observed_at"] for day in point["days"])
        else:
            stamps.append(point["rating_observed_at"])
            if point["restaurant_key"] in prep.TERRITORY:
                stamps.append(point["forecast_observed_at"])
    for value in stamps:
        at = c.visible_observation_time(value, stamp)
        if not max(permit.not_before, started) <= at <= stamp:
            raise ValueError("unverified_observation_time")
    return payload


def run_card(kind, *, mapping, schedule_id, read_authority, capture, receiver,
             claim_directory, clock, env=None):
    """Returns bounded status only; no source rows, addresses or secrets.

    capture(kind, mapping, period, guard) must use the authorized *visible*
    interface and check guard before every access; it may not infer evidence.
    receiver(scope, envelope, guard) must use an existing exact HTTPS scoped
    write-only credential; no cookies, dispatch, retry or redirects.
    The capture port remains unimplemented pending actual visible source evidence.
    The separate HTTPS receiver is implemented but not commissioned or enabled.
    """
    settings = os.environ if env is None else env
    if settings.get(FLAG) != "1":
        return "disabled"
    try:
        now = clock()
        day, period = slot(now, kind)
        if str(UUID(schedule_id)) != schedule_id:
            return "authority_invalid"
        exact_mapping = dict(mapping)
        digest = mapping_digest(exact_mapping)
        permit = read_authority()
        if (type(permit) is not Authority
                or permit.scope != "vendor_all_report_visible_capture_and_transfer"
                or permit.schedule_id != schedule_id or permit.mapping_sha256 != digest
                or not re.fullmatch(r"[0-9a-f]{64}", permit.grant_sha256)
                or not permit.not_before <= now < permit.until
                or permit.until - permit.not_before > timedelta(days=31)):
            return "authority_invalid"

        def guard():
            if settings.get(FLAG) != "1":
                raise ValueError("disabled")
            stamp = clock()
            if (slot(stamp, kind)[0] != day or not permit.not_before <= stamp < permit.until
                    or read_authority() != permit
                    or mapping_digest(mapping) != digest):
                raise ValueError("authority_changed")
            return True

        guard()
        if not claim_once(claim_directory, day, kind):
            return "already_attempted"
        guard()
    except SourceStopped:
        return "source_stopped"
    except Exception:
        return "authority_invalid"

    try:
        started = clock()
        observation = capture(kind, dict(exact_mapping), period, guard)
    except Exception:
        # A provider/port failure is different from incomplete data returned
        # successfully. Stop all subsequent report captures, even next day,
        # until an operator verifies permission and investigates the stop.
        try: claim_once(claim_directory, day, "source-stop")
        except Exception: return "source_stop_unconfirmed"
        return "source_stopped"
    try:
        guard()
        payload = verified_payload(kind, exact_mapping, observation, clock(), permit, started)
        guard()
    except Exception:
        return "capture_incomplete"

    try:
        # Validate freshness again immediately before the only permitted POST.
        payload = verified_payload(kind, exact_mapping, observation, clock(), permit, started)
        guard()
        answer, status = receiver(KINDS[kind], payload, guard)
        count = payload["snapshot"]["expected_count"]
        if (status != 200 or type(answer) is not dict
                or set(answer) != {"accepted", "count", "replayed"}
                or answer["accepted"] is not True or type(answer["count"]) is not int
                or answer["count"] != count or answer["replayed"] is not False):
            return "receiver_unconfirmed"
        return "accepted"
    except Exception:
        return "receiver_unconfirmed"
