"""Cryptographic local release fixture tests; no project image or live registry."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import gzip
import json
import tarfile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from tests import release_pull_manifest_fixture as gate

COMMIT = "a" * 40
PREVIOUS = "sha256:" + "b" * 64
NOW = datetime(2026, 12, 29, 21, 0, tzinfo=timezone.utc)
CHECKS = (("Attendance Compose smoke", 101, 1), ("Quality and security", 102, 2))


def digest(raw):
    return "sha256:" + sha256(raw).hexdigest()


def descriptor(kind, raw):
    return {"mediaType": kind, "digest": digest(raw), "size": len(raw)}


def synthetic_oci(commit=COMMIT, arch="amd64"):
    # Valid OCI single-platform manifest with a tiny real gzipped tar layer;
    # never extract it, build/publish a project image, or run a container.
    buf = BytesIO()
    file = b"synthetic release fixture only\n"
    with tarfile.open(fileobj=buf, mode="w") as archive:
        info = tarfile.TarInfo("fixture.txt")
        info.size = len(file)
        info.mode = 0o444
        archive.addfile(info, BytesIO(file))
    tar = buf.getvalue()
    layer = gzip.compress(tar, mtime=0)
    conf = gate.canonical({
        "architecture": arch, "os": "linux",
        "config": {"Labels": {"org.opencontainers.image.revision": commit}},
        "rootfs": {"type": "layers", "diff_ids": [digest(tar)]},
    })
    raw = gate.canonical({
        "schemaVersion": 2, "mediaType": gate.OCI_MANIFEST,
        "config": descriptor(gate.OCI_CONFIG, conf),
        "layers": [descriptor(gate.OCI_LAYER, layer)],
    })
    return raw, {digest(conf): conf, digest(layer): layer}


@pytest.fixture
def fixture():
    key = Ed25519PrivateKey.generate()
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    oci, blobs = synthetic_oci()
    dig = digest(oci)
    value = {
        "version": 1, "sequence": 8, "kind": "code_only",
        "repository": gate.REPOSITORY, "source_ref": gate.REF,
        "source_commit": COMMIT, "signer_workflow": gate.WORKFLOW,
        "signer_digest": COMMIT, "image": gate.IMAGE + "@" + dig,
        "image_digest": dig, "platform": gate.PLATFORM, "previous_digest": PREVIOUS,
        "issued_at": "2026-12-29T20:00:00Z", "expires_at": "2026-12-30T00:00:00Z",
        "run_migrations": False,
        "checks": [{"name": name, "run_id": run, "attempt": attempt,
                    "head_sha": COMMIT, "conclusion": "success"}
                   for name, run, attempt in CHECKS],
    }
    raw = gate.canonical(value)
    approval = gate.LocalApproval(COMMIT, dig, sha256(raw).hexdigest(),
                                  sha256(pub).hexdigest(), CHECKS)
    return key, pub, value, approval, gate.LocalState(7, PREVIOUS, False), oci, blobs


def check(fixture, value=None, *, raw=None, approval=None, state=None, oci=None, blobs=None,
          signature=None, public_key=None, now=NOW, update_approval_hash=True):
    key, pub, original, approved, installed, orig_oci, orig_blobs = fixture
    raw = gate.canonical(original if value is None else value) if raw is None else raw
    if approval is None:
        approval = approved
        if update_approval_hash:
            approval = replace(approval, manifest_sha256=sha256(raw).hexdigest())
    # Bad semantic cases still carry a valid ephemeral operator signature;
    # they must fail independent of cryptographic tamper detection.
    signature = key.sign(gate.DOMAIN + raw) if signature is None else signature
    return gate.verify_fixture(raw, signature, pub if public_key is None else public_key,
                               approval, installed if state is None else state,
                               orig_oci if oci is None else oci, orig_blobs if blobs is None else blobs, now)


def test_real_signature_oci_digest_and_pinned_provenance_plan(fixture):
    plan = check(fixture)
    assert plan.sequence == 8 and plan.commit == COMMIT
    assert plan.image == gate.IMAGE + "@" + fixture[3].digest
    assert plan.deployment_allowed is False and plan.live_attestation_required is True
    assert plan.reason == "local_fixture_verified_live_attestation_required"
    args = plan.attestation_argv
    assert args[:4] == ("gh", "attestation", "verify", "oci://" + plan.image)
    assert args[args.index("--repo")+1] == gate.REPOSITORY
    assert args[args.index("--signer-workflow")+1] == gate.REPOSITORY + "/" + gate.WORKFLOW
    assert args[args.index("--source-ref")+1] == "refs/heads/main"
    assert args[args.index("--source-digest")+1] == COMMIT
    assert args[args.index("--signer-digest")+1] == COMMIT
    assert "--deny-self-hosted-runners" in args
    assert "--owner" not in args and "--bundle" not in args
    assert fixture[4].sequence == 7  # no local state mutation


@pytest.mark.parametrize("field,bad", [
    ("version", True), ("sequence", 7), ("sequence", 9), ("sequence", True),
    ("kind", "schema_migration"), ("repository", "attacker/other"),
    ("source_ref", "refs/pull/42/merge"), ("source_commit", "c"*40),
    ("signer_workflow", ".github/workflows/other.yml"), ("signer_digest", "c"*40),
    ("image", gate.IMAGE + ":latest"), ("image", "other.invalid/x@"+PREVIOUS),
    ("image_digest", PREVIOUS), ("platform", "linux/arm64"), ("previous_digest", None),
    ("run_migrations", True), ("run_migrations", 0),
    ("issued_at", "2026-12-29T22:00:00Z"), ("expires_at", "2026-12-29T21:00:00Z"),
    ("expires_at", "2026-12-31T00:00:00Z"), ("issued_at", "not-a-time"),
])
def test_valid_signature_cannot_override_local_policy(fixture, field, bad):
    value = deepcopy(fixture[2])
    value[field] = bad
    with pytest.raises(gate.GateDenied, match="^release fixture qualification denied$"):
        check(fixture, value)


@pytest.mark.parametrize("case", ["missing", "extra", "duplicate", "wrong_head", "failed", "old_attempt", "bool_id", "bool_attempt"])
def test_valid_signature_cannot_substitute_ci_evidence(fixture, case):
    value = deepcopy(fixture[2])
    rows = value["checks"]
    if case == "missing":
        rows.pop()
    elif case == "extra":
        rows.append({"name": "unapproved", "run_id": 103, "attempt": 1, "head_sha": COMMIT, "conclusion": "success"})
    elif case == "duplicate":
        rows[1] = rows[0]
    elif case == "wrong_head":
        rows[0]["head_sha"] = "d"*40
    elif case == "failed":
        rows[0]["conclusion"] = "failure"
    elif case == "old_attempt":
        rows[1]["attempt"] = 1
    elif case == "bool_id":
        rows[0]["run_id"] = True
    else:
        rows[0]["attempt"] = True
    with pytest.raises(gate.GateDenied):
        check(fixture, value)


def test_replay_busy_and_unapproved_approval(fixture):
    _, _, _, approval, state, _, _ = fixture
    for bad_state in (replace(state, sequence=8), replace(state, busy=True),
                      replace(state, current_digest="sha256:"+"c"*64)):
        with pytest.raises(gate.GateDenied):
            check(fixture, state=bad_state)
    for bad_approval in (
        replace(approval, commit="d"*40),
        replace(approval, digest=PREVIOUS),
        replace(approval, manifest_sha256="e"*64),
        replace(approval, key_sha256="f"*64),
        replace(approval, checks=(CHECKS[0],)),
    ):
        with pytest.raises(gate.GateDenied):
            check(fixture, approval=bad_approval)


def test_signature_hash_and_key_tamper(fixture):
    key, pub, value, approval, _, _, _ = fixture
    raw = gate.canonical(value)
    signature = key.sign(gate.DOMAIN+raw)
    bad = bytes([signature[0]^1])+signature[1:]
    with pytest.raises(gate.GateDenied):
        check(fixture, signature=bad)
    other = Ed25519PrivateKey.generate().public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    with pytest.raises(gate.GateDenied):
        check(fixture, public_key=other)
    changed = deepcopy(value)
    changed["expires_at"] = "2026-12-30T01:00:00Z"
    with pytest.raises(gate.GateDenied):
        check(fixture, changed, signature=signature)
    # A different valid signature without new explicit approved manifest hash
    # is also denied, even if all other semantic fields are valid.
    with pytest.raises(gate.GateDenied):
        check(fixture, changed, update_approval_hash=False)


def test_noncanonical_duplicate_unknown_fields(fixture):
    value = deepcopy(fixture[2])
    raw = gate.canonical(value)
    candidates = [b" " + raw, raw[:-1]+b',"version":1}',
                  raw[:-1]+b',"run_migrations":true}', raw+b"\n"]
    for bad in candidates:
        with pytest.raises(gate.GateDenied):
            check(fixture, raw=bad)
    value["command"] = "anything"
    with pytest.raises(gate.GateDenied):
        check(fixture, value)


def test_image_manifest_and_blob_tamper(fixture):
    _, _, _, _, _, oci, blobs = fixture
    with pytest.raises(gate.GateDenied):
        check(fixture, oci=oci+b" ")
    tampered = dict(blobs)
    k = next(iter(tampered))
    tampered[k] += b"x"
    with pytest.raises(gate.GateDenied):
        check(fixture, blobs=tampered)
    missing = dict(blobs)
    missing.pop(k)
    with pytest.raises(gate.GateDenied):
        check(fixture, blobs=missing)
    extra = dict(blobs)
    extra[digest(b"x")] = b"x"
    with pytest.raises(gate.GateDenied):
        check(fixture, blobs=extra)


@pytest.mark.parametrize("commit,arch", [("d"*40, "amd64"), (COMMIT, "arm64")])
def test_even_approved_digest_cannot_change_platform_or_revision(fixture, commit, arch):
    key, pub, original, approval, state, _, _ = fixture
    oci, blobs = synthetic_oci(commit, arch)
    value = deepcopy(original)
    dig = digest(oci)
    value["image_digest"] = dig
    value["image"] = gate.IMAGE+"@"+dig
    raw = gate.canonical(value)
    approved = replace(approval, digest=dig, manifest_sha256=sha256(raw).hexdigest())
    with pytest.raises(gate.GateDenied):
        check(fixture, raw=raw, approval=approved, oci=oci, blobs=blobs)



def test_first_release_uses_explicit_empty_state_not_bypass(fixture):
    value = deepcopy(fixture[2])
    value["sequence"] = 1
    value["previous_digest"] = None
    plan = check(fixture, value, state=gate.LocalState(0, None, False))
    assert plan.sequence == 1 and plan.deployment_allowed is False
    # Merely omitting a previous digest cannot reset an established state.
    with pytest.raises(gate.GateDenied):
        check(fixture, value)


def test_same_signed_image_digest_with_inconsistent_uncompressed_layer_refused(fixture):
    _, _, original, approval, _, old_oci, old_blobs = fixture
    manifest = json.loads(old_oci)
    old_config_digest = manifest["config"]["digest"]
    config = json.loads(old_blobs[old_config_digest])
    config["rootfs"]["diff_ids"] = ["sha256:" + "f"*64]
    conf = gate.canonical(config)
    manifest["config"] = descriptor(gate.OCI_CONFIG, conf)
    oci = gate.canonical(manifest)
    blobs = dict(old_blobs)
    blobs.pop(old_config_digest)
    blobs[digest(conf)] = conf
    value = deepcopy(original)
    dig = digest(oci)
    value["image_digest"] = dig
    value["image"] = gate.IMAGE + "@" + dig
    raw = gate.canonical(value)
    approved = replace(approval, digest=dig, manifest_sha256=sha256(raw).hexdigest())
    with pytest.raises(gate.GateDenied):
        check(fixture, raw=raw, approval=approved, oci=oci, blobs=blobs)
