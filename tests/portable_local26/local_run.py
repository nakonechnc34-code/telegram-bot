"""Offline runtime of locally built, receipt-pinned images (not portable archive)."""
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent


def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()


def import_file(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod


def main():
    if len(sys.argv)==1:print("OFF");return
    compat=import_file("compat26",HERE/"offline26.py")
    compat.toolchain()
    base=compat.original()
    guarded=compat.compatible_lab(base)
    # Strip explicit receipt switch only; base parser retains every existing
    # command and checks. Subsequent restart/rollback uses private state image IDs.
    receipt_sha=None
    if len(sys.argv)>2 and sys.argv[1]=="--receipt-sha":
        receipt_sha=sys.argv[2];del sys.argv[1:3]
        base.require(re.fullmatch("[0-9a-f]{64}",receipt_sha),"expected receipt SHA")
    def identity(image):
        base.require(image.get("mode")=="local-build" and re.fullmatch("sha256:[0-9a-f]{64}",image["id"]),"wrong local identity")
        return {image["id"]}  # actual config ID, not an invented OCI descriptor
    base.identity=identity

    class LocalLab(guarded):
        def verify_image(self,image):
            base.require(set(image)=={"mode","role","revision","tag","id"} and image["tag"]==base.tag(image["role"],image["revision"]),"wrong local image identity")
            super().verify_image(image)
            info,=json.loads(self.engine("image","inspect",image["tag"]))
            labels=info["Config"]["Labels"]
            base.require(labels["org.opencontainers.image.revision"]==image["revision"] and labels["wokker.off"]==image["role"],"wrong local image labels")

        def load(self,root,revision):
            root=Path(root)
            path=root/"local-receipt.json"
            base.require(receipt_sha is not None and not path.is_symlink() and sha(path)==receipt_sha,"local receipt mismatch")
            m=json.loads(path.read_text())
            base.require(m["mode"]=="local-build" and m["commit"]==revision and m["platform"]==base.PLATFORM
                    and set(m["images"])==set(base.ROLES),"wrong local receipt")
            files=m["files"]
            base.require(set(files)=={"offline.py","offline26.py","local_run.py","compose.json","audit.json","packages.txt"},"wrong receipt files")
            for name,digest in files.items():
                p=root/name
                base.require(not p.is_symlink() and sha(p)==digest,"local receipt file mismatch")
            base.require(files["compose.json"]==sha(base.HERE/"compose.json"),"profile changed")
            # This audit already ran connected at build time via exact original
            # disposition. Runtime is disconnected: do not query PyPI here.
            findings=[(d["name"].lower(),d["version"],v) for d in json.loads((root/"audit.json").read_text())["dependencies"] for v in d["vulns"]]
            if findings:
                base.require(len(findings)==1 and findings[0][:2]==("pillow","13.0.0")
                    and datetime.now(timezone.utc)<datetime(2027,1,4,21,tzinfo=timezone.utc),"expired/wrong audit finding")
                v=findings[0][2]
                base.require(v["id"] in {"CVE-2026-137940","GHSA-rr9w-vmjp-9cg9"} and not v["fix_versions"],"wrong audit exception")
            for role,image in m["images"].items():
                base.require(image["role"]==role and image["revision"]==revision,"receipt role/revision mismatch")
                self.verify_image(image)
            print("LOCAL_BUILD_IMAGES_OK",revision,flush=True)
            return m["images"]

    base.Lab=LocalLab
    base.main()


if __name__=="__main__":
    main()
