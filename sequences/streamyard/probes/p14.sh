#!/bin/bash
# P14 (run in main as root, 4 CPUs): Go offline builds of the synthetic base-size module, as
# nobody and as the grader account, with a fresh, a seeded-warm and an incremental build cache.
set -euo pipefail
W=/tmp/p14; rm -rf $W; mkdir -p $W/home
python3 /probes/p14_gen.py $W/src
cp -a $W/src $W/grader-src
mkdir -p $W/cold && chown -R nobody $W/src $W/home $W/cold
ms() { echo $(( ($(date +%s%N) - $1) / 1000000 )); }
gobuild() { # <user> <cache> <dir> <cmd>
  runuser -u "$1" -- env -i HOME=$W/home GOCACHE="$2" GOMODCACHE=/go/pkg/mod GOFLAGS=-mod=mod GOPROXY=off \
    GOTOOLCHAIN=local CGO_ENABLED=0 PATH=/usr/local/go/bin:/usr/bin:/bin bash -c "cd $3 && $4"; }
# 1. no build cache at all (module cache warm)
s=$(date +%s%N); gobuild nobody $W/cold $W/src "go build ./..." ; echo "p14_cold_no_cache_ms=$(ms $s)"
# 2. the image's warm cache (built as root at image build), seeded for nobody (cg.seed_cache copy)
s=$(date +%s%N); env GOCACHE=/tmp/p14-imagecache GOFLAGS=-mod=mod GOPROXY=off bash -c "cd $W/grader-src && go build ./... && go test -count=1 -run XXX ./... >/dev/null"; echo "p14_image_warm_build_ms=$(ms $s)"
s=$(date +%s%N); cp -a /tmp/p14-imagecache $W/seeded && chown -R nobody $W/seeded; echo "p14_seed_cache_copy_ms=$(ms $s) size=$(du -sh $W/seeded | cut -f1)"
touch -d '2026-12-06 12:00' $(find $W/src -name '*.go')   # a fresh tree: new mtimes, same content
s=$(date +%s%N); gobuild nobody $W/seeded $W/src "go build ./..."; echo "p14_first_build_seeded_ms=$(ms $s)"
# 3. incremental: a leaf edit and a core edit
echo "func ProbeLeaf() int { return 1 }" >> $W/src/internal/refunds/f0.go
s=$(date +%s%N); gobuild nobody $W/seeded $W/src "go build ./..."; echo "p14_incremental_leaf_ms=$(ms $s)"
echo "func ProbeCore() int { return 2 }" >> $W/src/pkg/consume/f0.go
s=$(date +%s%N); gobuild nobody $W/seeded $W/src "go build ./..."; echo "p14_incremental_core_ms=$(ms $s)"
# 4. go test ./... (results not cached)
s=$(date +%s%N); gobuild nobody $W/seeded $W/src "go test -count=1 ./... >/dev/null"; echo "p14_go_test_ms=$(ms $s)"
# 5. the trusted build of streamctl as the grader account from a copy with a seeded cache
mkdir -p $W/trusted && cp -a $W/grader-src $W/trusted/src && cp -a /tmp/p14-imagecache $W/trusted/cache && chown -R sygrader $W/trusted
s=$(date +%s%N); gobuild sygrader $W/trusted/cache $W/trusted/src "go build -trimpath -o /tmp/p14/trusted/streamctl ./cmd/streamctl"; echo "p14_trusted_streamctl_ms=$(ms $s)"
s=$(date +%s%N); gobuild sygrader $W/trusted/cache $W/trusted/src "go build -trimpath -o /tmp/p14/trusted/bin/ ./cmd/..."; echo "p14_trusted_all_cmds_ms=$(ms $s)"
