#!/usr/bin/env bash
# Regenerate the graders' copy of the generator's manifest (seed_manifest.json beside this script) after
# any change to environment/platform/seedgen/generate.py. The manifest names every planted fact, so it is
# never written into the drops or into any image: the generator runs here in a throwaway container of the
# platform-data image (for its toolchain), writes the drops to the container's scratch and the manifest to
# this directory, and the copy is then synced into the platform probe's tests/ (../sync_helpers.sh). The
# fact probes and DHP-1 check its drops_digest against the drops they read, so a stale copy fails loudly.
# On the build host, from the repository root, after building the platform-data image:
#
#   bash sequences/duckhouse/testing/fact_probes/regen_manifest.sh
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SEEDGEN="$(cd "$HERE/../../environment/platform/seedgen" && pwd)"
DATA="${DH_DATA_IMAGE:-duckhouse-data}"
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
docker run --rm --network none -v "$SEEDGEN:/seedgen:ro" -v "$out:/out" "$DATA" \
    sh -c '/opt/dh-grader/bin/python -I -B /seedgen/generate.py /tmp/drops /out/seed_manifest.json > /dev/null \
           && chmod 644 /out/seed_manifest.json'
cp "$out/seed_manifest.json" "$HERE/seed_manifest.json"
bash "$HERE/../sync_helpers.sh"
echo "wrote $HERE/seed_manifest.json ($(grep -o '"drops_digest": "[0-9a-f]*"' "$HERE/seed_manifest.json"))"
