- Policy is checked twice: `gatectl check-policy` lints each bundle file on its own, and the gateway
  compiles every active bundle against the running system (scope catalog, principal kinds, routes,
  supersession). A bundle can pass the first and fail the second; only the gateway's log and its
  admin snapshot show it.
- The layers run platform, tenant, route, and the first layer that reaches a decision ends
  evaluation. Isolation lives in the tenant layer; route bundles allow every tenant. A tenant layer
  with nothing in it therefore lets the route layer decide.
- A deployed bundle version never changes (the lock file and the gate check it): a fix is a new
  version that supersedes the old one.
- Metrics exist only when declared in the metrics registry and are created through the house
  metrics module; error codes exist only as taxonomy entries. Both registries reach the gateway
  through the config deploy, not the build.
- The configuration snapshot is rebuilt from the database on every deploy and reload; the previous
  snapshot is available while the next one is built.
