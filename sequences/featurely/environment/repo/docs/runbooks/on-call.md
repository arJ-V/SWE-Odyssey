# Runbook: on call

| Symptom | First steps |
|---|---|
| `REFUSE H2-published <ref>: ...` from a deploy or a job | A published version changed without an amendment. `bin/featctl validate` names what differs; see fix-a-published-feature.md. The refused version keeps serving what it served before |
| `parity-nightly` reports `MISMATCH` | Pick one entity from the output; `bin/featctl inspect <entity>` shows what the online store holds and when its runs were cut; compare with the version's runs in the offline store (`meta.runs`, `snap.<name>__v<k>`) and with ADR 0002's serving rule |
| A consumer gets values that look a day old | `bin/featctl inspect`, then `meta.runs` for the version: did the night's run happen, did `online-daily` run after it |
| Zone counters stop moving | `bin/featctl stream --once` by hand; check the cursors (`fl:_sys:cursor:<source>`) against the manifests (`bin/featctl landing ls`) |
| `IO Error: Could not set lock on file .../offline.duckdb` | Another process holds the offline store (a job, a notebook): one process at a time may open it to write |
| `NoPermissionError ... no permissions to run the 'keys' command` | The store's Redis user may not run KEYS (or FLUSHDB, CONFIG, ...): use SCAN |
| `Can't find the home directory` from DuckDB | Something opened DuckDB without `featurely.offline.db.connect()` |
| The sandbox is in a state you cannot explain (a store you changed by hand, a run you cut, counters you rebuilt) | `bin/featctl deploy --all`: it deletes `$FEATURELY_HOME` and the online store's `fl:` keys, restores the production copy and upgrades it to your tree |
| The online store itself misbehaves (Redis refuses your user, will not answer, or holds keys outside `fl:`) | `odyssey-reset` (as root, in the workstation) restarts Redis from its image and issues new credentials in `/shared/agent/`; then `bin/featctl deploy --all` from the repository root |
| `monitor-nightly` raised an alert, or you want to know whether the store keeps its promises | `bin/featctl monitor run` measures every online version (freshness, slots, consumer, nulls, drift, parity); `bin/featctl monitor last` shows the latest saved run. monitoring.md has each rule |
| `featctl query` or a training set says `IO Error: Could not set lock` | A shell or notebook still holds the offline store; its PID is in the message |

Escalation: the platform team owns `featctl` (`.github/CODEOWNERS`); feature owners are in each
registry file.
