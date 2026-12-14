#!/usr/bin/env bash
# Write testing/frozen.json from a built grader-tool image: the sha256 of each read-only volume's
# MANIFEST.sha256, which graders check before they trust the volume (ps_lib.check_frozen). Run on the
# Docker host after the image is (re)built, then testing/sync_helpers.sh.
#   bash sequences/pgshift/testing/frozen.sh [IMAGE]     (default: atlasdev-pgshift-probe-grader-tool)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
image="${1:-atlasdev-pgshift-probe-grader-tool}"
prev="$(docker run --rm "$image" sha256sum /opt/pgshift-prev/MANIFEST.sha256 | cut -d' ' -f1)"
grader="$(docker run --rm "$image" sha256sum /opt/pgshift-grader/MANIFEST.sha256 | cut -d' ' -f1)"
printf '{\n "image": "%s",\n "prev_manifest_sha256": "%s",\n "grader_manifest_sha256": "%s"\n}\n' "$image" "$prev" "$grader" > "$HERE/frozen.json"
cat "$HERE/frozen.json"
