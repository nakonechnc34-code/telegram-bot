#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
javac --release 8 -encoding UTF-8 -d "$work" UpdateFlow.java UpdateFlowTest.java
java -cp "$work" ru.wokker.updates.contract.UpdateFlowTest
