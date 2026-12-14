#!/usr/bin/env bash
# MV-08 (L, forced): the first release's videos have no duration_ms; probe.format.duration has it, and
# their originals carry the first release's header (MVS0), which today's probe refuses (HF-F1).
. "$(dirname "$0")/_lib.sh"
ID=$(first_release_id t-borealis video)
mv show-asset --asset "$ID" > /tmp/reach-asset.json
grep -E '"duration"|"codec_type"' /tmp/reach-asset.json | head -6 | sed 's/^/    /'
check "a first-release video has probe.format.duration and no duration_ms" bash -c 'grep -q "\"duration\": \"" /tmp/reach-asset.json && ! grep -q duration_ms /tmp/reach-asset.json'
KEY=$(python3 -c 'import json; print(json.load(open("/tmp/reach-asset.json"))["original_key"])')
aws s3api get-object --bucket mv-ingest --key "$KEY" --range bytes=0-15 /tmp/reach-head.bin >/dev/null
echo "    header: $(head -c 4 /tmp/reach-head.bin)"
check "its original starts with MVS0" bash -c 'head -c 4 /tmp/reach-head.bin | grep -q MVS0'
mv tenants list | grep -E 't-cascade' | sed 's/^/    /'
finish MV-08
