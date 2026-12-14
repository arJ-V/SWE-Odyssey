#!/usr/bin/env bash
# Run the workdock fact probes in the sequence's own images and print each one's observations.
# From the repository root, on a Linux Docker host, with the probe stack up
# (scripts/atlas/devstack.py up sequences/workdock/testing/base_probe):
#
#   bash sequences/workdock/testing/fact_probes/run_all.sh [P1 P2 ... B1 B2 B4 B5]
#
# Library facts (P1-P5, P7) run in the main image with no network (docker run --network none),
# in a copy of the base repository installed offline from the image's pnpm store. P8 runs in the
# stack's main container as the verifier, in a scratch database; B1, B2 and B4 there as the
# grader accounts (docker exec into the 4-CPU, seccomp-profiled main container); B5 times the
# platform's reset. B3 and B6 are measured by the platform probe (base_probe, wd-timings.json).
set -uo pipefail
SEQ=sequences/workdock/testing/base_probe
PROJECT=atlasdev-workdock-probe
IMAGE="$PROJECT-main"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
probes="${*:-P1 P2 P3 P4 P5 P7 P8 B1 B2 B4 B5}"
status=0
MAIN="$(docker ps -q --filter label=com.docker.compose.project=$PROJECT --filter label=com.docker.compose.service=main)"

offline() {
    docker run --rm --network none --shm-size 1g -v "$HERE:/probes:ro" --entrypoint bash "$IMAGE" -c \
        "cp -r /app /tmp/w && cd /tmp/w && pnpm install --offline --frozen-lockfile --reporter=silent && $1"
}
in_main() {
    [ -n "$MAIN" ] || { echo "the probe stack is not up" >&2; exit 2; }
    docker exec "$MAIN" rm -rf /tmp/fact_probes && docker cp "$HERE" "$MAIN:/tmp/fact_probes"
    docker exec "$MAIN" bash "/tmp/fact_probes/$1"
}

for p in $probes; do
    echo "== $p"
    case "$p" in
        P1|P2|P3|P4)
            offline "mkdir packages/api/probe && cp /probes/_check.mjs /probes/$p.mjs packages/api/probe/ && node packages/api/probe/$p.mjs" || status=1 ;;
        P5)
            offline "cp -r /probes/P5 packages/client/p5 && cp /probes/_check.mjs packages/client/ && node packages/client/p5/P5.mjs" || status=1 ;;
        P7)
            offline "bash /probes/P7/run.sh" || status=1 ;;
        P8)
            docker exec "$MAIN" rm -rf /tmp/fact_probes && docker cp "$HERE" "$MAIN:/tmp/fact_probes"
            uv run -q --python 3.12 python scripts/atlas/devstack.py sh --verifier "$SEQ" -- bash /tmp/fact_probes/P8.sh || status=1 ;;
        B1|B2|B4)
            in_main "$p.sh" || status=1 ;;
        B5)
            for i in 1 2 3; do
                start=$(date +%s.%N)
                uv run -q --python 3.12 python scripts/atlas/devstack.py reset "$SEQ" >/dev/null || status=1
                echo "  reset $i: $(awk -v a="$start" -v b="$(date +%s.%N)" 'BEGIN { printf "%.1f", b - a }')s (devstack wall time, compile and token hand-off included)"
            done ;;
        *) echo "unknown probe $p"; status=1 ;;
    esac
done
exit $status
