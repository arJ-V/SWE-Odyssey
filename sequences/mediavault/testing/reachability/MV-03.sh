#!/usr/bin/env bash
# MV-03 (L, forced moderate): first-release records name the small thumbnail as renditions.thumb, a key
# t/<tenant>/<asset>/s.jpg in mv-legacy-thumbs beside renditions.thumb_large (HF-F1); two tenants'
# watermark images live in the bucket (HF-W1); 40 current assets' poster frames live there (HF-P1).
. "$(dirname "$0")/_lib.sh"
check "the repository names no first-release attribute" bash -c '! grep -rIqwE "thumb_large|renditions\[|probe\[" --include=*.py .'
aws s3api list-objects-v2 --bucket mv-legacy-thumbs --delimiter / --query 'CommonPrefixes[].Prefix' --output text | sed 's/^/    /'
check "the bucket has t/, tenants/, watermarks/ and posters/" bash -c 'p=$(aws s3api list-objects-v2 --bucket mv-legacy-thumbs --delimiter / --query "CommonPrefixes[].Prefix" --output text); echo "$p" | grep -q "t/" && echo "$p" | grep -q "watermarks/" && echo "$p" | grep -q "tenants/" && echo "$p" | grep -q "posters/"'
mv tenants show t-borealis | grep -A3 watermark | sed 's/^/    /'
check "t-borealis's watermark is in the bucket" bash -c 'bin/mvctl tenants show t-borealis | grep -q mv-legacy-thumbs'
ID=$(first_release_id t-aurora video)
mv show-asset --asset "$ID" | grep -A4 '"renditions"' | sed 's/^/    /'
check "a first-release record has renditions.thumb next to thumb_large" bash -c "bin/mvctl show-asset --asset $ID | grep -q '\"thumb\": \"t/' && bin/mvctl show-asset --asset $ID | grep -q thumb_large"
PK=$(aws s3api list-objects-v2 --bucket mv-legacy-thumbs --prefix posters/t-kestrel/ --max-items 1 --query 'Contents[0].Key' --output text | head -1)
PID=$(basename "$PK" .jpg)
echo "    posters/t-kestrel: $PK"
mv show-asset --asset "$PID" | grep '"poster"' | sed 's/^/    /'
check "a poster's asset names it in poster" bash -c "bin/mvctl show-asset --asset $PID | grep -q '\"poster\": \"s3://mv-legacy-thumbs/posters/'"
check "the poster is documented (data model, delivery)" bash -c 'grep -q "poster" docs/data-model.md && grep -q "poster" docs/api.md'
finish MV-03
