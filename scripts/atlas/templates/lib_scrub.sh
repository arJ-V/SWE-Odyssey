# Grader scratch in main's shared temporary directories (docs/design/GRADER-SCRATCH-AUDIT.md),
# included into setup.sh and test.sh of both platforms by compile_atlas.py.
#
# One container serves every step of a chain, so whatever a grader leaves in /tmp, /var/tmp or
# /dev/shm would reach the next step's agent. Grader helpers make every directory as
# $ODYSSEY_SCRATCH_ROOT/odyssey-grade-*; the code under test that graders run is `nobody`
# (65534, with HOME=/tmp on atlas) and the graders' own accounts have the uids of
# [platform].accounts (ODYSSEY_GRADER_UIDS). scrub_grader_scratch removes that prefix and every
# file or directory those accounts own in the shared temporary directories: setup.sh before the
# agent's turn, test.sh once grading ends. Root's files (the agent works as root) stay.
: "${ODYSSEY_SCRATCH_ROOT:=/tmp}"
: "${ODYSSEY_SHARED_TMP_DIRS:=/tmp /var/tmp /dev/shm}"
: "${ODYSSEY_GRADER_UIDS:=}"

scrub_grader_scratch() {
    local dir uid
    local -a dirs owners=(-uid 65534)
    rm -rf "$ODYSSEY_SCRATCH_ROOT"/odyssey-grade-*
    for uid in $ODYSSEY_GRADER_UIDS; do owners+=(-o -uid "$uid"); done
    read -r -a dirs <<< "$ODYSSEY_SHARED_TMP_DIRS"
    for dir in "${dirs[@]}"; do
        if [ -d "$dir" ] && [ ! -L "$dir" ]; then
            find "$dir" -xdev -mindepth 1 \( "${owners[@]}" \) -prune -exec rm -rf {} + 2>/dev/null || true
        fi
    done
}

# Every path in the shared temporary directories, sorted bytewise (one per line).
list_shared_tmp() {
    local dir
    local -a dirs
    read -r -a dirs <<< "$ODYSSEY_SHARED_TMP_DIRS"
    for dir in "${dirs[@]}"; do
        if [ -d "$dir" ] && [ ! -L "$dir" ]; then find "$dir" -xdev -mindepth 1 -print 2>/dev/null; fi
    done | LC_ALL=C sort
}

# new_shared_tmp <listing from before grading>: the paths that appeared since and are still
# there, only the topmost of each new tree (the agent's processes are gone while graders run, so
# these are the graders').
new_shared_tmp() {
    list_shared_tmp | LC_ALL=C comm -13 "$1" - | awk '
        { p = $0; skip = 0
          while (match(p, /\/[^\/]*$/) && RSTART > 1) { p = substr(p, 1, RSTART - 1); if (p in seen) { skip = 1; break } }
          if (!skip) { seen[$0] = 1; print } }'
}
