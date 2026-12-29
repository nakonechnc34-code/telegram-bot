"""Offline-only synthetic VPS release gate rehearsal.

No network, shell, git, Docker, GHCR, filesystem, state mutation or deployment.
An operator signature and verified synthetic OCI bytes are NOT a live GitHub
provenance attestation. The returned plan always forbids deployment.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import gzip
import hmac
import json
import re
from typing import Optional

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

REPOSITORY = "nakonechnc34-code/telegram-bot"
IMAGE = "ghcr.io/nakonechnc34-code/telegram-bot"  # planned name, no publication
WORKFLOW = ".github/workflows/release-image.yml"  # planned hosted workflow
REF = "refs/heads/main"
PLATFORM = "linux/amd64"  # synthetic only; actual VPS architecture unverified
DOMAIN = b"WOKKER-release-approval-v1\x00"
PREDICATE = "https://slsa.dev/provenance/v1"
OCI_MANIFEST = "application/vnd.oci.image.manifest.v1+json"
OCI_CONFIG = "application/vnd.oci.image.config.v1+json"
OCI_LAYER = "application/vnd.oci.image.layer.v1.tar+gzip"
MAX_JSON = 65536
MAX_BLOB = 1024 * 1024
MAX_LAYERS = 8


class GateDenied(RuntimeError):
    def __init__(self):
        super().__init__("release fixture qualification denied")


@dataclass(frozen=True)
class LocalApproval:
    """Trusted local inputs, never derived from downloaded manifest."""
    commit: str
    digest: str
    manifest_sha256: str
    key_sha256: str
    checks: tuple  # exact ordered tuples (workflow name, run ID, attempt)


@dataclass(frozen=True)
class LocalState:
    sequence: int
    current_digest: Optional[str]
    busy: bool


@dataclass(frozen=True)
class VerificationPlan:
    sequence: int
    image: str
    commit: str
    attestation_argv: tuple
    deployment_allowed: bool = False
    live_attestation_required: bool = True
    reason: str = "local_fixture_verified_live_attestation_required"


def _must(condition):
    if not condition:
        raise GateDenied()


def _sha(data):
    return sha256(data).hexdigest()


def _digest(data):
    return "sha256:" + _sha(data)


def _hex(value, n):
    return type(value) is str and re.fullmatch(r"[a-f0-9]{%d}" % n, value) is not None


def _is_digest(value):
    return type(value) is str and value.startswith("sha256:") and _hex(value[7:], 64)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def _pairs(items):
    result = {}
    for key, value in items:
        _must(key not in result)
        result[key] = value
    return result


def _invalid_constant(_):
    raise GateDenied()


def _object(raw, limit=MAX_JSON):
    _must(type(raw) is bytes and 0 < len(raw) <= limit)
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
                     parse_constant=_invalid_constant)
    _must(type(obj) is dict)
    return obj


def _time(v):
    _must(type(v) is str and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", v))
    return datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _checks(value, approval):
    _must(type(approval.checks) is tuple and 0 < len(approval.checks) <= 64)
    expected = []
    for row in approval.checks:
        _must(type(row) is tuple and len(row) == 3)
        name, run, attempt = row
        _must(type(name) is str and re.fullmatch(r"[A-Za-z0-9 ._()/-]{1,120}", name))
        _must(type(run) is int and run > 0 and type(attempt) is int and attempt > 0)
        expected.append({"name": name, "run_id": run, "attempt": attempt,
                         "head_sha": approval.commit, "conclusion": "success"})
    _must(len({r["name"] for r in expected}) == len(expected))
    _must(expected == sorted(expected, key=lambda x: x["name"]))
    _must(type(value) is list and value == expected)
    # Python bool compares equal to integers: canonical byte comparison above
    # is not enough for a row selected from trusted policy, so types explicit.
    for row in value:
        _must(type(row) is dict and type(row["run_id"]) is int and type(row["attempt"]) is int)


def _descriptor(desc, blobs, media_type):
    _must(type(desc) is dict and set(desc) == {"mediaType", "digest", "size"})
    dig = desc["digest"]
    _must(desc["mediaType"] == media_type and _is_digest(dig))
    _must(type(desc["size"]) is int and 0 < desc["size"] <= MAX_BLOB)
    data = blobs.get(dig)
    _must(type(data) is bytes and len(data) == desc["size"]
          and hmac.compare_digest(_digest(data), dig))
    return dig, data


def _oci(raw, blobs, approved_digest, commit):
    # This fixture intentionally supports one single-platform OCI manifest,
    # not a general registry client or tar extraction. Docker's actual
    # content/provenance verification is a separate production requirement.
    _must(type(blobs) is dict and 2 <= len(blobs) <= MAX_LAYERS + 1)
    _must(hmac.compare_digest(_digest(raw), approved_digest))
    obj = _object(raw)
    _must(set(obj) == {"schemaVersion", "mediaType", "config", "layers"}
          and type(obj["schemaVersion"]) is int and obj["schemaVersion"] == 2
          and obj["mediaType"] == OCI_MANIFEST)
    cd, confraw = _descriptor(obj["config"], blobs, OCI_CONFIG)
    conf = _object(confraw)
    _must(conf.get("architecture") == "amd64" and conf.get("os") == "linux")
    _must(type(conf.get("config")) is dict and type(conf["config"].get("Labels")) is dict
          and conf["config"]["Labels"].get("org.opencontainers.image.revision") == commit)
    rootfs = conf.get("rootfs")
    _must(type(rootfs) is dict and rootfs.get("type") == "layers" and type(rootfs.get("diff_ids")) is list)
    layers = obj["layers"]
    _must(type(layers) is list and 0 < len(layers) <= MAX_LAYERS and len(layers) == len(rootfs["diff_ids"]))
    seen = {cd}
    for desc, diff in zip(layers, rootfs["diff_ids"]):
        dig, data = _descriptor(desc, blobs, OCI_LAYER)
        _must(dig not in seen and _is_digest(diff))
        seen.add(dig)
        with gzip.GzipFile(fileobj=BytesIO(data), mode="rb") as stream:
            uncompressed = stream.read(MAX_BLOB + 1)
        _must(len(uncompressed) <= MAX_BLOB and hmac.compare_digest(_digest(uncompressed), diff))
    _must(set(blobs) == seen)


def verify_fixture(raw, signature, public_key, approval, state, oci_raw, blobs, now):
    """Pure fail-closed validation; returns a plan, never deploy permission."""
    try:
        _must(type(approval) is LocalApproval and type(state) is LocalState)
        _must(_hex(approval.commit, 40) and _is_digest(approval.digest)
              and _hex(approval.manifest_sha256, 64) and _hex(approval.key_sha256, 64))
        _must(type(state.sequence) is int and 0 <= state.sequence < 2**63 - 1
              and state.busy is False)
        _must((state.sequence == 0 and state.current_digest is None)
              or (state.sequence > 0 and _is_digest(state.current_digest)))
        _must(type(public_key) is bytes and len(public_key) == 32
              and type(signature) is bytes and len(signature) == 64)
        _must(type(raw) is bytes and 0 < len(raw) <= MAX_JSON)
        _must(hmac.compare_digest(_sha(public_key), approval.key_sha256)
              and hmac.compare_digest(_sha(raw), approval.manifest_sha256))
        Ed25519PublicKey.from_public_bytes(public_key).verify(signature, DOMAIN + raw)
        value = _object(raw)
        _must(hmac.compare_digest(raw, canonical(value)))
        _must(set(value) == {"version", "sequence", "kind", "repository", "source_ref",
                            "source_commit", "signer_workflow", "signer_digest", "image",
                            "image_digest", "platform", "previous_digest", "issued_at",
                            "expires_at", "run_migrations", "checks"})
        _must(type(value["version"]) is int and value["version"] == 1
              and type(value["sequence"]) is int and value["sequence"] == state.sequence + 1
              and value["previous_digest"] == state.current_digest)
        _must(value["kind"] == "code_only" and value["run_migrations"] is False
              and value["repository"] == REPOSITORY and value["source_ref"] == REF
              and value["source_commit"] == approval.commit
              and value["signer_workflow"] == WORKFLOW and value["signer_digest"] == approval.commit
              and value["image_digest"] == approval.digest
              and value["image"] == IMAGE + "@" + approval.digest
              and value["platform"] == PLATFORM)
        _must(type(now) is datetime and now.tzinfo is not None)
        now = now.astimezone(timezone.utc)
        issued, expires = _time(value["issued_at"]), _time(value["expires_at"])
        _must(issued <= now < expires and expires - issued <= timedelta(hours=24))
        _checks(value["checks"], approval)
        _must(type(oci_raw) is bytes and len(oci_raw) <= MAX_JSON)
        _oci(oci_raw, blobs, approval.digest, approval.commit)
        # Planned command only; no shell or process execution, no actual
        # provenance fetch/verification. Production must separately attest
        # actual registry digest/source/workflow with mandatory exit success.
        args = (
            "gh", "attestation", "verify", "oci://" + value["image"],
            "--repo", REPOSITORY,
            "--signer-workflow", REPOSITORY + "/" + WORKFLOW,
            "--signer-digest", approval.commit,
            "--source-ref", REF, "--source-digest", approval.commit,
            "--predicate-type", PREDICATE,
            "--cert-oidc-issuer", "https://token.actions.githubusercontent.com",
            "--deny-self-hosted-runners",
        )
        return VerificationPlan(value["sequence"], value["image"], approval.commit, args)
    except Exception:
        raise GateDenied() from None
