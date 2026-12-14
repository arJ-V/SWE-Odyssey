#!/bin/bash
# B5: what a warm grading build executes, and what the gateway's link reads. A grade leaves its
# run home (--keep); then the same cargo build is traced as gkbuild with the grading environment
# (strace and setpriv are probe-only here; the grader itself goes through odyssey_drop).
python3 -I /opt/probe/gk_build.py grade --keep >/dev/null
H=/var/lib/odyssey-run-homes/step-3/gkbuild
touch $H/src/crates/gk-gateway/src/main.rs
cd $H/src
setpriv --reuid=2201 --regid=2201 --clear-groups env -i PATH=/opt/gk-grader/rust/bin HOME=$H \
    CARGO_HOME=$H/cargo-home CARGO_TARGET_DIR=$H/.seeded/target-sut RUSTC=/opt/gk-grader/rust/bin/rustc \
    CARGO_BUILD_TARGET=x86_64-unknown-linux-musl \
    CARGO_ENCODED_RUSTFLAGS=$(printf -- '-Clinker-flavor=ld.lld\x1f-Clink-self-contained=yes') \
    CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_LINKER=/opt/gk-grader/rust/lib/rustlib/x86_64-unknown-linux-gnu/bin/rust-lld \
    CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER=/usr/bin/cc \
    /usr/bin/strace -f -qq -e trace=execve,openat -e signal=none -o /tmp/trace \
    /opt/gk-grader/rust/bin/cargo build --offline --locked -p gatekeep >/dev/null 2>&1
echo "exit $?"
echo "executed:"; grep 'execve("' /tmp/trace | grep -v ENOENT | grep -oE 'execve\("[^"]+"' | sed 's/execve("//; s/"$//' | sort | uniq -c | sed 's/^/  /'
lld=$(grep -E 'execve\("[^"]*rust-lld' /tmp/trace | awk '{print $1}' | sort -u)
echo "link inputs (.o/.a rust-lld opened), by directory:"
grep "^$lld " /tmp/trace | grep openat | grep -v ENOENT | grep -oE '"[^"]+\.(a|o)"' | tr -d '"' | xargs -n1 dirname | sort | uniq -c | sed 's/^/  /'
