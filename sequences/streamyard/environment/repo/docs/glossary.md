# Glossary

Words the team uses with a particular meaning, and where each is defined.

**Bootstrap.** Building a table from a compacted topic on a group's first start: partition by
partition, to the high watermarks captured at start, then live (`consume.Bootstrap`, ADR 0002).

**Broker time.** A record's Kafka timestamp: when the broker received it. What `lag`, `replay
--from <time>` and `inspect --from-time` use. Never an event's time (ADR 0004).

**Commit after write.** A record's offset is committed only once its handler returned nil, so a
crash redelivers instead of losing (ADR 0002).

**Compatibility level.** What the registry checks a new version against: `FULL` for our subjects
(each version reads and is read by the one before), whatever the owner chose for another team's
(ADR 0001, 0008).

**Contract.** An Avro subject we own, one file per registered version under `schemas/` (ADR 0001).

**Dead letter, letter.** A record a consumer will never land, re-produced unchanged to `dlq.<group>`
with an envelope of headers saying where it came from and why (ADR 0003). Reasons: `invalid`,
`undecodable`, `late`.

**Deploy.** `streamctl deploy`: bringing an environment to the tree's state, component by component
(schemas, topics, migrate, seed, ops, build). A release is a deploy of the next version onto the
previous one's state (ADR 0005).

**Envelope v1, v2.** The two header sets of a dead letter: `x-origin-*` until September 2026,
`sy-*` with a reason since (ADR 0003).

**Event time.** An event's `occurred_at`, as its contract defines it (ADR 0004). Not broker time,
not the reader's clock.

**Gate.** `sy-gate`, run by `streamctl verify`: the house rules as checks over the tree (H1-H3,
C1-C7). Exemptions are in `tools/gate/allowlist.yaml`.

**Idempotent sink.** One where landing a record twice leaves what landing it once left (ADR 0002).

**Integration note.** What another team told us about a topic it owns (`docs/integrations/`): their
intentions. The registry and the topic are what they did (ADR 0008).

**Late.** A record whose window has closed; it changes nothing and is dead-lettered with reason
`late` (ADR 0004).

**Ledger, ops step.** `deploy/ops/NNNN_<name>.yaml`: a reviewed change to live state, applied once
by deploy and recorded in `ops_applied` (ADR 0005, 0024). Pruned from the tree after its release.

**Managed: false.** A topic another team owns, declared so in `topics/topics.yaml`; deploy only
checks it exists (ADR 0008).

**Pause.** A service stopped by a `service.pause` ledger step: `streamctl up` will not start it
until a `service.resume` step (ADR 0005).

**Permanent error.** A handler error wrapped with `consume.Permanent(reason, err)`: the record is
dead-lettered and the partition moves on. Every other handler error is transient (ADR 0002).

**Phase.** When an ops step runs in a deploy: `pre` before the migrations, `post` (the default)
after (ADR 0005).

**Reader schema.** The schema a consumer decodes into: our latest version for our contracts, a file
in `schemas/consumers/` for another team's topic (ADR 0001, 0016).

**Rehearsal.** `streamctl deploy --rehearse <ref>`: the previous release, then the tree, deployed into
a fresh sandbox (ADR 0006).

**Replay.** Moving an idle group's offsets back so its consumer reads a range again, recorded in
`replay_audit` (ADR 0009).

**Runner.** `pkg/consume`: `Run`, `RunTx`, `Bootstrap` and the rules every consumer shares (ADR 0002).

**Sandbox.** A private copy of the deployed environment: database, topics, group offsets (ADR 0006,
0028).

**Store-local day.** A store's calendar day, midnight to midnight in its zone; 23, 24 or 25 hours
long (ADR 0004).

**Transactional sink (TxSink).** A sink run by `consume.RunTx`, whose rows and next offsets commit in
one Postgres transaction (`sink_offsets`), for sinks that are not idempotent by key (ADR 0002).

**Verify-sink.** `streamctl verify-sink <spec>`: a table compared with a fold of its topic (ADR 0009).

**Writer schema.** The schema a record was written with, named by the id in its first five bytes;
the codec resolves it against the reader schema (ADR 0001).
