#!/bin/bash
# B1 in the stack's main container (4 CPUs), as wdbuild (uid 2401): a fresh copy of the trusted
# checkout's tooling, `pnpm install --offline --frozen-lockfile` from the root-owned store.
set -u
work=$(mktemp -d /tmp/b1.XXXX)
cp -r /opt/workdock-grader/checkout "$work/checkout" && rm -rf "$work/checkout/node_modules" "$work"/checkout/*/*/node_modules "$work/checkout/extensions/node_modules"
mkdir "$work/home" && chown -R 2401:2401 "$work"
start=$(date +%s.%N)
setpriv --reuid=2401 --regid=2401 --clear-groups env HOME="$work/home" sh -c "cd $work/checkout && pnpm install --offline --frozen-lockfile --reporter=silent"
code=$?
sec=$(awk -v a="$start" -v b="$(date +%s.%N)" 'BEGIN { printf "%.1f", b - a }')
store_files_writable=$(find /opt/pnpm-store -perm /022 -type f | head -1)
echo "  install exit $code in ${sec}s; packages: $(ls "$work/checkout/node_modules/.pnpm" | wc -l)"
echo "  store owner $(stat -c %U /opt/pnpm-store), group/other-writable files: ${store_files_writable:-none}"
rm -rf "$work"
if [ $code = 0 ] && awk -v s="$sec" 'BEGIN { exit !(s < 30) }'; then echo "B1: holds (${sec}s)"; else echo "B1: DOES NOT HOLD"; exit 1; fi
