#!/usr/bin/env bash
# gatekeep fact probes (BUILD phase 1). On a Linux Docker host, from the repository root:
#
#   bash sequences/gatekeep/testing/fact_probes/run_all.sh [image] [B1 CFG B3 B4 B5 B6 B7 B8 DB UPSH]
#   bash sequences/gatekeep/testing/fact_probes/run_all.sh P1 P3 P4 P5 P6 D UP PLANTED
#
# The second line is the platform and data facts and the planted defects, on the sequence's own
# images (_stack.py): build them first with
#   docker build --target agent -t gk-env-agent sequences/gatekeep/environment
#   docker build --target grader-tool -t gk-env-grader sequences/gatekeep/environment
#
# `image` stages a build context in $WORK (vendors ws/Cargo.lock with the network, copies the
# platform's compose_grader.py and odyssey_drop.py with the design's accounts) and builds the probe
# image `gk-probe` (Dockerfile). Every probe then runs in throwaway containers of that image with no
# network, as root (the agent's power over main), and grades through gk_build.py, which drops to
# gkbuild (2201) and gkgrader (2202) through odyssey_drop.py exactly as compose_grader does on a
# trial. DB and UP also start postgres:17.12-alpine (toy-compose's digest) on a private network.
# Containers are removed when each probe ends.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../../../.." && pwd)"
WORK="${WORK:-/tmp/gk-probe}"
probes="${*:-image B1 CFG B3 B4 B5 B6 B7 B8 DB UPSH P1 P3 P4 P5 P6 D UP PLANTED}"
export HERE REPO WORK
status=0

stage_image() {
    local ctx="$WORK/ctx"
    mkdir -p "$ctx/grader-lib"
    rsync -a --delete "$HERE/ws/" "$ctx/ws/"
    rsync -a --delete --exclude target "$HERE/c6check/" "$ctx/c6check/"
    cp "$HERE/Dockerfile" "$HERE/gk_build.py" "$ctx/"
    cp "$REPO/scripts/atlas/templates/compose/compose_grader.py" "$REPO/scripts/atlas/templates/compose/odyssey_drop.py" "$ctx/grader-lib/"
    echo '{"gkbuild": 2201, "gkgrader": 2202}' > "$ctx/grader-lib/accounts.json"
    docker build -q --target toolchain -t gk-probe-tc "$ctx" >/dev/null || return 1
    if ! cmp -s "$HERE/ws/Cargo.lock" "$WORK/vendor.lock" 2>/dev/null; then
        docker run --rm -v "$ctx:/w" gk-probe-tc rm -rf /w/vendor
        docker run --rm --user "$(id -u):$(id -g)" -e CARGO_HOME=/tmp/cargo-home -v "$ctx:/w" -w /w/ws gk-probe-tc \
            sh -c 'cargo vendor --locked --versioned-dirs --config net.offline=false /w/vendor >/dev/null 2>&1 && chmod -R a+rX /w/vendor' || return 1
        cp "$HERE/ws/Cargo.lock" "$WORK/vendor.lock"
    fi
    local start=$(date +%s)
    docker build -t gk-probe "$ctx" > "$WORK/image-build.log" 2>&1 || { tail -30 "$WORK/image-build.log"; return 1; }
    echo "  image built in $(( $(date +%s) - start ))s; $(docker image inspect gk-probe --format '{{.Size}}' | awk '{printf "%.2f GB", $1/1e9}')"
    grep -E '"build_sut"|"entries"' "$WORK/image-build.log" | sed 's/^/  /' | cut -c1-300
}

for p in $probes; do
    echo "== $p"
    case "$p" in
        image) stage_image || status=1 ;;
        B1|CFG|B3|B4|B5|B6|B7|DB) bash "$HERE/$p.sh" || status=1 ;;
        UPSH) bash "$HERE/UP.sh" || status=1 ;;
        P1|P3|P4|P5|P6|D|D1|D2|D4|D6|D8|UP|PLANTED) (cd "$HERE" && python3 "$p.py") || status=1 ;;
        B8) python3 "$HERE/B8.py" "$REPO" || status=1 ;;
        *) echo "unknown probe $p"; status=1 ;;
    esac
done
exit $status
