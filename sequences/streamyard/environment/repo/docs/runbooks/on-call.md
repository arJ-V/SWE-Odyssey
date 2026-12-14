# Runbook: on call

- Pages: `ConsumerRetrying` (partition-stall.md), `ConsumerLagHigh` (consumer-lag.md),
  `ApiErrors`. Tickets: `DeadLettersRising` (dead-letter-triage.md).
- First look: `bin/streamctl status`, `bin/streamctl groups list`, the service's log in
  `var/log/`, `bin/streamctl ops list | tail` (what changed recently).
- Never fix data by hand in production: a repair is an ops step in a release (ADR 0005).
- Never run work in progress against a production group (ADR 0014); use a sandbox.
- Hand over in #streaming-oncall with what you saw, what you changed, what is left.
