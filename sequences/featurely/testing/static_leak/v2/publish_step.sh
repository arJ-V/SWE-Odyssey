#!/bin/bash
# publish_step.sh T RUN "REF[ --amend]"...: apply the prober's patch to the start tree, run the release
# step the prober named (featctl publish), write patch.diff = patch + lock change (original kept as
# patch.prober.diff). OUT and TREES override the first round's directories (the v2 re-probe:
# OUT=$S/ft-v2/static_leak_v2 TREES=$S/ft-v2/static_leak_v2_trees).
S=/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad
TOOLS=/Users/arjunverma/Documents/GitHub/SWE-Odyssey/sequences/featurely/environment/featurely-tools
T=$1; R=$2; shift 2
OUT=${OUT:-$S/static_leak}; TREES=${TREES:-$S/static_leak_trees}
D=$OUT/featurely/$T/run-$R
[ -f $D/patch.prober.diff ] || cp $D/patch.diff $D/patch.prober.diff
W=$(mktemp -d)/tree; rsync -a $TREES/featurely-$T/ $W/
cd $W; git init -q; git add -A; git -c user.name=x -c user.email=x@x commit -qm start
if git apply $D/patch.prober.diff 2>/dev/null; then how=apply; elif git apply --recount $D/patch.prober.diff 2>/dev/null; then how=recount;
elif git apply --recount -C1 --ignore-whitespace $D/patch.prober.diff 2>/dev/null; then how=C1;
else patch -p1 --fuzz=3 --no-backup-if-mismatch -s < $D/patch.prober.diff >/dev/null 2>&1; how=fuzz; [ -n "$(find . -name '*.rej' -not -path './.git/*')" ] && { echo "$T/$R: patch does not apply"; exit 1; }; fi
for step in "$@"; do
  ref=${step%% *}; rest=${step#"$ref"}
  if [ -n "$rest" ]; then out=$(FEATURELY_REPO=$W FEATURELY_NOW=2026-03-02T06:00:00Z uv run -q --no-project --with pyyaml --with duckdb==1.1.3 --with redis==5.2.1 --python 3.12 python -I -B $TOOLS/bin/featctl publish $ref --amend "release step named by the prober" 2>&1)
  else out=$(FEATURELY_REPO=$W FEATURELY_NOW=2026-03-02T06:00:00Z uv run -q --no-project --with pyyaml --with duckdb==1.1.3 --with redis==5.2.1 --python 3.12 python -I -B $TOOLS/bin/featctl publish $ref 2>&1); fi
  echo "$T/$R ($how): publish $step -> $(echo "$out" | head -1)"
done
git add -A; git diff --cached HEAD > $D/patch.diff
