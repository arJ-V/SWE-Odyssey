- Every service is registered in the service catalog with its owning team, tier and the environments
  it runs in. Tags, names and the policy checks all read the catalog, and a stack for a service or an
  environment the catalog does not list is refused.
- There is one stack per service and environment, and a stack declares no resources of its own: it
  only calls our house modules, in published versions. The v1 modules are deprecated (calling them
  only warns); the current family is v2 (bucket, queue, table, role). The new-service runbook's
  example still shows v1.
- Every stack starts with the context module, called with the environment and service planectl passes
  in. v2 modules take that context plus a short `purpose` and build the name
  (`tp-<env>-<service>-<purpose>`, buckets with the account id at the end) and the tags from it; you do
  not give them names or tags.
- The v2 queue module always makes a dead-letter queue `<queue>-dlq`; it moves messages there after 3
  receives unless you say otherwise.
- The v2 role module takes the services that may assume the role and a map of named policies, each a
  list of statements with actions and resources. The policy gate refuses a wildcard action on `*`.
- `bin/planectl verify` checks the house rules on what you changed; `bin/planectl plan <env>/<service>`
  shows one stack's plan. The deploy applies the stacks a change affects, dev before prod.
- The repository has thirteen services; their stacks, catalog entries and service pages (`docs/services/`) show the house's shape for a new one.
