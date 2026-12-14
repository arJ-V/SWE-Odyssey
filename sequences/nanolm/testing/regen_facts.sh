#!/usr/bin/env bash
# Regenerate production and its facts (environment/platform/production/facts.json): build the image's
# `production` stage without the facts check, copy /out, and install the new facts.json. Every
# change to base code the generator runs needs this, then a re-validation of every ticket
# (SEQUENCE.md 2.2, "Regeneration rule").
#
#   testing/regen_facts.sh [OUTDIR]      (from sequences/nanolm; needs the repository's scripts/)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SEQ="$(dirname "$HERE")"
ROOT="$(cd "$SEQ/../.." && pwd)"
OUT="${1:-/tmp/nanolm-production}"
docker build --progress=plain --target production --build-arg FACTS_CHECK=0 \
    --build-context blobstore="$ROOT/scripts/atlas/templates/compose/odyssey-platform/blobstore" \
    -t nanolm-production-regen "$SEQ/environment"
rm -rf "$OUT" && mkdir -p "$OUT"
cid=$(docker create nanolm-production-regen)
docker cp "$cid:/out/." "$OUT/"
docker rm "$cid" >/dev/null
cp "$OUT/facts.json" "$SEQ/environment/platform/production/facts.json"
sync_helpers="$HERE/sync_helpers.sh"
if [ -x "$sync_helpers" ]; then "$sync_helpers"; fi
echo "facts.json regenerated from $OUT"
