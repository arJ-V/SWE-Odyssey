#!/usr/bin/env bash
# B4 (PROBES-TODO 4): build times on 4 CPUs. The agent's rebuild in /app (its own environment,
# warm /var/cache/gatekeep/target) after an edit in gk-core, gk-auth or gk-limits; the grader's
# warm build (every workspace crate new, as at GK-08); a cold grader build; and the same with a
# gateway crate four times as large (the slot stack copied three more times and served), since the
# real base is larger than this probe workspace.
set -uo pipefail
HERE="${HERE:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
OUT="${WORK:-/tmp/gk-probe}/out/B4"; rm -rf "$OUT"; mkdir -p "$OUT"
. "$HERE/_lib.sh"
JOBS=1   # one at a time: timings
AGENT='t() { local s=$(date +%s.%N); cargo build --offline --locked -p gatekeep -p gk-devupstream >/tmp/b.log 2>&1 || { tail -5 /tmp/b.log; return 1; }; awk -v a="$s" -v b="$(date +%s.%N)" "BEGIN { printf \"%.1f\", b - a }"; }'
EDITS='
edit_core()   { sed -i "s/1_772_442_000_000/1_772_442_000_00$1/" crates/gk-core/src/clock.rs; }
edit_auth()   { sed -i "s/mac.update(b\"gk1.\");/mac.update(b\"gk1.\"); let _n$1 = $1;/" crates/gk-auth/src/token.rs; }
edit_limits() { sed -i "s/let rate_per_ms = /let _e$1 = $1; let rate_per_ms = /" crates/gk-limits/src/token_bucket.rs; }'
SCALE='scale() {
  G=/app/crates/gk-gateway/src
  for x in b c d; do
    cp -r $G/layers $G/layers_$x
    sed -i "s/crate::layers::/crate::layers_$x::/g; s/^use crate::layers::{/use crate::layers_$x::{/" $G/layers_$x/*.rs
    sed -i "s/^mod layers;/mod layers;\nmod layers_$x;/" $G/main.rs
    sed -n "/^pub fn build() -> Router {/,/^}/p" $G/stack.rs | sed "s/pub fn build()/pub fn build_$x()/; s/AuthLayer/crate::layers_$x::auth::AuthLayer/; s/LimitsLayer/crate::layers_$x::limits::LimitsLayer/; s/NormalizeLayer/crate::layers_$x::normalize::NormalizeLayer/; s/PolicyLayer/crate::layers_$x::policy::PolicyLayer/; s/TenantLayer/crate::layers_$x::tenant::TenantLayer/; s/TraceLayer/crate::layers_$x::trace::TraceLayer/" >> $G/stack.rs
    sed -i "s/^    let p = axum::serve(pl, app.into_make_service_with_connect_info::<SocketAddr>());/    if let Ok(port) = std::env::var(\"GK_EXTRA_$x\") { if let Ok(l) = tokio::net::TcpListener::bind((\"127.0.0.1\", port.parse::<u16>().unwrap_or(0))).await { tokio::spawn(async move { axum::serve(l, stack::build_$x().into_make_service_with_connect_info::<SocketAddr>()).await }); } }\n&/" $G/main.rs
  done
}'
for scale in 1 4; do
    pre=""; [ $scale = 4 ] && pre="scale && cargo build --offline --locked -p gatekeep -p gk-devupstream >/dev/null 2>&1 && "
    case_run "agent-x$scale" "$AGENT; $EDITS; $SCALE; cd /app && $pre for i in 1 2; do echo \"edit gk-core \$i: \$(edit_core \$i; t)s\"; echo \"edit gk-auth \$i: \$(edit_auth \$i; t)s\"; echo \"edit gk-limits \$i: \$(edit_limits \$i; t)s\"; done; echo \"no-op: \$(t)s\"; echo \"lines: \$(cat crates/*/src/*.rs crates/*/src/*/*.rs | wc -l)\""
    sed 's/^/  x'$scale' agent /' "$OUT/agent-x$scale.out"
    if [ $scale = 1 ]; then
        case_run "grader-warm-x1" "$GRADE"; case_run "grader-cold-x1" "$GRADE --cold --extra-path /usr/bin"
        case_run "agent-cold-x1" "$AGENT; cd /app && rm -rf /var/cache/gatekeep/target && echo \"agent cold: \$(t)s\""
        sed 's/^/  x1 /' "$OUT/agent-cold-x1.out"
    else
        # The grader's build of the 4x tree: target-sut is the 1x base's, so only the gateway differs.
        case_run "grader-warm-x4" "$SCALE; scale && $GRADE"; case_run "grader-cold-x4" "$SCALE; scale && $GRADE --cold --extra-path /usr/bin"
    fi
done
summary grader-warm-x1 grader-cold-x1 grader-warm-x4 grader-cold-x4
for c in grader-warm-x1 grader-cold-x1 grader-warm-x4 grader-cold-x4; do
    python3 -c "import json,sys; r=next(json.loads(l) for l in open(sys.argv[1]) if l.startswith('{\"step\"')); print('    ' + sys.argv[2] + ': ' + str(r['times']))" "$OUT/$c.out" "$c"
done
