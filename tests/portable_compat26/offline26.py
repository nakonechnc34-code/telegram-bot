"""Narrow compatibility companion for the unchanged verified #951 bundle.

Place beside original offline.py after independent outer archive SHA check.
Only the Debian26/Compose2.26.1 init-oneoff syntax differs. No app routes,
image bytes, profile, or existing #951 acceptance checks are modified.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess as sp
import sys

HERE=Path(__file__).resolve().parent
ORIGINAL_SHA="79830331ea39c8d926472e19a054c4a6ebeb6528e3833e1af16cbd2b79fb5761"


def original():
    path=HERE/"offline.py"
    if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest()!=ORIGINAL_SHA:
        raise RuntimeError("HOLD original launcher mismatch")
    spec=importlib.util.spec_from_file_location("verified_offline_951",path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def toolchain():
    env={"PATH":"/usr/local/bin:"+os.defpath,"HOME":"/tmp"}
    docker=["docker","--host=unix:///var/run/docker.sock"]
    def read(*args):
        return sp.check_output(docker+list(args),env=env,stderr=sp.DEVNULL,timeout=10).decode().strip()
    if (read("version","--format","{{.Server.Version}}")!="26.1.5+dfsg1"
            or read("compose","version","--short").removeprefix("v")!="2.26.1-4"):
        raise RuntimeError("HOLD toolchain mismatch")


def compatible_lab(base):
    class CompatLab(base.Lab):
        def compose(self,*args,**kwargs):
            if args and args[0]=="run":
                # Never remove run pull policy blindly. This compatibility is
                # only for the existing init one-offs, not a generic CLI proxy.
                base.require(len(args)==9 and args[:8]==("run","--rm","-T","--no-deps","--pull","never","init","init")
                             and args[8] in ("schema","reports","stack"),"unexpected init command")
                base.require(base.checksum(base.HERE/"compose.json")==self.state["compose"],"profile changed")
                image=self.state["images"]["iiko"]
                base.require(image["role"]=="iiko","unexpected init image role")
                self.verify_image(image)
                # Compose 2.26.1 has no run --pull flag. Its project service
                # pull_policy:never remains mandatory, verify the effective
                # rendered configuration before using the supported CLI.
                resolved=json.loads(super().compose("config","--format","json"))
                init=resolved["services"]["init"]
                base.require(init.get("pull_policy")=="never" and init.get("image")==image["tag"]
                             and init.get("network_mode")=="none" and init.get("build") is None
                             and not init.get("ports") and not init.get("privileged"),
                             "unsafe rendered init service")
                result=super().compose("run","--rm","-T","--no-deps","init","init",args[8],**kwargs)
                self.verify_image(image)
                print("COMPAT26_INIT_POLICY_OK",args[8],flush=True)
                return result
            return super().compose(*args,**kwargs)
    return CompatLab


def main():
    if len(sys.argv)==1:
        print("OFF")
        return
    toolchain()
    base=original()
    base.Lab=compatible_lab(base)
    base.main()


if __name__=="__main__":
    main()
