# ADR 0001: every service has a release manifest

Status: accepted

## Context

The pipeline has to know how to run a service (runtime, handler, memory, timeout), what the
service needs from its environment (configuration keys, secrets) and how to tell whether a new
version works. Before manifests this lived in a table inside the deploy script and went stale
whenever a service started reading a new key.

## Decision

Each service directory has a `release.yaml`:

```yaml
service: svc-cart            # must equal the directory name
release_number: 3            # the service's release counter
runtime: python3.11
handler: handler.handler
timeout: 15
memory: 128
config: [currency, max_items]
secrets: [payment-token]
health:
  payload: {action: health}  # sent to the function as a direct invocation
  expect: {ok: true}         # every key here must be in the answer with this value
```

- The manifest is part of the service directory, so it is part of the artifact: changing it
  changes the code hash.
- `config` lists every key the service reads, and nothing it does not. `secrets` lists every
  secret it fetches; the service's role policy in `iam/<service>.json` grants exactly those.
- `release_number` is owned by the service's team. They raise it when a release changes what
  the service does for its callers; rebuilding or re-releasing with new configuration keeps
  the number. The release record stores the number the manifest had.
- A service that is not on the pipeline yet says `release: legacy-push` and may omit
  `release_number` and `health`.

## Consequences

`shipctl verify` (rule `H1-release-manifest`) fails when a service has no manifest, when the
manifest lacks a field, when service code reads a configuration key or a secret the manifest
does not declare, and when the role policy and the declared secrets disagree.
