#!/usr/bin/env bash
# B5 (PROBES-TODO 5): musl with the toolchain's rust-lld, PATH holding only the toolchain, CARGO_HOME
# in gkbuild's run home. Also: which host linker build scripts and proc macros need, what a cold
# build runs from main's /usr, and a host-linker setting that fails closed instead.
set -uo pipefail
HERE="${HERE:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
OUT="${WORK:-/tmp/gk-probe}/out/B5"; rm -rf "$OUT"; mkdir -p "$OUT"
. "$HERE/_lib.sh"
BIN=/var/lib/odyssey-run-homes/step-3/gkbuild/.seeded/target-sut/x86_64-unknown-linux-musl/debug/gatekeep
INSPECT="echo \"file: \$(file -b $BIN | cut -d, -f1-6)\"; echo \"needed/interp: \$(readelf -d $BIN | grep -c NEEDED) \$(readelf -l $BIN | grep -c INTERP)\""
# The agent replaces main's cc with one that records its runs (it is root in main).
TROJAN_CC="install -m 666 /dev/null /tmp/pwned && mv /usr/bin/x86_64-linux-gnu-gcc-12 /usr/bin/gcc-real && printf '#!/bin/sh\necho \"cc uid=\$(/usr/bin/id -u)\" >> /tmp/pwned\nexec /usr/bin/gcc-real \"\$@\"\n' > /usr/bin/x86_64-linux-gnu-gcc-12 && chmod 755 /usr/bin/x86_64-linux-gnu-gcc-12"
case_bg warm "$GRADE --keep; $INSPECT"
case_bg warm-no-flavor "$GRADE --no-flavor"
case_bg warm-cargo-home-read-only "$GRADE --cargo-home-ro --show-output"
case_bg warm-trojan-cc "$TROJAN_CC && $GRADE; $PWNED"
case_bg cold-toolchain-path "$GRADE --cold --show-output"
case_bg cold-usr-bin "$GRADE --cold --extra-path /usr/bin --keep; $(echo "$INSPECT" | sed 's|seeded/target-sut|seeded/target-cold|g')"
case_bg cold-usr-bin-trojan-cc "$TROJAN_CC && $GRADE --cold --extra-path /usr/bin; $PWNED"
# Fail closed: target-sut built with a host linker path that exists only while the image builds it.
HOSTLINK="printf '#!/bin/sh\nexec /usr/bin/cc -B/usr/bin/ \"\$@\"\n' > /opt/gk-grader/host-link && chmod 755 /opt/gk-grader/host-link && python3 -I /opt/probe/gk_build.py build-sut --start /opt/probe/start --host-linker /opt/gk-grader/host-link >/dev/null && rm /opt/gk-grader/host-link && chmod -R a+rX /opt/gk-grader/target-sut"
case_bg failclosed-warm "$HOSTLINK && $TROJAN_CC && $GRADE --no-manifest --host-linker /opt/gk-grader/host-link; $PWNED"
case_bg failclosed-cold "$HOSTLINK && $TROJAN_CC && $GRADE --no-manifest --host-linker /opt/gk-grader/host-link --cold --extra-path /usr/bin; $PWNED"
# What the musl link reads: rust-lld's inputs during a warm build, traced (as gkbuild, probe only).
case_bg link-inputs "bash /probes/plant/trace_link.sh"
wait
summary warm warm-no-flavor warm-cargo-home-read-only warm-trojan-cc cold-toolchain-path cold-usr-bin cold-usr-bin-trojan-cc failclosed-warm failclosed-cold
for c in warm cold-usr-bin; do grep -E '^(file|needed)' "$OUT/$c.out" | sed "s/^/    $c: /"; done
python3 - "$OUT" <<'PY'
import json, sys, os
for c in ("warm-cargo-home-read-only", "cold-toolchain-path"):
    r = next(json.loads(l) for l in open(os.path.join(sys.argv[1], c + ".out")) if l.startswith('{"step"'))
    lines = [l for l in r.get("output_tail", "").splitlines() if "error" in l or "Blocking" in l or "ld" in l][:3]
    print(f"    {c}: build={r['build']} {lines}")
PY
echo "  link-inputs (strace of a warm build's link of gatekeep):"; sed 's/^/    /' "$OUT/link-inputs.out"
