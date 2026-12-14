#!/usr/bin/env bash
# Run the relaybox platform fact probes in the environment's main container, as the grader
# (devstack.py sh --verifier), and print each one's observations. From the repository root, with
# the probe sequence up (scripts/atlas/devstack.py up sequences/relaybox/testing/base_probe):
#
#   bash sequences/relaybox/testing/fact_probes/run_all.sh [P1 P2 ...]
set -uo pipefail
SEQ=sequences/relaybox/testing/base_probe
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MAIN="$(docker ps -q --filter label=com.docker.compose.project=atlasdev-relaybox-probe --filter label=com.docker.compose.service=main)"
[ -n "$MAIN" ] || { echo "the probe stack is not up" >&2; exit 2; }
docker exec "$MAIN" rm -rf /tmp/fact_probes && docker cp "$HERE" "$MAIN:/tmp/fact_probes"
probes="${*:-P1 P2 P3 P4 P5 P6 P7 P8 P9}"
script='status=0; for p in '"$probes"'; do echo "== $p"; /opt/atlas-grader/bin/python /tmp/fact_probes/$p.py || status=1; done; exit $status'
uv run -q --python 3.12 python scripts/atlas/devstack.py sh --verifier "$SEQ" -- bash -c "$script"
