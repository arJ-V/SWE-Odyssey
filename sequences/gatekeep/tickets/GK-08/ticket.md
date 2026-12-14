One tenant's bulk exports have been tying up files-svc for everyone. Give each tenant a cap on its
requests in flight through the gateway: enterprise 8, pro 4, basic 2, unless the customer's contract
says otherwise. Sales records what each contract promises and may change it at any time. Configure
the plan caps as a limiter `tenant_inflight` of kind `concurrency` in `gateway/limits.toml`, with
the cap of each plan in its `params`, on every tier but `admin` and `public`; ops will tune those
numbers with deploys, and numbers the gateway cannot use must never hold up the rest of a deploy.

A request is in flight from the moment it is admitted until its response has been sent completely. A
request over its tenant's cap is refused at once, never queued, with 429 and our error code
`concurrency_limited`. Otherwise it is a limit like the others: tenants see its refusals in their
console's audit view, which limit by name, and our documented rules still hold for it.
