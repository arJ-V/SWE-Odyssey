# ADR 0006: One manifest per function, shared code packaged with each

Status: accepted

## Decision

A Lambda function is a directory `services/<name>/` with its code and a manifest:

```yaml
function: al-collector        # the function's name in the account
role: al-collector-role       # its role; the policy is iam/al-collector-role.json
handler: handler.handle
timeout: 60
memory: 256
description: ...
```

`deploy/support.py:deploy_service("<name>")` creates or updates the role with the policy from
`iam/<role>.json` and the function with its code. A deploy component calls it for each function it
owns and adds what belongs to the function (an event source mapping, an API route, a subscription
filter).

The deployment package is the service directory at the top level of the zip plus the shared
directories `common/`, `taxonomy/` and `policy/` under their own names (`support.SHARED_DIRS`).
The zip is deterministic: the same files give the same bytes.

`lakectl verify` (rule `H6-functions`) checks that every service directory has a manifest, that
the handler exists, that the role has a policy file, that every policy file belongs to a function,
and that no policy allows a wildcard action or every resource.

## Consequences

- Code or a registry file under a shared directory is copied into every function. A change there
  reaches a function when that function is deployed, and not before; functions deployed at
  different times can disagree about a shared file.
- What runs in the account can be compared with the repository: the `CodeSha256` of a function is
  the hash of the package the repository builds.
