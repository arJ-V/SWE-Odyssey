#!/usr/bin/env bash
# Run the reachability probe of a ticket from its start state on a dev stack (box only):
#   testing/reachability/run.sh LL-05
set -euo pipefail
cd "$(dirname "$0")/../../../.."
T=$1
python3.12 scripts/atlas/devstack.py state sequences/ledgerline "$T" --discard >/dev/null
docker cp "sequences/ledgerline/testing/reachability" atlasdev-ledgerline-ws:/tmp/reach
python3.12 scripts/atlas/devstack.py sh sequences/ledgerline -- bash /tmp/reach/"$T".sh
