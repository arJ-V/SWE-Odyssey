# Testing

## Levels

| Level | Where | Runs |
|---|---|---|
| unit | `*_test.go` next to the code | always; no database, no network beyond `httptest` |
| database | `*_db_test.go`, through `internal/testdb` | when `RELAY_TEST_DATABASE_URL` is set; in CI always |
| API | `internal/api/api_db_test.go`: the real server and interceptors over `bufconn` | with the database tests |
| SDK | `sdk/*/relaysig` suites, reading the shared vectors | `relayctl verify` (H3-vectors) and CI |
| system | the rehearsal (`relayctl deploy --rehearse`) and staging soak tests (`tools/loadgen`) | before release |

## What each level is for

- **Unit:** logic with a clear input and output: pacing arithmetic, redaction, formats, validation,
  cursors. Fast, many cases.
- **Database:** SQL and transactions: that a write records its outbox row, that a guard refuses an
  illegal move, that a query pages correctly. One schema per test, so tests run in parallel.
- **API:** authentication, scopes, idempotency, sealed stored responses, error codes: the things the
  interceptors do around a handler.
- **Rehearsal:** the upgrade itself: migrations and ops steps on a copy of production's data, where
  "works on an empty database" is not enough.

## Time in tests

`clock.Use(t)` sets the platform clock for the process; it never moves back. A package's tests that need
different times use increasing ones. Real time (leases, rate limits, pacing) is injected as a function in
the code under test (`Real func() time.Time`), so a test can move it.

## What not to test

- The database itself (that Postgres enforces a foreign key).
- Generated code.
- Behaviour a decision says may change: test the decision's rule, not today's numbers. A test that
  pins a cooldown of 30 s names the decision that says 30 s.

## Flaky tests

A test that fails once in a hundred runs is a bug, in the test or the code. Quarantining is not an option:
fix it or delete it, the same day.
