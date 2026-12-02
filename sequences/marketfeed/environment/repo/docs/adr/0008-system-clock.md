# ADR 0008: one system clock

**Status:** accepted

**Decision.** Code takes the time from `common/clock.py` (`now()`, `now_seconds()`, `now_ms()`,
`iso()`), never from `time.time()` or `datetime.now()`. `feedctl verify` (rule `H2-system-clock`)
enforces it for `services/` and `common/`.

**Why.** Whether a price is in force depends on the time. Every function has to agree on it, and
a test has to be able to say "it is now tomorrow" without waiting. The clock adds an offset, held
in the `clock` item of the `settings` table, to the real time; functions re-read it at most once
a second. In production the offset is always zero.

**Consequences.**
- `feedctl clock advance <seconds>` moves the whole system forward; `feedctl clock reset` puts it
  back (`docs/runbooks/test-clock.md`). Moving the clock does not make anything run: work that is
  triggered by a schedule or by a queue's delay still waits for the real schedule or delay. The
  scheduled function can be invoked by hand (`aws lambda invoke --function-name mf-tick ...`).
- Timestamps that are about the real world rather than about pricing (log lines, the partner
  sandbox's arrival order) are outside the rule.
