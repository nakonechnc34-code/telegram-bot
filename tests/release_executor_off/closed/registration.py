"""Only inside #972's isolated disposable Engine, with an independently pinned local build."""
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile

from delivery import canonical, need, sha
from orders import receipt


def add(out, name, data):
    entry = tarfile.TarInfo(name)
    entry.size = len(data)
    out.addfile(entry, io.BytesIO(data))


def normalize(path, output, image):
    # No extractall, repository/tag import, OCI index, or caller-selected load paths.
    # The outer archive has already passed signature, local digest and size checks.
    with tarfile.open(path, "r:") as src, tarfile.open(output, "w:") as out:
        members = {}
        for entry in src:
            need(len(members) < 1024 and entry.name not in members
                 and (entry.isfile() or entry.isdir()) and not entry.sparse, "EXPORT_LAYOUT")
            members[entry.name] = entry

        def file(name, limit):
            item = members.get(name)
            need(item and item.isfile() and 0 < item.size <= limit, "EXPORT_MEMBER")
            return src.extractfile(item)

        manifest, = json.load(file("manifest.json", 1024**2))
        config = file(manifest["Config"], 4 * 1024**2).read()
        need(manifest["RepoTags"] == [image["tag"]] and "sha256:" + sha(config) == image["id"],
             "EXPORT_BINDING")
        rootfs = json.loads(config)["rootfs"]
        layers = manifest["Layers"]
        need(rootfs["type"] == "layers" and 0 < len(layers) == len(rootfs["diff_ids"]) <= 128,
             "LAYER_COUNT")
        names = []
        for i, (name, expected) in enumerate(zip(layers, rootfs["diff_ids"], strict=True)):
            with file(name, 2**30) as stream:
                need("sha256:" + hashlib.file_digest(stream, "sha256").hexdigest() == expected,
                     "LAYER_DIGEST")
            names.append(f"layer{i}.tar")
            entry = tarfile.TarInfo(names[-1])
            entry.size = members[name].size
            with file(name, 2**30) as stream:
                out.addfile(entry, stream)
        add(out, "config.json", config)
        add(out, "manifest.json", canonical([{"Config": "config.json", "Layers": names, "RepoTags": []}]))


def register(lab, policy, path):
    image = lab.images["orders-release-candidate"]
    need(image["id"] == "sha256:" + policy.candidate.config_id, "CONFIG_PIN")
    with tempfile.TemporaryDirectory(dir=policy.state) as tmp:
        clean = Path(tmp) / "verified.tar"
        normalize(path, clean, image)
        tagged = lab.engine("image", "ls", "--no-trunc", "-q", image["tag"]).decode().strip()
        need(tagged in ("", image["id"]), "TAG_COLLISION")
        if not tagged:
            lab.engine("image", "load", "--input", str(clean))
            lab.engine("image", "tag", image["id"], image["tag"])
    candidate = lab.release_image("orders-release-candidate", lab.plan.revision, lab.plan.new_source)
    lab.stage_ok = None
    lab.canary(candidate)
    need(receipt(lab, candidate) == policy.checks, "IMPORTED_RECEIPT")
    print("CLOSED_IMPORT_CANARY_OK", candidate["id"], flush=True)
