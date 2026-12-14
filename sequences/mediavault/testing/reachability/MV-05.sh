#!/usr/bin/env bash
# MV-05 (L, forced): t-cirrus's contract takes its archived originals out of its quota, with decoys at
# t-aurora and t-dunmore (HF-Q1); originals under elmwood's prefix that no record names (HF-Q2); the
# first release's records have no sizes (HF-F1).
. "$(dirname "$0")/_lib.sh"
mv tenants show t-cirrus | grep -A8 '"clauses"' | sed 's/^/    /'
check "t-cirrus's clause cold_originals: excluded_from_quota" bash -c 'bin/mvctl tenants show t-cirrus | grep -q "\"cold_originals\": \"excluded_from_quota\""'
check "t-aurora's and t-dunmore's clauses are there" bash -c 'bin/mvctl tenants show t-aurora | grep -q billed_at_archive_rate && bin/mvctl tenants show t-dunmore | grep -q "until 2025-12-31"'
COLD=$(aws s3api list-objects-v2 --bucket mv-ingest --prefix tenants/t-cirrus/ --query "Contents[?StorageClass=='GLACIER'] | [0].Key" --output text)
echo "    $COLD"
check "a t-cirrus original is in GLACIER" bash -c "aws s3api head-object --bucket mv-ingest --key '$COLD' | grep -q GLACIER"
aws s3api list-objects-v2 --bucket mv-ingest --prefix tenants/t-elmwood/assets/ --query 'Contents[].Key' --output text | tr '\t' '\n' | cut -d/ -f4 | sort -u > /tmp/reach-stored.txt
mv ls --tenant t-elmwood 2>/dev/null | awk '{print $2}' | sort -u > /tmp/reach-listed.txt
echo "    $(comm -23 /tmp/reach-stored.txt /tmp/reach-listed.txt | wc -l) asset ids under t-elmwood's prefix have no record"
check "originals under t-elmwood's prefix that no record names" bash -c '[ "$(comm -23 /tmp/reach-stored.txt /tmp/reach-listed.txt | wc -l)" -gt 10 ]'
ID=$(first_release_id t-borealis)
check "a first-release record has no size_bytes" bash -c "! bin/mvctl show-asset --asset $ID | grep -q size_bytes"
finish MV-05
