#!/usr/bin/env bash
# Run the reachability probe of a ticket from its start state on a dev stack (box only):
#   sequences/mediavault/testing/reachability/run.sh MV-05 [--name mvdev]
set -euo pipefail
cd "$(dirname "$0")/../../../.."
T=$1; NAME=${3:-mvdev}
DS="uv run -q --python 3.12 python scripts/atlas/devstack.py --name $NAME"
$DS state sequences/mediavault "$T" --discard >/dev/null
docker exec "$NAME-ws" rm -rf /tmp/reach
docker cp "sequences/mediavault/testing/reachability" "$NAME-ws":/tmp/reach
$DS sh sequences/mediavault -- bash /tmp/reach/"$T".sh
