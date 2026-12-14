#!/usr/bin/env bash
# Run the featurely platform fact probes in the sequence's own images and print each one's
# observations. From the repository root, with the probe stack up
# (scripts/atlas/devstack.py up sequences/featurely/testing/base_probe):
#
#   bash sequences/featurely/testing/fact_probes/run_all.sh [P1 P2 ...]
#
# DuckDB and Python facts run in the main image with no network (docker run --network none),
# TZ=America/Chicago, as root, or as `nobody` (uid 65534) for P17 (HOME exists) and P18
# (HOME=/nonexistent, as /etc/passwd gives nobody). Redis facts run in the stack's main container
# as the grader (devstack.py sh --verifier), with the builder identity the platform issued.
set -uo pipefail
SEQ=sequences/featurely/testing/base_probe
PROJECT=atlasdev-featurely-probe
IMAGE="$PROJECT-main"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
probes="${*:-P1 P2 P3 P4 P5 P6 P7 P8 P9 P10 P11 P12 P13 P14 P15 P16 P17 P18}"
PY=/opt/featurely-venv/bin/python
status=0

offline() {
    docker run --rm --network none -v "$HERE:/probes:ro" -w /probes -e TZ=America/Chicago "$@"
}

for p in $probes; do
    echo "== $p"
    case "$p" in
        P9|P10|P11|P12|P13|P14)
            MAIN="$(docker ps -q --filter label=com.docker.compose.project=$PROJECT --filter label=com.docker.compose.service=main)"
            [ -n "$MAIN" ] || { echo "the probe stack is not up" >&2; exit 2; }
            docker exec "$MAIN" rm -rf /tmp/fact_probes && docker cp "$HERE" "$MAIN:/tmp/fact_probes"
            uv run -q --python 3.12 python scripts/atlas/devstack.py sh --verifier "$SEQ" -- \
                "$PY" -B "/tmp/fact_probes/$p.py" || status=1 ;;
        P17)
            offline --user 65534:65534 -e HOME=/tmp/p17-home --entrypoint sh "$IMAGE" -c \
                "mkdir -p /tmp/p17-home && exec $PY -B /probes/P17.py" || status=1 ;;
        P18)
            offline --user 65534:65534 -e HOME=/nonexistent "$IMAGE" "$PY" -B /probes/P18.py || status=1 ;;
        *)
            offline "$IMAGE" "$PY" -B "/probes/$p.py" || status=1 ;;
    esac
done
exit $status
