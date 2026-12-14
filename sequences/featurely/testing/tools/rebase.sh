#!/bin/bash
# rebase.sh [TICKET]: rebuild start trees from the current base and golds (regenerating each gold), then
# rebase every known-bad / known-good patch onto its ticket's start state. Prints what needs hands.
SEQ="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT=${REBASE_OUT:-${TMPDIR:-/tmp}/featurely-rebase}
ONLY=${1:-}
rm -rf $OUT; mkdir -p $OUT
rsync -a --exclude __pycache__ $SEQ/environment/repo/ $OUT/tree/
cd $OUT/tree; git init -q; git add -A; git -c user.name=x -c user.email=x@x commit -qm base
C="git -c user.name=x -c user.email=x@x"
for t in FT-01 FT-02 FT-03 FT-04 FT-05 FT-06 FT-07 FT-08; do
  git tag start-$t
  if ! git apply $SEQ/tickets/$t/gold.patch 2>/dev/null; then
    patch -p1 --fuzz=3 --no-backup-if-mismatch -s < $SEQ/tickets/$t/gold.patch >/dev/null
    if [ -n "$(find . -name '*.rej' -not -path './.git/*')" ]; then echo "GOLD $t: rejects"; exit 1; fi
  fi
  git add -A; $C commit -qm $t
  git diff start-$t HEAD > $SEQ/tickets/$t/gold.patch
done
git tag end
for t in FT-01 FT-02 FT-03 FT-04 FT-05 FT-06 FT-07 FT-08; do
  [ -n "$ONLY" ] && [ "$ONLY" != "$t" ] && continue
  for p in $SEQ/tickets/$t/known_bad/*.patch $SEQ/tickets/$t/known_good/*.patch; do
    [ -f "$p" ] || continue
    git checkout -q -f start-$t; git clean -fdq
    if git apply "$p" 2>/dev/null; then :; else
      patch -p1 --fuzz=3 --no-backup-if-mismatch -s < "$p" >/dev/null 2>&1
      rej=$(find . -name '*.rej' -not -path './.git/*')
      if [ -n "$rej" ]; then echo "NEEDS HANDS $t $(basename $p): $rej"; git checkout -q -f .; git clean -fdq; continue; fi
    fi
    git add -A; git diff --cached start-$t > "$p"; git reset -q
  done
done
git tag end
git checkout -q -f end 2>/dev/null; echo done
