- A limiter kind runs only when it implements the limiter trait, has an entry in the registry's
  KINDS list, and is listed for a tier in `gateway/limits.toml`; the gate checks the first two
  against each other.
- Every deploy and reload builds every limiter instance afresh from its parameters and then hands it
  the previous instance of the same name; state that is not taken over is lost. `admin_window` is
  the documented exception and is not a model to copy.
- Business time comes only from the house clock (`clock::now()`); the gate refuses any other clock,
  and on workstations and in tests the clock is manual.
- Each key kind reads one request extension, and the limits slot may read only the extensions
  `gateway/stack.toml` says it requires.
- The limits slot runs before the policy slot. As shipped it commits each grant as soon as a limiter
  admits, so requests policy refuses afterwards are charged.
- Tenants read audit entries through admin-svc's audit view, which shows only `detail`; `internal`
  is for operators. Refusals are written through the one limit-entry constructor.
- Error codes and their status, `Retry-After` and message come from the taxonomy, which reaches the
  gateway with the config deploy; responses are rendered only by the trace slot.
- No rate-limiting crate is vendored, and release builds take no new dependency.
- Two consumers read what the gateway records, and no ticket changes them: the meter
  (`crates/gk-meter`, ADR 0012) bills every access record without an error `code`, priced by its
  tier; the audit export (`crates/gk-audit-export`, ADR 0013) ships each entry's `detail` and
  `fields` to the tenant's SIEM, never `internal`. A 429 must be recorded as a 429 with its code,
  and a limiter's internals belong in `internal` only.
