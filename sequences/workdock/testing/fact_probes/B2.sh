#!/bin/bash
# B2 in the stack's main container (4 CPUs), as wdbuild: the base's source in a fresh trusted
# checkout, `tsc -b` then `vite build`, cold (no tsbuildinfo); then a second tree hard-linked from
# the same installed checkout (sharing node_modules) built the same way.
set -u
work=$(mktemp -d /tmp/b2.XXXX)
cp -r /opt/workdock-grader/checkout "$work/a"
tar -xzf /opt/odyssey/base.tar.gz -C "$work/a" ./packages ./extensions ./db
cp -al "$work/a" "$work/b"
mkdir "$work/home" && chown -R 2401:2401 "$work"
as() { setpriv --reuid=2401 --regid=2401 --clear-groups env HOME="$work/home" sh -c "$1"; }
timed() {
  local start; start=$(date +%s.%N)
  as "cd $1 && node_modules/.bin/tsc -b tsconfig.json && packages/client/node_modules/.bin/vite build --config packages/client/vite.config.ts --logLevel error" || return 1
  awk -v a="$start" -v b="$(date +%s.%N)" 'BEGIN { printf "%.1f", b - a }'
}
first=$(timed "$work/a") || { echo "B2: build failed"; exit 1; }
second=$(timed "$work/b") || { echo "B2: second build failed"; exit 1; }
echo "  first tree ${first}s, second tree ${second}s (nproc $(nproc), cgroup cpu.max $(cat /sys/fs/cgroup/cpu.max 2>/dev/null))"
rm -rf "$work"
if awk -v f="$first" -v s="$second" 'BEGIN { exit !(f < 60 && s < 40) }'; then echo "B2: holds"; else echo "B2: DOES NOT HOLD"; exit 1; fi
