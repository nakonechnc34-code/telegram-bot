"""Input fingerprint for the experimental, dependency-only image.

Reads only repository build metadata. Never reads runtime env, credentials,
or data. A matching fingerprint is not authenticity: trust the external
immutable registry digest from the reviewed build.
"""
import argparse
import hashlib
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
INPUTS = (
    "Dockerfile.lean", "Dockerfile.dependencies", "requirements.txt",
    "web_core_fixture/package.json", "web_core_fixture/package-lock.json",
    "scripts/wokker_base_inputs.py",
)
DIGEST = re.compile(r"[^\s@]+@sha256:[0-9a-f]{64}")


def fingerprint(root=ROOT):
    h = hashlib.sha256()
    for name in INPUTS:
        b = (root / name).read_bytes()
        h.update(name.encode("ascii") + b"\0" + str(len(b)).encode("ascii") + b"\0" + b)
    return h.hexdigest()


def expected_recipe(root=ROOT):
    prefix = (root / "Dockerfile.lean").read_text().split("# Explicit lean target", 1)[0]
    prefix = prefix.replace("FROM node:24.24.0", "ARG WOKKER_PYTHON_BASE\nFROM node:24.24.0", 1)
    prefix = prefix.replace("COPY web_core_fixture/probe.mjs web_core_fixture/flow.mjs web_core_fixture/flow.py ./\n", "")
    prefix = prefix.replace("FROM python:3.11-slim AS runtime_dependencies", "FROM ${WOKKER_PYTHON_BASE} AS runtime_dependencies", 1)
    return prefix


def check_recipe(root=ROOT):
    dependency = (root / "Dockerfile.dependencies").read_text()
    actual, sep, _ = dependency.partition("# Dependencies only.")
    if not sep or actual != expected_recipe(root):
        raise SystemExit("dependency recipe differs from current lean dependency stages")


def check_digest(value):
    if not DIGEST.fullmatch(value):
        raise SystemExit("dependency image requires an immutable sha256 digest")


def verify(value, root=ROOT, metadata=Path("/opt/wokker-base")):
    check_digest(value)
    check_recipe(root)
    if (metadata / "inputs.sha256").read_text().strip() != fingerprint(root):
        raise SystemExit("dependency inputs changed; rebuild the dependency image")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["fingerprint", "verify", "check-digest"])
    parser.add_argument("image", nargs="?")
    args = parser.parse_args()
    if args.command == "fingerprint":
        check_recipe()
        print(fingerprint())
    elif args.command == "check-digest":
        check_digest(args.image or "")
    else:
        verify(args.image or "")


if __name__ == "__main__":
    main()
