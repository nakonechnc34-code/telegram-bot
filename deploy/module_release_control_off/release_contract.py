"""Immutable module release boundary (OFF); no Docker/network/DB subprocess.

The caller supplies separately verified provenance and operator/root policy.
A successful shape match is never production authorization. The current #1017
and #1016 images are build-only OFF recipes, not production health contracts.
"""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import PurePosixPath
import json
import re
import tarfile

SHA = re.compile(r"[a-f0-9]{64}\Z")
COMMIT = re.compile(r"[a-f0-9]{40}\Z")
DIGEST = re.compile(r"sha256:[a-f0-9]{64}\Z")
RECIPES = {
    "portal": ("38c948db987a217212dbea432061dd9a2f980855",
               "4aa7e94b119d3fe9bdafcd80822838a56b9d48f3"),
    "sales": ("f05801a890dabfc709cbf411eaa329b34d9bf803",
              "f05801a890dabfc709cbf411eaa329b34d9bf803"),
}
REGISTRY = {
    "portal":"ghcr.io/nakonechnc34-code/wokker-portal",
    "sales":"ghcr.io/nakonechnc34-code/wokker-sales",
}


def _require(ok):
    if not ok:
        raise ValueError("release_contract_hold")


def _json(raw):
    def pairs(items):
        result={}
        for key,value in items:
            _require(key not in result)
            result[key]=value
        return result
    return json.loads(raw,object_pairs_hook=pairs)


def _sha(data):
    return sha256(data).hexdigest()


def _digest(value):
    return type(value) is str and bool(DIGEST.fullmatch(value))


def inspect_oci(path):
    """Inspect one platform OCI archive without extracting any member."""
    with tarfile.open(path,"r:*") as archive:
        members={}
        for member in archive:
            name=member.name
            _require(len(members)<1000 and name not in members
                     and not PurePosixPath(name).is_absolute()
                     and ".." not in PurePosixPath(name).parts
                     and (member.isfile() or member.isdir()))
            members[name]=member
        def get(name,limit):
            member=members.get(name)
            _require(member is not None and member.isfile() and 0<member.size<=limit)
            raw=archive.extractfile(member).read(limit+1)
            _require(len(raw)==member.size)
            return raw
        def blob(digest,size,limit):
            _require(_digest(digest) and type(size) is int)
            raw=get("blobs/sha256/"+digest.split(":")[1],limit)
            _require(len(raw)==size and "sha256:"+_sha(raw)==digest)
            return raw
        index=_json(get("index.json",65536))
        _require(index["schemaVersion"]==2 and type(index["manifests"]) is list and len(index["manifests"])==1)
        descriptor=index["manifests"][0]
        manifest=_json(blob(descriptor["digest"],descriptor["size"],65536))
        _require(manifest["schemaVersion"]==2 and type(manifest["layers"]) is list and 1<=len(manifest["layers"])<100)
        config=manifest["config"]
        cfg=_json(blob(config["digest"],config["size"],1048576))
        _require(cfg["os"]=="linux" and cfg["architecture"]=="amd64")
        # Validate all immutable layer digests without extraction or unbounded allocation.
        for layer in manifest["layers"]:
            d=layer["digest"];size=layer["size"]
            _require(_digest(d) and type(size) is int and 0<size<=512*1024**2)
            member=members.get("blobs/sha256/"+d.split(":")[1])
            _require(member is not None and member.isfile() and member.size==size)
            h=sha256();total=0
            with archive.extractfile(member) as f:
                for chunk in iter(lambda:f.read(1024*1024),b""):
                    total+=len(chunk);h.update(chunk)
            _require(total==size and "sha256:"+h.hexdigest()==d)
        labels=cfg.get("config",{}).get("Labels",{})
        _require(type(labels) is dict)
        return dict(image_digest=descriptor["digest"],image_config_digest=config["digest"],
                    layers=len(manifest["layers"]),platform="linux/amd64",labels=labels)


@dataclass(frozen=True)
class ReleasePlan:
    module: str
    status: str
    exact_image: str | None = None
    activation_allowed: bool = False


def plan_candidate(raw,pin,*,expected_module,expected_source,expected_recipe):
    """Check exact public release candidate bytes, always retain OFF."""
    try:
        _require(type(raw) is bytes and 0<len(raw)<=65536 and type(pin) is str
                 and SHA.fullmatch(pin) and _sha(raw)==pin)
        d=_json(raw)
        _require(type(d) is dict and set(d)=={"schema","module","source_commit","recipe_commit",
                 "image_digest","image_config_digest","builder_run_id","provenance_sha256","sbom_sha256","classification"})
        _require(d["schema"]=="WOKKER_MODULE_RELEASE_V1" and d["classification"]=="BUILD_ONLY_OFF"
                 and expected_module in RECIPES and d["module"]==expected_module
                 and type(expected_source) is str and COMMIT.fullmatch(expected_source)
                 and type(expected_recipe) is str and COMMIT.fullmatch(expected_recipe)
                 and d["source_commit"]==expected_source and d["recipe_commit"]==expected_recipe)
        _require(_digest(d["image_digest"]) and _digest(d["image_config_digest"])
                 and type(d["builder_run_id"]) is int and d["builder_run_id"]>0
                 and all(type(d[k]) is str and SHA.fullmatch(d[k]) for k in ("provenance_sha256","sbom_sha256")))
        _require((expected_recipe,expected_source)==RECIPES[expected_module])
        return ReleasePlan(expected_module,"RUNTIME_AUTHORITY_HOLD",REGISTRY[expected_module]+"@"+d["image_digest"])
    except (ValueError,TypeError,KeyError,AttributeError):
        return ReleasePlan(str(expected_module),"CONTRACT_HOLD")


def fixture_switch(active,*,module,expected_previous,candidate,health_ok):
    """Pure CAS pointer example. Real ingress must expose private health proof,
    protected module identity and transactional rollback outside this fixture.
    """
    _require(type(active) is dict and set(active)==set(RECIPES)
             and all(_digest(v) for v in active.values())
             and module in RECIPES and _digest(expected_previous) and _digest(candidate)
             and type(health_ok) is bool and active[module]==expected_previous)
    if not health_ok:
        return dict(active), "HEALTH_HOLD"
    result=dict(active);result[module]=candidate
    return result,"FIXTURE_SWITCHED"
