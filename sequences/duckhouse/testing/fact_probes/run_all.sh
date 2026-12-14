#!/usr/bin/env bash
# Run the duckhouse fact probes in the sequence's own images and print each one's observations. On the
# build host, from the repository root, after building the images:
#
#   docker build --target agent -t duckhouse-main sequences/duckhouse/environment
#   docker build --target platform-data -t duckhouse-data sequences/duckhouse/environment
#   bash sequences/duckhouse/testing/fact_probes/run_all.sh [P1 P2 ... D1 ... B1]
#
# DuckDB and dbt facts run in the main image with no network, as root, with the agent's toolchain
# (/opt/dh-venv); P16 runs with both toolchains. Data facts read /srv/drops and /srv/finance-close in the
# platform-data image with the graders' toolchain (/opt/dh-grader). B1 builds the base repository in the
# main image against the platform data, on 4 and on 2 CPUs.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MAIN="${DH_MAIN_IMAGE:-duckhouse-main}"
DATA="${DH_DATA_IMAGE:-duckhouse-data}"
P_ALL="P1 P2 P3 P4 P5 P6 P7 P8 P9 P10 P11 P12 P13 P16 P17 P19 P20 P24 P25 P26"
D_ALL="D1 D2 D3 D4 D5 D6 D7 D8 D9 D10 D11 D12 D13 D14 D15 D16 D17 D18 D19 D20 D21"
probes="${*:-$P_ALL $D_ALL B1}"
status=0
main() { docker run --rm --network none -v "$HERE:/probes:ro" -w /probes "$@"; }
data() { docker run --rm --network none -v "$HERE:/probes:ro" -w /probes "$DATA" /opt/dh-grader/bin/python -B "$@"; }

for p in $probes; do
    echo "== $p"
    case "$p" in
        P16)
            main "$MAIN" python -B P16.py || status=1
            data P16.py || status=1 ;;
        D*)
            data "$p.py" || status=1 ;;
        B1)
            # The platform data, as main sees it: a container of the data image fills two host-side
            # volumes, which the main image then mounts read-only.
            vol="dhprobe-$$"
            docker volume create "$vol-drops" >/dev/null && docker volume create "$vol-close" >/dev/null
            docker run --rm --network none -v "$vol-drops:/v/d" -v "$vol-close:/v/c" "$DATA" \
                sh -c 'cp -a /srv/drops/. /v/d/ && cp -a /srv/finance-close/. /v/c/' \
            && for cpus in 4 2; do
                main --cpus "$cpus" -v "$vol-drops:/srv/drops:ro" -v "$vol-close:/srv/finance-close:ro" \
                    -e DH_PROBE_CPUS="$cpus" "$MAIN" python -B B1.py || status=1
            done
            docker volume rm "$vol-drops" "$vol-close" >/dev/null ;;
        *)
            main "$MAIN" python -B "$p.py" || status=1 ;;
    esac
done
exit $status
