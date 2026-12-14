#!/usr/bin/env bash
# Run the fact probes that need the base repository (D1, D2, D4, D6, P8_base, B7; B1_platform on the
# host) in the sequence's own platform: a devstack of testing/base_probe (scripts/atlas/devstack.py),
# with the base deployed by the platform's own reset and setup. On the Docker host, from the repository:
#
#   bash sequences/pgshift/testing/fact_probes/run_base.sh [PROBE ...]
#
# Each Python probe is copied into main's /tmp and run there as root with main's builder identity and
# the grader venv. Output also goes to /tmp/pgshift-base-probes/<probe>.log.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../../.." && pwd)"
SEQ=sequences/pgshift/testing/base_probe
OUT=/tmp/pgshift-base-probes
mkdir -p "$OUT"
devstack() { (cd "$ROOT" && uv run --python 3.12 python scripts/atlas/devstack.py "$@"); }
devstack up "$SEQ" >/dev/null || exit 2
state() { devstack state "$SEQ" PSP-1 --discard | tail -1; }
main_cid() { docker ps -q --filter label=com.docker.compose.project=atlasdev-pgshift-probe --filter label=com.docker.compose.service=main; }
status=0
for p in ${*:-B1_platform D4 D6 D2 D1 P8_base B7}; do
    echo "== $p"
    case "$p" in
        B1_platform) bash "$HERE/B1_platform.sh" "$SEQ" 2>&1 | tee "$OUT/$p.log"; rc=${PIPESTATUS[0]} ;;
        *)
            state >/dev/null || { echo "state failed"; exit 2; }
            cid="$(main_cid)"
            docker exec "$cid" rm -rf /tmp/fact_probes && docker cp "$HERE" "$cid:/tmp/fact_probes" >/dev/null
            docker exec -w /app "$cid" /opt/atlas-grader/bin/python -u "/tmp/fact_probes/$p.py" 2>&1 | tee "$OUT/$p.log"
            rc=${PIPESTATUS[0]} ;;
    esac
    [ "$rc" = 0 ] || status=1
done
exit $status
