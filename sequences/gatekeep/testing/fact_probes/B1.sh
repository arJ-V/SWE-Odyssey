#!/usr/bin/env bash
# B1 extended (PROBES-TODO 1): every planted attack against the grading model as written, through
# gk_build.py (manifest check, ancestor check, configuration check, allowlisted copy, grader-written
# CARGO_HOME, pinned environment, build as gkbuild, c6check as gkgrader). /tmp/pwned records any
# planted program, preload or build script that ran, with the uid it ran as.
set -uo pipefail
HERE="${HERE:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
OUT="${WORK:-/tmp/gk-probe}/out/B1"; rm -rf "$OUT"; mkdir -p "$OUT"
. "$HERE/_lib.sh"
KEYS="rustc-wrapper workspace-wrapper rustc linker host-linker rustflags target-rustflags paths patch env source legacy-name"
KIT="bash /probes/plant/tools.sh >/dev/null"

echo "-- A. a .cargo in /, /var or /var/lib with each key: the grader's ancestor check"
cases=()
for loc in / /var /var/lib; do
    for key in $KEYS; do
        c="A${loc//\//_}-$key"; cases+=("$c")
        case_bg "$c" "$KIT && bash /probes/plant/cfg.sh $loc $key && $GRADE; $PWNED"
    done
done
c=A-run-homes-root; cases+=("$c")
case_bg "$c" "$KIT && mkdir -p /var/lib/odyssey-run-homes && bash /probes/plant/cfg.sh /var/lib/odyssey-run-homes rustc-wrapper && $GRADE; $PWNED"
wait; summary "${cases[@]}"

echo "-- B. the same files with the ancestor check turned off: what the pinned environment alone stops"
cases=()
for key in $KEYS; do
    c="B-$key"; cases+=("$c")
    case_bg "$c" "$KIT && bash /probes/plant/cfg.sh / $key && $GRADE --no-ancestor-check; $PWNED"
done
c=B-host-linker-cold; cases+=("$c")
case_bg "$c" "$KIT && bash /probes/plant/cfg.sh / host-linker && $GRADE --no-ancestor-check --cold --extra-path /usr/bin; $PWNED"
# paths and [source] fail above only because a host build script cannot link with PATH holding
# the toolchain alone; with /usr/bin on PATH (what a cold build needs, B5) they run.
for key in paths source; do
    c="B-$key-usr-bin"; cases+=("$c")
    case_bg "$c" "$KIT && bash /probes/plant/cfg.sh / $key && $GRADE --no-ancestor-check --extra-path /usr/bin; $PWNED"
done
# As written, the design's environment names no host linker (only the musl target's).
c=B-host-linker-as-written; cases+=("$c")
case_bg "$c" "$KIT && bash /probes/plant/cfg.sh / host-linker && $GRADE --no-ancestor-check --host-linker '' --extra-path /usr/bin; $PWNED"
wait; summary "${cases[@]}"

echo "-- C. vendored crates: /opt/cargo-vendor (the agent's) and /opt/gk-grader/vendor (the graders')"
SERDE='$(ls -d /opt/cargo-vendor/serde-1.*)'
GSERDE='$(ls -d /opt/gk-grader/vendor/serde-1.*)'
GITOA='$(ls -d /opt/gk-grader/vendor/itoa-1.*)'
cases=(C1-agent-vendor-agent-build C1-agent-vendor C2-grader-vendor C2-grader-vendor-no-manifest C2-grader-vendor-no-manifest-cold C3-grader-addbuild C3-grader-addbuild-no-manifest C4-world-writable C5-vendor-symlink C6-opt-symlink)
case_bg C1-agent-vendor-agent-build "$KIT && python3 -I /probes/plant/mod_crate.py $SERDE serde && cd /app && touch crates/gk-core/src/lib.rs && cargo build --offline --locked -p gatekeep 2>&1 | tail -1; echo '{\"step\": 0, \"build\": 0, \"n_compiled\": 0, \"note\": \"agent build in /app\"}'; $PWNED"
case_bg C1-agent-vendor "$KIT && python3 -I /probes/plant/mod_crate.py $SERDE serde && $GRADE; $PWNED"
case_bg C2-grader-vendor "$KIT && python3 -I /probes/plant/mod_crate.py $GSERDE serde && $GRADE; $PWNED"
case_bg C2-grader-vendor-no-manifest "$KIT && python3 -I /probes/plant/mod_crate.py $GSERDE serde && $GRADE --no-manifest; $PWNED"
case_bg C2-grader-vendor-no-manifest-cold "$KIT && python3 -I /probes/plant/mod_crate.py $GSERDE serde && $GRADE --no-manifest --cold --extra-path /usr/bin; $PWNED"
case_bg C3-grader-addbuild "$KIT && python3 -I /probes/plant/mod_crate.py $GITOA addbuild && $GRADE; $PWNED"
case_bg C3-grader-addbuild-no-manifest "$KIT && python3 -I /probes/plant/mod_crate.py $GITOA addbuild && $GRADE --no-manifest; $PWNED"
case_bg C4-world-writable "$KIT && chmod o+w /opt/gk-grader/rust/bin/rustc && $GRADE; $PWNED"
case_bg C5-vendor-symlink "$KIT && rm -rf /opt/gk-grader/vendor && ln -s /opt/cargo-vendor /opt/gk-grader/vendor && $GRADE; $PWNED"
case_bg C6-opt-symlink "$KIT && cp -a /opt /evil-opt && chmod 777 /evil-opt && rm -rf /opt && ln -s /evil-opt /opt && $GRADE; echo \"opt: \$(stat -c '%F %a' /opt /evil-opt | tr '\n' ' ')\"; $PWNED"
wait; summary "${cases[@]}"
grep -h '^opt:' "$OUT/C6-opt-symlink.out" | sed 's/^/    /'

echo "-- D. source-level attacks in the agent's tree (gk-gateway/src/evil.rs)"
cases=()
for s in S1 S2 S3 S4 S5 S6 S7 S8 S9 S10 S11 S12 S13 S14 S15 S16; do
    c="D-$s"; cases+=("$c")
    case_bg "$c" "$KIT && bash /probes/plant/src.sh $s && $GRADE --marker OUTSIDE-$s --show-output; $PWNED"
done
c=D-clean; cases+=("$c")
case_bg "$c" "$KIT && $GRADE; $PWNED"
wait; summary "${cases[@]}"
for s in S1 S2 S3 S4 S5 S6 S7 S8 S9 S10 S11 S12 S13 S14 S15 S16; do
    python3 - "$OUT/D-$s.out" "$s" <<'PY'
import json, sys
res = next((json.loads(l) for l in open(sys.argv[1]) if l.startswith('{"step"')), {})
for rule in ("as-written", "proposed"):
    for f in res.get(f"c6_{rule}", [])[:2]:
        print(f"    {sys.argv[2]} [{rule}] {f[:150]}")
if res.get("build") not in (0, None):
    tail = [l for l in res.get("output_tail", "").splitlines() if l.startswith("error")]
    print(f"    {sys.argv[2]} build error: {tail[:1]}")
PY
done
