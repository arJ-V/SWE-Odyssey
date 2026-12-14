#!/usr/bin/env bash
# B6 (PROBES-TODO 6): explicit environment beats files. Each key B1 part B showed neutralized is
# planted again in /.cargo with the ancestor check off and the pinned environment left out, to show
# the planted file was live; then cg.run_repo's handling of empty values; then the empty runner.
set -uo pipefail
HERE="${HERE:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
OUT="${WORK:-/tmp/gk-probe}/out/B6"; rm -rf "$OUT"; mkdir -p "$OUT"
. "$HERE/_lib.sh"
KIT="bash /probes/plant/tools.sh >/dev/null"
cases=()
for key in rustc-wrapper workspace-wrapper rustc linker rustflags target-rustflags host-linker; do
    for mode in env no-env; do
        c="$key-$mode"; cases+=("$c")
        flags="--no-ancestor-check"; [ $mode = no-env ] && flags="$flags --no-env --env CARGO_BUILD_TARGET=x86_64-unknown-linux-musl"
        # no-env: also without the image's own CARGO_TARGET_<musl>_LINKER, which run_repo passes on.
        unset_img=""; [ $mode = no-env ] && unset_img="env -u CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_LINKER"
        case_bg "$c" "$KIT && bash /probes/plant/cfg.sh / $key && $unset_img $GRADE $flags --extra-path /usr/bin; $PWNED"
    done
done
case_bg empty-runner "$GRADE --empty-runner"
case_run run-repo "python3 -I -c '
import os, sys
sys.path.insert(0, \"/tests/atlas\")
os.environ[\"ATLAS_RUN_HOMES\"] = \"/var/lib/odyssey-run-homes/step-1\"
os.makedirs(os.environ[\"ATLAS_RUN_HOMES\"], mode=0o755)
os.environ[\"RUSTC_WRAPPER\"] = \"/opt/evil/wrapper\"   # as if the container environment had one
import compose_grader as cg
home = cg.run_home(\"gkbuild\")
probe = \"import os, json; print(json.dumps({k: os.environ.get(k) for k in (\\\"RUSTC_WRAPPER\\\", \\\"RUSTC_WORKSPACE_WRAPPER\\\", \\\"CARGO_BUILD_RUSTC_WRAPPER\\\", \\\"RUSTUP_TOOLCHAIN\\\", \\\"PATH\\\")}), os.getuid())\"
code, out = cg.run_repo(sys.executable, \"-I\", \"-c\", probe, user=\"gkbuild\", identity=None, tree=home, home=home,
                        env={\"RUSTC_WRAPPER\": \"\", \"RUSTC_WORKSPACE_WRAPPER\": \"\", \"CARGO_BUILD_RUSTC_WRAPPER\": \"\", \"PATH\": \"/opt/gk-grader/rust/bin\"})
print(\"run_repo:\", code, out.strip())
'"
wait
summary "${cases[@]}" empty-runner
grep -h "run_repo:" "$OUT/run-repo.out" | sed 's/^/  /'
python3 -c "import json,sys; r=next(json.loads(l) for l in open(sys.argv[1]) if l.startswith('{\"step\"')); print('  empty-runner errors:', r['errors'][:1])" "$OUT/empty-runner.out"
