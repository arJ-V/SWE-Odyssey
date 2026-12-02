# auditlake build progress (running notes)

## Phase status
- Phase 1 (platform facts): probes P1-P8 written and run. All hold; P1 has a quirk (see RESULTS.md) -> services
  write audit lines to dedicated log groups with put_log_events.
- Phase 2 (base repo): IN PROGRESS
- Phase 3 tickets: none yet (AL-01 is a stub so devstack loads)

## Design decisions (binding for all tickets; details in README later)
- Event: {"id","ts"(ISO ms Z),"tenant","type","source","fields"}; lake object = gzip (mtime 0, members of 200
  events concatenated) of sorted-key JSON lines, sorted by (ts,id). Key dt=<date>/tenant=<t>/part-<nnnnn>.jsonl.gz
- lake_index: pk "<dt>#<tenant>", part (S). Part entries part="00001" kind data|late: key, sha256, prev_hash, count,
  min_ts, max_ts, written_at, batch. Mutation records part="00001/m01" kind rewrite|expired|repair: prev_hash = hash
  of the state it replaces, sha256 = new object hash (expired: == prev_hash), reason, count/min/max. Entries are
  immutable (conditional puts). Chain: part[i].prev_hash == part[i-1].sha256 (ORIGINAL hashes); side chain per part.
  repair record: `relinks: {"<record key>": "<prev_hash it should have had>"}`.
- Planted AL-08 defect: mutate() finds the head of the replaced part by walking entries until the next kind=="data"
  part (late parts not recognised) + record claim keeps a stale prev on conflict; no lock.
- Mutating tools are thin clients of Lambda `al-ops` ({"op": ...}); graders invoke al-ops with the verifier key on
  verifier-seeded partitions. `run-batch` op ({"steps":[...], "parallel": true}) runs ops in threads (used for
  deterministic overlap).
- Tokens: tok_<hex>, vault pk "<tenant>#<token>" {ct, field, vhash}; data key item "<tenant>#datakey"; house cipher in
  common/crypto.py (HMAC-SHA256 keystream); KMS alias/al-vault with EncryptionContext {"tenant": t}.
  token_vault_backup table (op vault-backup).
- Producers take {"action", "tenant", ..., "at"}; pii() marking; taxonomy/policy YAML read by common/miniyaml.
- Seeder Lambda al-seeder runs common/ingest in-process; anchor date = UTC today; manifest at al-lake/_meta/seed.json.
- Race test for the collector: two warm containers, slow legacy detokenisation window, overlap confirmed by timing.
