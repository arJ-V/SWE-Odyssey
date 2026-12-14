# Onboarding

Your first days on the streaming data team. The README says what the repository holds; this page
says in what order to read it and what to do with your hands.

## Day one: a working environment

1. The platform issues your identity; `SY_CREDENTIALS` names the file, and `psql` and `rpk` use it
   as they are (ADR 0014). Never copy the file, and never paste a password anywhere.
2. `bin/streamctl doctor`: the repository, your identity, the cluster, the registry, the database
   and the processes, each `ok`, `WARN` or `FAIL` with what to run (docs/runbooks/streamctl.md).
3. `go test ./...` (offline, under a minute) and `bin/streamctl verify` (the gate). Both pass on
   a clean tree; if not, tell #streaming-dev before anything else.
4. `source <(bin/streamctl completion bash)` saves a lot of typing.

## Week one: reading, in this order

1. docs/architecture.md: the flow, the processes, where state lives.
2. ADRs 0001-0006: contracts, the runner, dead letters, event time, the ledger, sandboxes. Nearly
   every review comment you will get or give cites one of them.
3. docs/services/: one page per process; read sy-payments first, the plainest consumer.
4. The runbooks you would need tonight if you were on call: on-call.md, alerts.md,
   partition-stall.md, consumer-lag.md, dead-letter-triage.md.
5. The postmortems, oldest first. They are why the rules are what they are.
6. docs/glossary.md when a word means more than it seems to.

## Week one: doing

- **Make a sandbox** (docs/runbooks/sandbox.md): `bin/streamctl sandbox create`, set both
  variables it prints in your shell, `bin/streamctl dev seed`, `bin/streamctl deploy --all`,
  `bin/streamctl up --only sy-orders,sy-payments,sy-audit,sy-api`. Produce the fixtures
  (dev/fixtures/README.md) and follow them through: `inspect-dlq`, `lag`, `verify-sink`, the API.
  Drop it when you are done (ADR 0028).
- **Read production without touching it** (ADR 0027): `bin/streamctl lag`, `groups report`,
  `topics show orders.v2`, `schemas show orders.v2-value --versions`, `inspect orders.v2 --partition 0
  --count 3 --decode`. None of them joins a group or writes anything.
- **Make a small change end to end**: a test for something untested, a runbook that was wrong,
  a log line with the wrong attributes (ADR 0018). Pull request, review, release with the next
  train.

## How we work

- **Everything that changes an environment is in the tree** and ships with `bin/streamctl deploy`:
  schemas, topics, migrations, ledger steps (ADR 0005). Nothing is changed by hand in a deployed
  environment, and nothing in a production group's offsets moves except through a release or a
  recorded replay (ADR 0014, 0009).
- **Work in progress runs in a sandbox**, never in a production group (ADR 0014;
  docs/postmortems/2026-06-23-rebalance-storm.md).
- **Releases are rehearsed** every time (docs/runbooks/rehearsal.md), and reviewed as an order of
  steps (docs/runbooks/ledger-review.md).
- **Before you say a sink is right, verify it**: `verify-sink` against its topic, and a replay of
  a range that changes nothing (ADR 0009).
- **Look at what is really on a topic** before mapping it: the registry's versions and the records,
  not only the documentation (ADR 0008).
- **Write down what you learned.** A rule goes in an ADR (with a changelog line), a procedure in a
  runbook, an incident in a postmortem, a process in its docs/services page.

## Channels and people

- #streaming-dev: the team, day to day; sandboxes in use are announced here.
- #streaming-oncall: incidents and hand-overs; other teams ask here when something of ours looks
  wrong.
- #checkout-platform, #finance-data: the producing and the reconciling team
  (docs/integrations/checkout.md, docs/integrations/finance.md).
- On call starts after your first month, shadowing for a week first.
