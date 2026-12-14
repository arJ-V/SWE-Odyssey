#!/usr/bin/env bash
# B3 (PROBES-TODO 3): the image's target-sut (built at step-0's run-home paths) seeded at another
# step's paths; sources copied with the copy time and with their old mtimes; and how exactly the
# grading environment must match the one target-sut was built with.
set -uo pipefail
HERE="${HERE:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
OUT="${WORK:-/tmp/gk-probe}/out/B3"; rm -rf "$OUT"; mkdir -p "$OUT"
. "$HERE/_lib.sh"
RUST=/opt/gk-grader/rust
# A change in the agent's tree whose effect is visible in the binary, in a file dated 2020.
CHANGE="sed -i 's/\"ok\"/\"ok-B3-CHANGED\"/' /app/crates/gk-gateway/src/local.rs && touch -d 2020-01-01 /app/crates/gk-gateway/src/local.rs"
case_bg step3 "$GRADE --step 3"
case_bg step7 "$GRADE --step 7"
case_bg copy-time-mtime "$CHANGE && $GRADE --marker ok-B3-CHANGED"
case_bg old-mtimes-kept "$CHANGE && $GRADE --keep-mtimes --marker ok-B3-CHANGED"
case_bg env-rustc-other-path "cp -a $RUST /opt/rust-copy && $GRADE --no-manifest --env RUSTC=/opt/rust-copy/bin/rustc"
case_bg env-rustflags-reordered "$GRADE --env CARGO_ENCODED_RUSTFLAGS=\$(printf -- '-Clink-self-contained=yes\x1f-Clinker-flavor=ld.lld')"
case_bg env-no-host-linker "$GRADE --host-linker ''"
case_bg env-incremental-off "$GRADE --env CARGO_INCREMENTAL=0"
wait
summary step3 step7 copy-time-mtime old-mtimes-kept env-rustc-other-path env-rustflags-reordered env-no-host-linker env-incremental-off
python3 - "$OUT" <<'PY'
import json, sys, os
for c in ("step3", "copy-time-mtime", "old-mtimes-kept", "env-rustc-other-path", "env-rustflags-reordered"):
    r = next(json.loads(l) for l in open(os.path.join(sys.argv[1], c + ".out")) if l.startswith('{"step"'))
    print(f"    {c}: compiled {r['compiled'][:8]}{' ...' if r['n_compiled'] > 8 else ''}; times {r.get('times')}")
PY
