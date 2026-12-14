# The grader's reset of the services and the clean-start check, included into test.sh of both
# platforms (docs/design/PLATFORMS.md, "Grading a release" and "Clean start"). Uses ERROR, WORK,
# TICKET_DIR, CREDS_ISSUED, ATLAS_VERIFY_TOKEN, grader_exec and ctl_request of the including script.

: "${ODYSSEY_GRADE_RESET:=0}"
: "${ODYSSEY_CLEAN_START:=}"
: "${ODYSSEY_CLEAN_START_TIMEOUT_SEC:=300}"

# A ticket graded from production (`[grading] reset_services = true`): the controller's grade-reset,
# the same restore as setup's reset, now that nothing of the agent's runs. Before the grader's
# identity is fetched, since a restore takes every identity in the services away and the
# builder's is issued anew.
reset_services() {
    local answer
    [ "$ODYSSEY_GRADE_RESET" = 1 ] || return 0
    answer="$(ctl_request grade-reset "$ATLAS_VERIFY_TOKEN" 1500 '{}')" \
        || { ERROR="the services' reset for grading failed: $(printf '%s' "$answer" | head -c 300)"; return 1; }
}

run_clean_start() {
    local attempt="$1" code
    GRADER_CWD="$TICKET_DIR" grader_exec "$ODYSSEY_CLEAN_START_TIMEOUT_SEC" bash -c "$ODYSSEY_CLEAN_START" \
        > "$WORK/clean-start-$attempt.log" 2>&1
    code=$?
    log "clean start, attempt $attempt: exit $code"
    return "$code"
}

# [grading].clean_start (sequence.toml): a command, run with the grader's identities after the
# grade-reset and before run.sh, that asserts the services came back to production. A failure is
# the platform's, not the agent's: one retry (a second grade-reset, which revokes the grader's
# identity, then a new one, fetched with the function named in $1), then the step is void:
# error 1, "clean start failed", neither passed nor failed.
clean_start() {
    local fetch="$1" answer
    [ -n "$ODYSSEY_CLEAN_START" ] || return 0
    run_clean_start 1 && return 0
    answer="$(ctl_request grade-reset "$ATLAS_VERIFY_TOKEN" 1500 '{}')" \
        || { ERROR="clean start failed (and its retry's grade-reset failed: $(printf '%s' "$answer" | head -c 200))"; return 1; }
    CREDS_ISSUED=0
    "$fetch" || return 1
    run_clean_start 2 && return 0
    ERROR="clean start failed"
    return 1
}
