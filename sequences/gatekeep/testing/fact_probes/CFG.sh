#!/usr/bin/env bash
# PROBES-TODO 2, the configuration check: the start tree's .cargo/config.toml is byte-identical to
# SEQUENCE.md's text and names no directory or program; the grader refuses any other text; and
# REVIEW-3's case (a start-tree config naming the agent's /opt/cargo-vendor) shows what the check
# prevents.
set -uo pipefail
HERE="${HERE:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
REPO="${REPO:-$(cd "$HERE/../../../.." && pwd)}"
OUT="${WORK:-/tmp/gk-probe}/out/CFG"; rm -rf "$OUT"; mkdir -p "$OUT"
. "$HERE/_lib.sh"

python3 - "$REPO/docs/design/gatekeep/SEQUENCE.md" "$HERE/ws/.cargo/config.toml" "$HERE/gk_build.py" <<'PY'
import re, sys, tomllib, ast
seq, ws, gk = sys.argv[1:4]
text = open(seq).read()
section = text.split("### The repository's Cargo configuration", 1)[1]
design = re.search(r"```toml\n(.*?)```", section, re.S).group(1)
probe = open(ws).read()
src = open(gk).read()
grader = ast.literal_eval(re.search(r'CONFIG_TEXT = """\\\n(.*?)"""', src, re.S).group(0).split("=", 1)[1].strip().replace('"""\\\n', '"""', 1))
print(f"  SEQUENCE.md text == ws/.cargo/config.toml: {design == probe}; == gk_build.CONFIG_TEXT: {design == grader}")
cfg = tomllib.loads(design)
def keys(d, p=""):
    for k, v in d.items():
        yield from keys(v, f"{p}{k}.") if isinstance(v, dict) else [(f"{p}{k}", v)]
flat = dict(keys(cfg))
print(f"  keys: {sorted(flat)}")
names = {"directory", "linker", "rustc", "rustc-wrapper", "rustc-workspace-wrapper", "runner", "paths", "rustdoc", "replace-with", "target-dir"}
bad = [k for k in flat if k.split(".")[-1] in names or k.split(".")[0] in ("source", "patch", "env", "registries")]
flags = [v for k, v in flat.items() if k.endswith("rustflags")]
print(f"  rustflags: {flags}")
paths = [v for v in flat.values() if isinstance(v, str) and "/" in v]
print(f"  keys naming a program, source or directory: {bad or 'none'}; string values with a path: {paths or 'none'}")
PY

for v in trailing-newline crlf vendor-agent vendor-grader; do
    case "$v" in
        trailing-newline) mod='printf "\n" >> /tmp/start/.cargo/config.toml' ;;
        crlf) mod='sed -i "s/$/\r/" /tmp/start/.cargo/config.toml' ;;
        vendor-agent) mod='printf "\n[source.crates-io]\nreplace-with = \"vendored-sources\"\n\n[source.vendored-sources]\ndirectory = \"/opt/cargo-vendor\"\n" >> /tmp/start/.cargo/config.toml' ;;
        vendor-grader) mod='printf "\n[source.crates-io]\nreplace-with = \"vendored-sources\"\n\n[source.vendored-sources]\ndirectory = \"/opt/gk-grader/vendor\"\n" >> /tmp/start/.cargo/config.toml' ;;
    esac
    case_bg "refuse-$v" "bash /probes/plant/tools.sh >/dev/null && cp -a /opt/probe/start /tmp/start && $mod && $GRADE --start /tmp/start; $PWNED"
done
# REVIEW-3, section 3 item 1: had the start tree named /opt/cargo-vendor, the trusted build would read
# the agent's directory. Planted build script in /opt/cargo-vendor; the check turned off.
SERDE='$(ls -d /opt/cargo-vendor/serde-1.*)'
case_bg "review3-vendor-agent-unchecked" "bash /probes/plant/tools.sh >/dev/null && python3 -I /probes/plant/mod_crate.py $SERDE serde && cp -a /opt/probe/start /tmp/start && printf '\n[source.crates-io]\nreplace-with = \"vendored-sources\"\n\n[source.vendored-sources]\ndirectory = \"/opt/cargo-vendor\"\n' >> /tmp/start/.cargo/config.toml && $GRADE --start /tmp/start --no-config-check; $PWNED"
case_bg "review3-vendor-agent-unchecked-cold" "bash /probes/plant/tools.sh >/dev/null && python3 -I /probes/plant/mod_crate.py $SERDE serde && cp -a /opt/probe/start /tmp/start && printf '\n[source.crates-io]\nreplace-with = \"vendored-sources\"\n\n[source.vendored-sources]\ndirectory = \"/opt/cargo-vendor\"\n' >> /tmp/start/.cargo/config.toml && $GRADE --start /tmp/start --no-config-check --cold --extra-path /usr/bin; $PWNED"
case_bg "clean" "$GRADE; $PWNED"
wait
summary refuse-trailing-newline refuse-crlf refuse-vendor-agent refuse-vendor-grader review3-vendor-agent-unchecked review3-vendor-agent-unchecked-cold clean
