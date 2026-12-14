#!/usr/bin/env bash
# The partner SDKs' tests (ADR 0015): the Python SDK (unittest), the TypeScript SDK (compiled with
# tsc, run with node) and, unless only the SDKs are asked for, the gateway's side of the shared
# vectors (cargo). No network: the client tests run against fakes, and the live tests run only with
# GK_LIVE_GATEWAY and GK_LIVE_TOKEN set (sdk/README.md).
#
#   sdk/test.sh            everything
#   sdk/test.sh sdks       the Python and TypeScript suites only (what `cargo test -p gk-auth
#                          --test sdk_vectors -- --ignored` runs)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
what="${1:-all}"

echo "== python (gktoken)"
(cd "$here/python/gktoken" && GK_SDK_VECTORS="$here/vectors" PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -t . -q)

echo "== typescript (@gatekeep/gktoken)"
command -v tsc > /dev/null || { echo "tsc is not installed (the workstation image has it: Node 20, TypeScript 5.6)" >&2; exit 1; }
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
(cd "$here/ts/gktoken" && tsc -p tsconfig.test.json --outDir "$out/build")
GK_SDK_VECTORS="$here/vectors" node "$out/build/test/run.js"
(cd "$here/ts/gktoken" && tsc -p tsconfig.json --outDir "$out/dist")

if [ "$what" != "sdks" ]; then
  echo "== rust (the gateway's side of the vectors)"
  (cd "$here/.." && cargo test -q -p gk-auth --test sdk_vectors)
fi
