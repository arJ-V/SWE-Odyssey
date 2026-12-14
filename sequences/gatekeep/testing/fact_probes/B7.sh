#!/usr/bin/env bash
# B7 (PROBES-TODO 7): two grading runs at once on an 8-CPU host (cpuset 0-3 and 4-7, 6 GB each), each
# at GK-08 scale: every workspace crate's sources changed (a comment appended to every file), and
# the gateway crate four times as large (B4's scaling), then the build-side work in B7_trial.py.
set -uo pipefail
HERE="${HERE:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
OUT="${WORK:-/tmp/gk-probe}/out/B7"; rm -rf "$OUT"; mkdir -p "$OUT"
. "$HERE/_lib.sh"
SCALE=$(sed -n "/^SCALE='/,/^}'/p" "$HERE/B4.sh" | sed "1s/^SCALE='//; \$s/'\$//")
for scale in 1 4; do
    pre="for f in \$(find /app/crates -name '*.rs'); do echo '// GK-08' >> \$f; done"
    [ $scale = 4 ] && pre="$SCALE
scale; $pre"
    for trial in a b; do
        cpus=0-3; [ $trial = b ] && cpus=4-7
        docker run --rm --network none --cpuset-cpus "$cpus" --memory 6g -v "$HERE:/probes:ro" --label gk-probe=1 \
            "$IMAGE" bash -c "$pre
python3 -I /probes/B7_trial.py" > "$OUT/x$scale-$trial.out" 2>&1 &
    done
    wait
    for trial in a b; do echo "  x$scale trial $trial: $(grep '^{' "$OUT/x$scale-$trial.out" || tail -3 "$OUT/x$scale-$trial.out")"; done
done
