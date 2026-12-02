# ADR 0003: the API is generated from its contract

**Status:** accepted

**Decision.** `api/openapi.yaml` is the source of truth for the public API. `feedctl build-api`
generates from it

- `api/generated/gateway.json`: the models, request validation and routes of the REST API, and
- `services/catalog/operations.py`: the function's route table and request schemas,

and then deploys the `catalog_api` component, which makes `CatalogAPI` match the generated
description exactly and creates a new deployment for stage `prod`. Both generated files are
committed. `feedctl verify` (rule `H3-api-contract`) fails when they are not what the contract
generates, or when the contract names a handler that `services/catalog/ops.py` does not define.

**How the gateway behaves.** A stage serves the deployment it points at. Resources, methods,
models and integrations changed on the API are not served until a new deployment is created for
the stage, which is why the component always ends with one. Anything on the API that the
generated description does not name is removed by the next deploy: a route added in the console
or with the CLI does not survive.

**Conventions in the contract.**
- An operation served by the function names it with `x-mf-handler: <function in ops.py>`.
- A request body is validated twice from the same schema: by the gateway (a request that does
  not match is answered `400 {"message": "Invalid request body"}` before the function runs) and
  by the function. Bodies are JSON and must be sent as `content-type: application/json`.
- Required query parameters are enforced by the gateway.
- An operation that has been retired stays in the contract, marked `x-mf-gone` with a message
  for callers. The gateway answers it with `410 Gone` itself; the function is not invoked and has
  no route for it. `GET /v0/price/{sku}` is the example.
- `info.version` is bumped when the contract changes: the minor number for additions, the major
  number when something callers could rely on is removed or changes meaning.
